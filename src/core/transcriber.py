"""流水线第③步：语音识别与字幕生成。

输入：audio.wav（提取阶段产物） + 任务 ID
输出：TranscribeResult（其中 srt_path 指向 data/{task_id}/original.srt）

默认使用本地 faster-whisper，也支持符合协议的自定义 HTTP 服务。
支持本地上传音频文件。进度通过回调透传。
"""

from __future__ import annotations

import logging
import math
import os
import re
import sys
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Protocol

import httpx

from src.config import settings, ensure_task_dir, ORIGINAL_SRT
from src.core.srt_utils import Subtitle, decode_srt_bytes, find_valid_timing, parse_timestamp, write_srt
from src.core.subtitle_segmenter import Segment, parse_words, segment_by_rules
from src.service.model_manager import model_manager

logger = logging.getLogger(__name__)


class TranscribeError(RuntimeError):
    """语音识别阶段失败。"""

    def __init__(self, message: str, *, code: str = "transcribe_error"):
        super().__init__(message)
        self.code = code


class TranscribeCancelledError(RuntimeError):
    """语音识别已被取消。"""


def _do_cancel_check(cancel_check: Optional[Callable[[], None]]) -> None:
    if cancel_check is not None:
        cancel_check()


@dataclass
class TranscribeProgress:
    percent: Optional[float]
    status: str   # "starting" | "processing" | "retrying" | "succeeded"


@dataclass
class TranscribeResult:
    srt_path: Path
    language: str
    language_probability: Optional[float]
    segment_count: int
    duration: Optional[float]


ProgressHook = Callable[[TranscribeProgress], None]


@dataclass(frozen=True)
class TranscribeRequest:
    """所有识别服务都必须能够处理的请求参数。"""

    audio_path: Path | str
    task_id: str
    language: Optional[str] = None
    model_name: Optional[str] = None
    word_timestamps: Optional[bool] = None


@dataclass(frozen=True)
class TranscribeResponse:
    """识别服务返回的统一外壳，output 使用现有 segments/SRT 解析协议。"""

    output: Any
    language: Optional[str] = None
    language_probability: Optional[float] = None
    duration: Optional[float] = None


class TranscriberService(Protocol):
    """可接入 transcribe 阶段的服务协议。

    服务可以直接返回 TranscribeResponse，也可以返回能被 _extract_segments
    解析的原始 output（segments 列表、包含 segments/srt/srt_file 的字典等）。
    """

    def transcribe(
        self,
        request: TranscribeRequest,
        *,
        on_progress: Optional[ProgressHook] = None,
        cancel_check: Optional[Callable[[], None]] = None,
    ) -> TranscribeResponse | Any:
        ...


# 便于调用方按 backend 语义引用协议。
TranscriberBackend = TranscriberService

_LOCAL_WHISPER_SERVICES: dict[tuple, LocalWhisperTranscriber] = {}
_LOCAL_WHISPER_CACHE_LOCK = threading.RLock()


def _whisper_limit(env_name: str) -> int:
    try:
        return max(1, int(os.environ.get(env_name, "2")))
    except ValueError:
        return 2


def _new_whisper_inference_gate() -> threading.BoundedSemaphore:
    return threading.BoundedSemaphore(
        _whisper_limit("TRANSLATEDSUBS_WHISPER_MAX_CONCURRENT_INFERENCE")
    )


_WHISPER_INFERENCE_GATE = _new_whisper_inference_gate()


def _safe_callback(hook: ProgressHook, pct: Optional[float], status: str) -> None:
    try:
        hook(TranscribeProgress(percent=pct, status=status))
    except Exception:
        logger.exception("进度回调异常，已忽略")


def _probe_wav_duration(audio_path: str) -> Optional[float]:
    """尝试探测本地 WAV 文件的总时长（秒），失败或无效时返回 None。"""
    try:
        with wave.open(audio_path, "rb") as audio_file:
            framerate = audio_file.getframerate()
            frames = audio_file.getnframes()
    except (OSError, ValueError, wave.Error):
        return None
    if not framerate or framerate <= 0 or frames <= 0:
        return None
    duration = frames / framerate
    return float(duration) if math.isfinite(duration) and duration > 0 else None


def _resolve_audio_duration(info: Any, audio_path: str) -> Optional[float]:
    """优先使用引擎返回的 info.duration，缺失或无效时回退探测本地 WAV 时长。"""
    raw = getattr(info, "duration", None)
    if not isinstance(raw, bool) and isinstance(raw, (int, float)):
        val = float(raw)
        if math.isfinite(val) and val > 0:
            return val
    return _probe_wav_duration(audio_path)


