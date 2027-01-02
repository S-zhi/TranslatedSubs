"""Built-in adapter for local Whisper and the configured HTTP transcriber."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from src.config.endpoint import url_contains_credentials
from src.core import transcriber
from src.plugin_system import (
    PluginCancelled,
    PluginContext,
    PluginError,
    PluginManifest,
    TranscribeRequest,
    TranscribeResult,
)
from src.plugin_system.contracts import PluginConfig
from src.plugin_system.errors import sanitize_message
from src.plugins.builtin._common import BuiltinSessionBase
from src.plugins.builtin.configuration import BuiltinFactory


PLUGIN_ID = "builtin.whisper"
_REQUIRED_CONFIG_KEYS = frozenset({
    "backend", "model", "service_url", "credential_ref", "timeout_seconds",
    "device", "compute_type", "download_root", "beam_size",
})
_OPTIONAL_CONFIG_KEYS = frozenset({
    "word_timestamps", "cpu_threads", "auto_segment", "request_word_timestamps",
})
_ALLOWED_CONFIG_KEYS = _REQUIRED_CONFIG_KEYS | _OPTIONAL_CONFIG_KEYS
_LOCAL_BACKENDS = {"local", "local_whisper", "whisper", "faster_whisper"}
_HTTP_BACKENDS = {"http", "custom", "custom_http"}
_SUPPORTED_DEVICES = frozenset({"auto", "cpu", "cuda", "mps"})
_SUPPORTED_COMPUTE_TYPES = frozenset({"int8", "float16", "float32"})


def _canonical_backend(value: str) -> str | None:
    normalized = value.strip().lower()
    if normalized in _LOCAL_BACKENDS:
        return "local_whisper"
    if normalized in _HTTP_BACKENDS:
        return "http"
    return None


def _safe_message(error: Exception, secret: str | None) -> str:
    message = str(error)
    if secret:
        message = message.replace(secret, "[REDACTED]")
    return sanitize_message(message)


class WhisperFactory(BuiltinFactory):
    stage = "transcribe"
    manifest = PluginManifest(
        plugin_id=PLUGIN_ID,
        stage="transcribe",
        implementation_version="1",
        operations=frozenset({"transcribe"}),
    )

    def create_session(self, config: PluginConfig, context: PluginContext):
        return WhisperSession(config, context)


class WhisperSession(BuiltinSessionBase):
    STAGE = "transcribe"
    PLUGIN_ID = PLUGIN_ID

    def validate(self, request) -> None:
        self._require_open("session is closed")
        self._require_request_type(request, TranscribeRequest)
        if (
            request.stage != "transcribe"
            or request.operation != "transcribe"
            or request.purpose != "transcribe"
            or self._context.purpose != request.purpose
        ):
            raise PluginError(
                "invalid_input", "transcribe", PLUGIN_ID,
                "transcription request identity does not match the invocation",
            )
        if not request.audio_path.is_file():
            raise PluginError(
                "invalid_input", "transcribe", PLUGIN_ID,
                "transcription audio input is missing",
            )
        if request.output_srt.resolve() != (
            self._context.task_dir / "original.srt"
        ).resolve():
            raise PluginError(
                "invalid_input", "transcribe", PLUGIN_ID,
                "transcription output path is invalid",
            )
        try:
            self._validate_config()
            self._resolve_request_model(request)
        except (TypeError, ValueError) as exc:
            raise PluginError(
                "invalid_input", "transcribe", PLUGIN_ID,
                sanitize_message(exc), exc,
            ) from exc

    def run(self, request) -> TranscribeResult:
        self.validate(request)
        self._context.check_cancelled()
        backend = _canonical_backend(self._config["backend"])
        secret = self._resolve_secret() if backend == "http" else None
        service = self._create_service(backend, secret)
        self._secret = secret
        model_name = self._resolve_request_model(request)

        try:
            result = transcriber.transcribe(
                request.audio_path,
                self._context.task_id,
                language=request.source_lang,
                model_name=model_name,
                backend=self._config["backend"],
                service=service,
                auto_segment=self._config.get("auto_segment", False),
                cancel_check=self._core_cancel_check,
                on_progress=lambda progress: self._on_progress(progress.percent),
            )
        except PluginCancelled:
            raise
        except transcriber.TranscribeCancelledError as exc:
            raise PluginCancelled("transcription cancelled") from exc
        except Exception as exc:
            self._context.check_cancelled()
            core_code = getattr(exc, "code", None)
            missing_dependency = self._caused_by_missing_dependency(exc)
            code = core_code or ("dependency_missing" if missing_dependency else "execution_error")
            message = (
                "Transcription dependency is unavailable; install the configured backend dependencies"
                if missing_dependency and not core_code
                else _safe_message(exc, self._secret)
            )
            raise PluginError(
                code,
                "transcribe",
                PLUGIN_ID,
                message,
                exc,
            ) from exc

        self._context.check_cancelled()
        if not isinstance(result, transcriber.TranscribeResult):
            raise PluginError(
                "invalid_result", "transcribe", PLUGIN_ID,
                "transcriber returned an invalid result",
            )
        output = Path(result.srt_path).resolve()
        if output != request.output_srt.resolve():
            raise PluginError(
                "invalid_result", "transcribe", PLUGIN_ID,
                "transcriber wrote subtitles to an unexpected path",
            )
        if not output.is_file() or output.stat().st_size <= 0:
            raise PluginError(
                "invalid_result", "transcribe", PLUGIN_ID,
                "transcription output is missing or empty",
            )
        return TranscribeResult(
            original_srt=output,
            segments=result.segment_count,
        )

    def close(self) -> None:
        self._secret = None
        super().close()

    def _validate_config(self) -> None:
        if set(self._config) - _ALLOWED_CONFIG_KEYS:
            raise ValueError("transcription config contains unsupported fields")
        if not _REQUIRED_CONFIG_KEYS.issubset(self._config):
            raise ValueError("transcription config is incomplete")
        for key in ("word_timestamps", "auto_segment", "request_word_timestamps"):
            if key in self._config and not isinstance(self._config[key], bool):
                raise ValueError(f"transcription {key} must be a boolean")
        if "cpu_threads" in self._config:
            cpu_threads = self._config["cpu_threads"]
            if type(cpu_threads) is not int or not 0 <= cpu_threads <= 512:
                raise ValueError("transcription cpu_threads must be an integer between 0 and 512")
        backend = self._config["backend"]
        if not isinstance(backend, str) or _canonical_backend(backend) is None:
            raise ValueError("transcription backend is unsupported")
        if not isinstance(self._config["model"], str) or not self._config["model"].strip():
            raise ValueError("transcription model is invalid")
        timeout = self._config["timeout_seconds"]
        beam_size = self._config["beam_size"]
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1:
            raise ValueError("transcription timeout must be a positive integer")
        if isinstance(beam_size, bool) or not isinstance(beam_size, int) or beam_size < 1:
            raise ValueError("transcription beam size must be a positive integer")

        credential_ref = self._config["credential_ref"]
        service_url = self._config["service_url"]
        if _canonical_backend(backend) == "http":
            if not isinstance(service_url, str) or not service_url.strip():
                raise ValueError("HTTP transcription service URL is missing")
            parsed = urlsplit(service_url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or url_contains_credentials(service_url)
            ):
                raise ValueError("transcription service URL contains unsupported credentials")
            card_reference = isinstance(credential_ref, str) and re.fullmatch(
                r"model_card:whisper:[A-Za-z0-9_.-]{1,160}:api_key", credential_ref
            )
            if credential_ref not in {None, "settings:transcriber_api_key"} and not card_reference:
                raise ValueError("transcription credential reference is unsupported")
        else:
            if service_url is not None or credential_ref is not None:
                raise ValueError("local transcription must not declare HTTP configuration")
            device = self._config["device"]
            if not isinstance(device, str) or device not in _SUPPORTED_DEVICES:
                raise ValueError("local transcription device is unsupported")
            compute_type = self._config["compute_type"]
            if not isinstance(compute_type, str) or compute_type not in _SUPPORTED_COMPUTE_TYPES:
                raise ValueError("local transcription compute type is unsupported")
            if self._config["download_root"] is not None:
                raise ValueError("local transcription download root is unsupported")

    def _resolve_request_model(self, request: TranscribeRequest) -> str:
        config_backend = _canonical_backend(self._config["backend"])
        request_backend = _canonical_backend(request.backend)
        model = request.model
        if ":" in model:
            prefix, selected = model.split(":", 1)
            if prefix.strip().lower() in _LOCAL_BACKENDS:
                if config_backend != "local_whisper":
                    raise ValueError("request model selects a different transcription backend")
                model = selected.strip()
        if request_backend != config_backend:
            raise ValueError("request backend does not match the frozen plan")
        if not model or model != self._config["model"]:
            raise ValueError("request model does not match the frozen plan")
        return model

    def _resolve_secret(self) -> str | None:
        ref = self._config["credential_ref"]
        if ref is None:
            return None
        try:
            secret = self._context.resolve_credential(ref)
        except (KeyError, ValueError) as exc:
            raise PluginError(
                "credential_missing", "transcribe", PLUGIN_ID,
                "transcription credential is unavailable", exc,
            ) from exc
        if not secret or not secret.strip():
            raise PluginError(
                "credential_missing", "transcribe", PLUGIN_ID,
                "transcription credential is unavailable",
            )
        return secret

    def _create_service(self, backend: str, secret: str | None):
        if backend == "http":
            return transcriber.HttpTranscriber(
                url=self._config["service_url"],
                api_key=secret,
                timeout=self._config["timeout_seconds"],
                request_word_timestamps=self._config.get("request_word_timestamps", False),
            )
        return transcriber.get_or_create_local_whisper_transcriber(
            model_name=self._config["model"],
            device=self._config["device"],
            compute_type=self._config["compute_type"],
            download_root=None,
            beam_size=self._config["beam_size"],
            word_timestamps=bool(self._config.get("word_timestamps", False)),
            cpu_threads=int(self._config.get("cpu_threads", 0)),
            require_model_ready=True,
        )

    def _core_cancel_check(self) -> None:
        try:
            self._context.check_cancelled()
        except PluginCancelled as exc:
            raise transcriber.TranscribeCancelledError("transcription cancelled") from exc

    @staticmethod
    def _caused_by_missing_dependency(error: BaseException) -> bool:
        visited: set[int] = set()
        current: BaseException | None = error
        while current is not None and id(current) not in visited:
            if isinstance(current, (FileNotFoundError, ImportError)):
                return True
            visited.add(id(current))
            current = current.__cause__ or current.__context__
        return False

    def _on_progress(self, percent: float | None) -> None:
        self._context.check_cancelled()
        self._context.report_progress(percent)


factory = WhisperFactory()