def _error_code_for_status(status: Optional[int]) -> str:
    if status in (401, 403):
        return "unauthorized"
    if status == 429:
        return "rate_limited"
    if status and status >= 500:
        return "upstream_error"
    if status and 400 <= status < 500:
        return "model_error"
    return "upstream_error"


class HttpTranscriber:
    """符合自定义 HTTP 协议的识别服务适配器。

    请求：POST JSON ``{"audio_url": ..., "language": ..., "model": ..., "task_id": ...}``
    或 multipart ``audio`` 文件；本地文件使用 multipart，远程 URL 使用 JSON。
    响应：JSON 对象，必须包含 ``segments``（每项含 text/start/end）或 ``srt``，
    可选 ``language``、``language_probability``、``duration``。
    """

    def __init__(
        self, *, url: str, api_key: Optional[str] = None, timeout: int = 1800,
        request_word_timestamps: bool = False,
    ):
        self.request_word_timestamps = request_word_timestamps
        self.url = url
        self.api_key = api_key
        self.timeout = timeout

    def transcribe(
        self,
        request: TranscribeRequest,
        *,
        on_progress: Optional[ProgressHook] = None,
        cancel_check: Optional[Callable[[], None]] = None,
    ) -> TranscribeResponse:
        _do_cancel_check(cancel_check)
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "task_id": request.task_id,
            "language": request.language,
            "model": request.model_name,
        }
        if self.request_word_timestamps:
            payload["word_timestamps"] = True
        audio_str = str(request.audio_path)
        try:
            if audio_str.startswith(("http://", "https://")):
                response = httpx.post(
                    self.url,
                    json={"audio_url": audio_str, **payload},
                    headers=headers,
                    timeout=self.timeout,
                )
            else:
                with open(audio_str, "rb") as audio_file:
                    response = httpx.post(
                        self.url,
                        data=payload,
                        files={"audio": (Path(audio_str).name, audio_file)},
                        headers=headers,
                        timeout=self.timeout,
                    )
            response.raise_for_status()
            body = response.json()
        except FileNotFoundError:
            raise TranscribeError(f"输入音频不存在: {audio_str}") from None
        except httpx.TimeoutException as exc:
            raise TranscribeError("自定义识别服务请求超时", code="network_error") from exc
        except httpx.HTTPStatusError as exc:
            raise TranscribeError(
                f"自定义识别服务返回 HTTP {exc.response.status_code}",
                code=_error_code_for_status(exc.response.status_code),
            ) from exc
        except httpx.RequestError as exc:
            raise TranscribeError("自定义识别服务网络异常", code="network_error") from exc
        except (TypeError, ValueError) as exc:
            raise TranscribeError("自定义识别服务返回的 JSON 无法解析", code="invalid_response") from exc

        _do_cancel_check(cancel_check)
        if not isinstance(body, dict):
            raise TranscribeError("自定义识别服务返回结构无法解析", code="invalid_response")
        if on_progress is not None:
            _safe_callback(on_progress, 100.0, "succeeded")
        return TranscribeResponse(
            output=body,
            language=body.get("language") if isinstance(body.get("language"), str) else None,
            language_probability=body.get("language_probability"),
            duration=body.get("duration"),
        )


_SUPPORTED_WHISPER_DEVICES = frozenset({"auto", "cpu", "cuda", "mps"})
_SUPPORTED_WHISPER_COMPUTE_TYPES = frozenset({"int8", "float16", "float32"})


def _probe_torch_accelerators(*, allow_import: bool = True) -> tuple[bool, bool]:
    """Safely probe torch CUDA and MPS availability without failing when torch is absent."""
    torch_mod = sys.modules.get("torch")
    if torch_mod is None:
        if "torch" in sys.modules or not allow_import:
            return False, False
        try:
            import torch as torch_mod  # type: ignore[import-not-found]
        except Exception:
            return False, False
    cuda_ok = False
    mps_ok = False
    try:
        cuda = getattr(torch_mod, "cuda", None)
        if cuda is not None and callable(getattr(cuda, "is_available", None)):
            cuda_ok = bool(cuda.is_available())
    except Exception:
        cuda_ok = False
    try:
        backends = getattr(torch_mod, "backends", None)
        mps = getattr(backends, "mps", None) if backends is not None else None
        if mps is not None and callable(getattr(mps, "is_available", None)):
            mps_ok = bool(mps.is_available())
    except Exception:
        mps_ok = False
    return cuda_ok, mps_ok


def _probe_ctranslate2_cuda() -> bool:
    """Safely check whether CTranslate2 reports at least one CUDA device."""
    try:
        if "ctranslate2" not in sys.modules:
            from src.core.ffmpeg_utils import cuda_driver_available

            # ROCm builds also report devices through get_cuda_device_count().
            if sys.platform.startswith("linux"):
                if not (
                    cuda_driver_available()
                    or Path("/dev/kfd").exists()
                    or Path("/sys/class/kfd/kfd").exists()
                ):
                    return False
            elif sys.platform in ("darwin", "win32") and not cuda_driver_available():
                return False

        import ctranslate2  # type: ignore[import-not-found]
        getter = getattr(ctranslate2, "get_cuda_device_count", None)
        return bool(callable(getter) and int(getter()) > 0)
    except Exception:
        return False


def detect_available_whisper_devices(*, allow_torch_import: bool = False) -> list[str]:
    """Return available Whisper inference devices in priority order."""
    devices = ["cpu"]
    cuda_ok, mps_ok = _probe_torch_accelerators(allow_import=allow_torch_import)
    if not cuda_ok:
        cuda_ok = _probe_ctranslate2_cuda()
    if cuda_ok:
        devices.append("cuda")
    if mps_ok:
        devices.append("mps")
    return devices


def resolve_whisper_device(
    device: Optional[str],
    *,
    is_hf: bool = False,
    allow_torch_import: bool = True,
) -> str:
    """Resolve configured Whisper device ('auto', 'cpu', 'cuda', 'mps') with safe fallback."""
    normalized = str(device or "cpu").strip().lower()
    if normalized == "auto":
        cuda_ok, mps_ok = _probe_torch_accelerators(allow_import=allow_torch_import)
        if not cuda_ok:
            cuda_ok = _probe_ctranslate2_cuda()
        if cuda_ok:
            return "cuda"
        if is_hf and mps_ok:
            return "mps"
        return "cpu"
    if normalized == "cpu":
        return "cpu"
    if normalized == "cuda":
        return "cuda"
    if normalized == "mps":
        if is_hf:
            return "mps"
        logger.warning("faster-whisper (CTranslate2) 不支持 mps 设备，自动回退到 cpu")
        return "cpu"
    logger.warning("未知的 Whisper 推理设备 %r，自动回退到 cpu", device)
    return "cpu"


def resolve_whisper_compute_type(
    compute_type: Optional[str],
    *,
    device: str,
    requested_device: Optional[str] = None,
) -> str:
    """Resolve compute_type for the effective device, falling back to int8 when invalid."""
    normalized = str(compute_type or "int8").strip().lower()
    if normalized not in _SUPPORTED_WHISPER_COMPUTE_TYPES:
        logger.warning("未知的 Whisper 精度类型 %r，自动回退到 int8", compute_type)
        return "int8"
    req_dev = str(requested_device or device).strip().lower()
    if device == "cpu" and normalized == "float16" and req_dev != "cpu":
        logger.warning("设备 %r 回退到 cpu，精度类型由 float16 同步回退到 int8", requested_device)
        return "int8"
    return normalized


class LocalWhisperTranscriber:
    """使用受管目录中的 CTranslate2 或 Hugging Face Whisper 模型。"""

    def __init__(
        self,
        *,
        model_name: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        download_root: Optional[str] = None,
        beam_size: int = 5,
        word_timestamps: bool = False,
        cpu_threads: int = 0,
        require_model_ready: bool = False,
    ):
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.download_root = download_root
        self.beam_size = max(1, int(beam_size))
        self.word_timestamps = bool(word_timestamps)
        if isinstance(cpu_threads, bool):
            self.cpu_threads = 0
        else:
            self.cpu_threads = max(0, int(cpu_threads))
        self.require_model_ready = require_model_ready
        self._model = None
        self._loaded_model_name: Optional[str] = None
        self._loaded_model_identity: Optional[tuple[int, int]] = None
        self._model_lock = threading.Lock()
        self._hf_pipeline_lock = threading.Lock()

    def _load_model_engine(self, model_ref: str, *, is_hf: bool, device: str, compute_type: str):
        if is_hf:
            from transformers import WhisperForConditionalGeneration, WhisperProcessor, pipeline

            processor = WhisperProcessor.from_pretrained(model_ref, local_files_only=True, trust_remote_code=False)
            model = WhisperForConditionalGeneration.from_pretrained(
                model_ref, local_files_only=True, trust_remote_code=False,
            )
            return pipeline(
                "automatic-speech-recognition",
                model=model,
                tokenizer=processor.tokenizer,
                feature_extractor=processor.feature_extractor,
                device=device,
            )
        from faster_whisper import WhisperModel

        return WhisperModel(
            model_ref,
            device=device,
            compute_type=compute_type,
            cpu_threads=self.cpu_threads,
            local_files_only=True,
        )

    def _get_model(self, model_name: Optional[str] = None):
        selected_model = model_name or self.model_name
        with self._model_lock:
            try:
                model_ref = model_manager.resolve_path(selected_model)
                stat = Path(model_ref).stat()
                identity = (stat.st_dev, stat.st_ino)
            except Exception as exc:
                raise TranscribeError(str(exc), code="model_not_ready") from exc
            if self._model is None or self._loaded_model_name != selected_model or self._loaded_model_identity != identity:
                is_hf = model_manager.is_hf(selected_model)
                resolved_device = resolve_whisper_device(self.device, is_hf=is_hf)
                resolved_compute_type = resolve_whisper_compute_type(
                    self.compute_type,
                    device=resolved_device,
                    requested_device=self.device,
                )
                try:
                    self._model = self._load_model_engine(
                        model_ref,
                        is_hf=is_hf,
                        device=resolved_device,
                        compute_type=resolved_compute_type,
                    )
                except ImportError as exc:
                    raise TranscribeError("本地模型推理依赖未安装", code="missing_dependency") from exc
                except Exception as exc:
                    fallback_needed = (
                        resolved_device != "cpu"
                        if is_hf
                        else (resolved_device, resolved_compute_type) != ("cpu", "int8")
                    )
                    if not fallback_needed:
                        raise TranscribeError(
                            f"本地 Whisper 模型加载失败: {exc}",
                            code="model_error",
                        ) from exc
                    logger.warning(
                        "本地 Whisper 使用 device=%s, compute_type=%s 加载失败，自动回退到 cpu/int8: %s",
                        resolved_device,
                        resolved_compute_type,
                        exc,
                    )
                    try:
                        self._model = self._load_model_engine(
                            model_ref,
                            is_hf=is_hf,
                            device="cpu",
                            compute_type="int8",
                        )
                    except ImportError as fallback_exc:
                        raise TranscribeError("本地模型推理依赖未安装", code="missing_dependency") from fallback_exc
                    except Exception as fallback_exc:
                        raise TranscribeError(
                            f"本地 Whisper 模型加载失败: {fallback_exc}",
                            code="model_error",
                        ) from fallback_exc
                self._loaded_model_name = selected_model
                self._loaded_model_identity = identity
            return self._model

    def transcribe(
        self,
        request: TranscribeRequest,
        *,
        on_progress: Optional[ProgressHook] = None,
        cancel_check: Optional[Callable[[], None]] = None,
    ) -> TranscribeResponse:
        audio_str = str(request.audio_path)
        if audio_str.startswith(("http://", "https://")):
            raise TranscribeError("本地 Whisper 只支持本地音频文件", code="invalid_input")
        if not Path(audio_str).exists():
            raise TranscribeError(f"输入音频不存在: {audio_str}", code="invalid_input")
        _do_cancel_check(cancel_check)
        if on_progress is not None:
            _safe_callback(on_progress, 5.0, "processing")
        gate = _WHISPER_INFERENCE_GATE
        while not gate.acquire(timeout=0.05):
            _do_cancel_check(cancel_check)
        try:
            _do_cancel_check(cancel_check)
            selected_model = request.model_name or self.model_name
            engine = self._get_model(selected_model)
            normalized = []
            if model_manager.is_hf(selected_model):
                if request.word_timestamps:
                    logger.info("task=%s Hugging Face only provides chunk timestamps", request.task_id)
                kwargs = {"return_timestamps": True, "generate_kwargs": {"task": "transcribe"}}
                if request.language:
                    kwargs["generate_kwargs"]["language"] = request.language
                # A shared Transformers pipeline may mutate generation state.
                while not self._hf_pipeline_lock.acquire(timeout=0.05):
                    _do_cancel_check(cancel_check)
                try:
                    _do_cancel_check(cancel_check)
                    result = engine(audio_str, **kwargs)
                finally:
                    self._hf_pipeline_lock.release()
                if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                    raise TranscribeError("本地 Whisper 输出格式无效", code="model_error")
                audio_duration = _probe_wav_duration(audio_str) or 0.0
                for chunk in result.get("chunks", []):
                    stamp = chunk.get("timestamp")
                    if not isinstance(stamp, (list, tuple)) or len(stamp) != 2:
                        raise TranscribeError("本地 Whisper 时间戳无效", code="model_error")
                    text = str(chunk.get("text") or "").strip()
                    if text and stamp[0] is not None:
                        start = float(stamp[0])
                        end = float(stamp[1]) if stamp[1] is not None else max(start + 0.02, audio_duration)
                        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                            raise TranscribeError("本地 Whisper 时间戳无效", code="model_error")
                        normalized.append({"text": text, "start": start, "end": end})
                detected_language = request.language
                probability = None
                duration = normalized[-1]["end"] if normalized else None
            else:
                use_word_timestamps = (
                    request.word_timestamps
                    if request.word_timestamps is not None
                    else self.word_timestamps
                )
                transcribe_kwargs: dict[str, Any] = {
                    "language": request.language,
                    "beam_size": self.beam_size,
                    "vad_filter": True,
                }
                if bool(use_word_timestamps):
                    transcribe_kwargs["word_timestamps"] = True
                segments, info = engine.transcribe(audio_str, **transcribe_kwargs)
                total_duration = _resolve_audio_duration(info, audio_str)
                last_pct = 5.0
                for segment in segments:
                    _do_cancel_check(cancel_check)
                    text = (getattr(segment, "text", "") or "").strip()
                    if text:
                        item = {"text": text, "start": float(segment.start), "end": float(segment.end)}
                        if use_word_timestamps and getattr(segment, "words", None):
                            try:
                                item["words"] = [
                                    {"word": w.word, "start": float(w.start), "end": float(w.end)}
                                    for w in segment.words
                                ]
                            except (AttributeError, TypeError, ValueError, OverflowError):
                                logger.warning("task=%s segment=%d invalid Whisper words",
                                               request.task_id, len(normalized) + 1)
                        normalized.append(item)
                    if on_progress is not None:
                        raw_end = getattr(segment, "end", None)
                        seg_end = (
                            float(raw_end)
                            if not isinstance(raw_end, bool) and isinstance(raw_end, (int, float))
                            else None
                        )
                        if total_duration is not None and seg_end is not None and math.isfinite(seg_end):
                            raw_pct = (seg_end / total_duration) * 100.0
                            next_pct = max(last_pct, min(99.0, max(5.0, raw_pct)))
                        else:
                            next_pct = max(last_pct, min(95.0, 10.0 + len(normalized)))
                        if text or next_pct > last_pct:
                            last_pct = next_pct
                            _safe_callback(on_progress, last_pct, "processing")
                detected_language = getattr(info, "language", None)
                probability = getattr(info, "language_probability", None)
                duration = total_duration if total_duration is not None else (normalized[-1]["end"] if normalized else None)
        except TranscribeCancelledError:
            raise
        except TranscribeError:
            raise
        except Exception as exc:
            if type(exc).__name__ == "PipelineCancelledError":
                raise
            raise TranscribeError(f"本地 Whisper 转写失败: {exc}", code="model_error") from exc
        finally:
            gate.release()
        if not normalized:
            raise TranscribeError("本地 Whisper 返回空字幕列表", code="empty_response")
        return TranscribeResponse(
            output={"segments": normalized},
            language=detected_language if isinstance(detected_language, str) else request.language,
            language_probability=probability,
            duration=duration,
        )


def clear_local_whisper_cache() -> None:
    """Drop cache ownership without unloading engines still used by callers."""
    with _LOCAL_WHISPER_CACHE_LOCK:
        _LOCAL_WHISPER_SERVICES.clear()


def get_or_create_local_whisper_transcriber(
    *,
    model_name: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    download_root: Path | str | None = None,
    beam_size: int = 5,
    word_timestamps: bool = False,
    cpu_threads: int = 0,
    require_model_ready: bool = False,
) -> LocalWhisperTranscriber:
    """Share lazy services by normalized configuration and current constructor."""
    root = str(download_root or "").strip()
    config = dict(
        model_name=model_name.strip(),
        device=device.strip().lower(),
        compute_type=compute_type.strip().lower(),
        download_root=str(Path(root).expanduser().resolve()) if root else None,
        beam_size=max(1, int(beam_size)),
        word_timestamps=bool(word_timestamps),
        cpu_threads=0 if isinstance(cpu_threads, bool) else max(0, int(cpu_threads)),
        require_model_ready=bool(require_model_ready),
    )
    factory = LocalWhisperTranscriber
    key = (factory, *config.values())
    capacity = _whisper_limit("TRANSLATEDSUBS_WHISPER_MODEL_CACHE_SIZE")
    with _LOCAL_WHISPER_CACHE_LOCK:
        # Reinsertion promotes a hit to the newest position in a plain dict.
        service = _LOCAL_WHISPER_SERVICES.pop(key, None)
        if service is None:
            service = factory(**config)
        _LOCAL_WHISPER_SERVICES[key] = service
        while len(_LOCAL_WHISPER_SERVICES) > capacity:
            del _LOCAL_WHISPER_SERVICES[next(iter(_LOCAL_WHISPER_SERVICES))]
        return service


def _build_transcriber_service(backend: Optional[str] = None) -> TranscriberService:
    backend = str(backend or getattr(settings, "transcriber_backend", "local_whisper") or "local_whisper").strip().lower()
    if backend in {"http", "custom", "custom_http"}:
        url = getattr(settings, "transcriber_url", None)
        if not url:
            raise TranscribeError("未配置自定义转写服务地址，请先在设置页/API 配置", code="missing_service_config")
        return HttpTranscriber(url=url, api_key=getattr(settings, "transcriber_api_key", None), timeout=getattr(settings, "transcriber_timeout", 1800))
    if backend in {"local_whisper", "local", "whisper", "faster_whisper"}:
        raw_threads = getattr(settings, "local_whisper_cpu_threads", 0)
        cpu_threads = max(0, raw_threads) if type(raw_threads) is int else 0
        return get_or_create_local_whisper_transcriber(
            model_name=getattr(settings, "local_whisper_model", "small"),
            device=getattr(settings, "local_whisper_device", "cpu"),
            compute_type=getattr(settings, "local_whisper_compute_type", "int8"),
            download_root=getattr(settings, "local_whisper_download_root", None),
            beam_size=getattr(settings, "local_whisper_beam_size", 5),
            cpu_threads=cpu_threads,
            require_model_ready=True,
        )
    raise TranscribeError(f"不支持的识别服务: {backend}", code="invalid_service_config")


def transcribe(
    audio_path: Path | str,
    task_id: str,
    on_progress: Optional[ProgressHook] = None,
    *,
    language: Optional[str] = None,
    model_name: Optional[str] = None,
    backend: Optional[str] = None,
    word_timestamps: Optional[bool] = None,
    auto_segment: bool = False,
    cancel_check: Optional[Callable[[], None]] = None,
    service: Optional[TranscriberService] = None,
) -> TranscribeResult:
    """把音频识别为原文字幕 data/{task_id}/original.srt。

    服务由当前 Redis 业务配置选择，默认使用本地 Whisper；``http``/``custom``
    使用已配置的 URL 接入符合 :class:`TranscriberService` 数据协议的自定义节点。

    Args:
        audio_path: 输入音频（通常是 audio.wav）；支持本地路径和 HTTP(S) URL。
        task_id: 任务 ID，决定输出目录。
        on_progress: 可选进度回调。
        language: 源语言代码；None / "" / "auto" 表示自动检测。
        model_name: Whisper 模型名，如 "tiny.en" / "small"。
        auto_segment: 写入原文前按词级时间戳断句，本地 Whisper 自动请求词时间。
        service: 可选的进程内 TranscriberService；传入时优先于业务配置选择。
    """
    lang = None if language in (None, "", "auto") else language

    out_dir = ensure_task_dir(task_id)
    srt_path = out_dir / ORIGINAL_SRT

    # 区分远程 URL vs 本地文件
    audio_str = str(audio_path)
    is_remote = audio_str.startswith(("http://", "https://"))
    if not is_remote:
        p = Path(audio_path)
        if not p.exists():
            raise TranscribeError(f"输入音频不存在: {p}")
        audio_str = str(p)

    _do_cancel_check(cancel_check)
    service = service if service is not None else _build_transcriber_service(backend)
    logger.info(
        "开始识别(%s): task=%s model=%s lang=%s",
        backend or getattr(settings, "transcriber_backend", "local_whisper"),
        task_id,
        model_name or "small",
        lang,
    )

    max_reported_pct = 0.0

    def _emit_progress(pct: Optional[float], status: str) -> None:
        nonlocal max_reported_pct
        if pct is not None and math.isfinite(pct):
            max_reported_pct = max(max_reported_pct, float(pct))
        if on_progress is not None:
            _safe_callback(on_progress, pct, status)

    def _track_service_progress(progress: TranscribeProgress) -> None:
        nonlocal max_reported_pct
        if progress.percent is not None and math.isfinite(progress.percent):
            max_reported_pct = max(max_reported_pct, float(progress.percent))
        if on_progress is not None:
            _safe_callback(on_progress, progress.percent, progress.status)

    if on_progress is not None:
        _emit_progress(1.0, "starting")

    if auto_segment and isinstance(service, LocalWhisperTranscriber):
        word_timestamps = True
    response = service.transcribe(
        TranscribeRequest(
            audio_path=audio_str,
            task_id=task_id,
            language=lang,
            model_name=model_name,
            word_timestamps=word_timestamps,
        ),
        on_progress=_track_service_progress if on_progress is not None else None,
        cancel_check=cancel_check,
    )
    _do_cancel_check(cancel_check)

    if isinstance(response, TranscribeResponse):
        output = response.output
        response_language = response.language
        response_language_probability = response.language_probability
        response_duration = response.duration
    else:
        output = response
        response_language = None
        response_language_probability = None
        response_duration = None

    if on_progress is not None:
        _emit_progress(max(95.0, max_reported_pct), "succeeded")

    # 解析 segments → Subtitle 列表
    segments = _extract_segments(output)
    originals = []
    raw_words = []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if text:
            try:
                start = float(seg["start"])
                end = float(seg["end"])
            except (KeyError, TypeError, ValueError):
                raise TranscribeError("识别服务返回结构无法解析", code="invalid_response") from None
            if not math.isfinite(start) or not math.isfinite(end):
                raise TranscribeError("识别服务返回结构无法解析", code="invalid_response")
            if end <= start:
                raise TranscribeError("结束时间必须大于开始时间", code="invalid_response")
            originals.append(Segment(text, start, end))
            if auto_segment:
                raw_words.append(seg.get("words"))

    if not originals:
        raise TranscribeError("识别服务返回空字幕列表", code="empty_response")
    detected = response_language or lang or "unknown"
    cues = originals
    if auto_segment:
        try:
            for original, raw in zip(originals, raw_words):
                original.words = parse_words(raw)
            cues, fallbacks = segment_by_rules(originals, detected)
            for index, reason in fallbacks.items():
                logger.warning("自动断句降级 task=%s segment=%d reason=%s", task_id, index, reason)
            logger.info("自动断句 task=%s before=%d after=%d fallback=%d",
                        task_id, len(originals), len(cues), len(fallbacks))
        except Exception:
            logger.exception("自动断句失败，保留原分段 task=%s", task_id)
            cues = originals
    subs = [
        Subtitle(index=i, start=cue.start, end=cue.end, text=cue.text)
        for i, cue in enumerate(cues, 1)
    ]
    try:
        write_srt(subs, srt_path)
    except ValueError as exc:
        raise TranscribeError("识别服务返回结构无法解析", code="invalid_response") from exc
    if on_progress is not None:
        _safe_callback(on_progress, 100.0, "succeeded")

    duration = response_duration if response_duration is not None else (subs[-1].end if subs else None)
    result = TranscribeResult(
        srt_path=srt_path,
        language=detected,
        language_probability=response_language_probability,
        segment_count=len(subs),
        duration=duration,
    )
    logger.info("识别完成: task=%s lang=%s segments=%d", task_id, detected, len(subs))
    return result


def _extract_segments(output) -> List[dict]:
    """从识别服务返回中提取 segments 列表，兼容多种输出格式。"""
    # 格式 1: dict 包含 srt_file（远程 SRT 文件 URL），下载后解析
    if isinstance(output, dict):
        if "srt_file" in output:
            srt_url = str(output["srt_file"])
            logger.info("下载远程 SRT: %s", srt_url[:80])
            srt_text = _download_text(srt_url)
            return _parse_srt_segments(srt_text)
        if "segments" in output:
            segments = output["segments"]
            if not isinstance(segments, list) or any(
                not isinstance(seg, dict) or "text" not in seg or "start" not in seg or "end" not in seg
                for seg in segments
            ):
                raise TranscribeError("识别服务返回结构无法解析", code="invalid_response")
            return segments
        if "srt" in output:
            return _parse_srt_segments(output["srt"])
        if "text" in output:
            return [output]

    # 格式 2: output 直接是 segments 列表
    if isinstance(output, list):
        if not output:
            return []
        if all(
            isinstance(seg, dict) and "text" in seg and "start" in seg and "end" in seg
            for seg in output
        ):
            return output
        raise TranscribeError("识别服务返回结构无法解析", code="invalid_response")

    raise TranscribeError("识别服务返回结构无法解析", code="invalid_response")


def _download_text(url: str) -> str:
    """下载远程文本（SRT）。"""
    try:
        resp = httpx.get(url, timeout=30)
        resp.raise_for_status()
        raw = getattr(resp, "content", None)
        if raw is None:
            raw = getattr(resp, "text", "").encode("utf-8")
        text, _ = decode_srt_bytes(raw)
        return text
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        code = "unauthorized" if status in (401, 403) else "rate_limited" if status == 429 else "upstream_error"
        raise TranscribeError(f"下载远程字幕文件失败 HTTP {status}", code=code) from exc
    except httpx.RequestError as exc:
        raise TranscribeError("下载远程字幕文件超时或网络异常", code="network_error") from exc


def _parse_srt_segments(srt_text: str) -> List[dict]:
    """解析 SRT 文本为 segment dict 列表。

    兼容两种格式：
    - 标准 SRT：每个 segment 之间用空行分隔。
    - 紧凑 SRT：无空行，按「序号 + 时间轴 + 文本」模式逐行拆分。
    """
    text = srt_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    # 策略 1：标准 SRT，有空行分隔
    if re.search(r"\n\s*\n", text):
        return _parse_standard_srt(text)

    # 策略 2：逐行扫描，按序号行模式拆分
    return _parse_compact_srt(text)


def _parse_standard_srt(text: str) -> List[dict]:
    segments = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln for ln in block.splitlines() if ln.strip()]
        timing = find_valid_timing(lines)
        if timing is None:
            continue
        time_idx, start, end = timing
        txt = " ".join(lines[time_idx + 1:]).strip()
        if txt:
            segments.append({"text": txt, "start": start, "end": end})
    return segments


def _parse_compact_srt(text: str) -> List[dict]:
    """解析无空行的紧凑 SRT：行首为纯数字即新 segment 开始。"""
    lines = text.splitlines()
    segments = []
    buf: List[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        # 纯数字行 = 新 segment 开始
        if stripped.isdigit() and buf:
            seg = _block_to_segment(buf)
            if seg:
                segments.append(seg)
            buf = [stripped]
        else:
            buf.append(stripped)
    if buf:
        seg = _block_to_segment(buf)
        if seg:
            segments.append(seg)
    return segments


def _block_to_segment(lines: List[str]) -> Optional[dict]:
    """把一段 SRT 行（序号 + 时间轴 + 文本）转成 segment dict。"""
    timing = find_valid_timing(lines)
    if timing is None:
        return None
    time_idx, start, end = timing
    # 跳过序号行（纯数字）
    text_lines = [ln for i, ln in enumerate(lines) if i > time_idx and not ln.strip().isdigit()]
    txt = " ".join(text_lines).strip()
    if not txt:
        return None
    return {"text": txt, "start": start, "end": end}


def _parse_srt_ts(ts: str) -> float:
    return parse_timestamp(ts)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if len(sys.argv) < 2:
        print("用法: python -m src.core.transcriber <audio_path_or_url> [task_id] [language] [model]")
        raise SystemExit(1)

    audio = sys.argv[1]
    task = sys.argv[2] if len(sys.argv) > 2 else "manual_test"
    lang = sys.argv[3] if len(sys.argv) > 3 else None
    mod = sys.argv[4] if len(sys.argv) > 4 else None

    def _p(p: TranscribeProgress) -> None:
        print(f"\r识别中 [{p.status}] {p.percent or '?'}%", end="", flush=True)

    res = transcribe(audio, task, on_progress=_p, language=lang, model_name=mod)
    print(f"\n识别结果: lang={res.language} segments={res.segment_count} dur={res.duration}")
    print(f"  字幕: {res.srt_path}")
