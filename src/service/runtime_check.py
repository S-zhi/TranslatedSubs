"""运行时就绪检查。

该模块只返回脱敏后的能力状态，供健康检查和 MCP 适配层使用；不会返回任何
API Key 的实际内容。
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from src.config import settings
from src.core.ffmpeg_utils import has_subtitles_filter
from src.core.subtitle_burner import detect_hardware_burn_encoders, resolve_burn_encoder
from src.core.transcriber import detect_available_whisper_devices, resolve_whisper_device
from src.service.translation_model_manager import get_translation_model_manager
from src.store import DEFAULT_TRANSLATION_ENGINE_ID
from src.store.model_settings_store import ModelSettingsStore
from src.service.model_runtime import (
    _LLM_PROVIDERS,
    active_model_card,
    whisper_effective_config,
    whisper_inventory_status,
)


_JS_RUNTIME_TIMEOUT_SEC = 3
_MIN_NODE_MAJOR = 22


def _check_binary(command: str) -> str:
    """返回可执行文件状态，不暴露命令行参数或环境变量。"""
    return "available" if shutil.which(command) else "missing"


def _run_runtime_version(binary_path: str) -> str | None:
    """执行运行时 --version 并返回首行输出，异常或超时安全降级为 None。"""
    try:
        proc = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=_JS_RUNTIME_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
    return lines[0] if lines else None


def detect_js_runtime() -> dict[str, Any]:
    """探测后端 PATH 中的 YouTube EJS JavaScript 运行时（优先 Deno，其次 Node.js >= 22）。

    仅返回脱敏后的运行时名称、版本号和可用状态，不暴露可执行文件绝对路径或环境变量。
    """
    deno_path = shutil.which("deno")
    if deno_path:
        first_line = _run_runtime_version(deno_path)
        if first_line:
            match = re.search(r"deno\s+([0-9]+(?:\.[0-9]+)*)", first_line, re.IGNORECASE)
            if not match:
                match = re.search(r"([0-9]+\.[0-9]+(?:\.[0-9]+)*)", first_line)
            if match:
                return {
                    "available": True,
                    "runtime": "deno",
                    "version": match.group(1),
                    "status": "available",
                }

    node_path = shutil.which("node")
    if node_path:
        first_line = _run_runtime_version(node_path)
        if first_line:
            match = re.search(r"v?([0-9]+(?:\.[0-9]+)*)", first_line)
            if match:
                version = match.group(1)
                major = int(version.split(".", 1)[0])
                if major >= _MIN_NODE_MAJOR:
                    return {
                        "available": True,
                        "runtime": "node",
                        "version": version,
                        "status": "available",
                    }
                return {
                    "available": False,
                    "runtime": "node",
                    "version": version,
                    "status": "unsupported_version",
                }

    return {
        "available": False,
        "runtime": None,
        "version": None,
        "status": "missing",
    }


def _check_writable_directory(path: Path) -> str:
    """确保目录存在并检查当前进程是否可写。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        return "writable" if os.access(path, os.W_OK) else "not_writable"
    except OSError:
        return "unavailable"


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())


def build_readiness() -> dict[str, Any]:
    """构造业务服务的脱敏 readiness 响应。

    ``ok`` 表示默认的完整流水线（含硬字幕）所需的基础环境是否可用。
    下载能力和硬字幕能力单独暴露，便于 MCP 给出精确的下一步提示。
    """
    deepseek_ready = False
    config_file = settings.backend_dir / "config.local.json"
    local_engine = None
    local_engine_enabled = False
    local_model_ready = False
    local_dependency_ready = False
    local_translation_ready = False
    cloud_engines: list[Any] = []
    try:
        from src.handler.deps import get_translation_engine_store

        engine_store = get_translation_engine_store()
        local_engine = engine_store.get(DEFAULT_TRANSLATION_ENGINE_ID)
        local_engine_enabled = bool(local_engine and local_engine.enabled)
        list_engines = getattr(engine_store, "list", None)
        if callable(list_engines):
            cloud_engines = [
                rec
                for rec in list_engines()
                if getattr(rec, "id", None) != DEFAULT_TRANSLATION_ENGINE_ID
                and getattr(rec, "api_type", None) != "local_ct2"
            ]
        manager = get_translation_model_manager()
        check_dependencies = getattr(manager, "dependency_status", None)
        local_dependencies = check_dependencies() if check_dependencies is not None else {"ready": True, "missing": []}
        local_model_ready = bool(manager.is_ready())
        local_dependency_ready = bool(local_dependencies.get("ready", False))
        local_translation_ready = bool(
            local_engine_enabled
            and local_model_ready
            and local_dependency_ready
        )
    except Exception:
        # Readiness remains useful when the translation-engine database is
        # temporarily unavailable; active engine status is reported separately.
        local_translation_ready = False
        local_dependencies = {"ready": False, "missing": []}
        local_engine = None
        local_engine_enabled = False
        local_model_ready = False
        local_dependency_ready = False
        cloud_engines = []

    # Report the effective unified cards without exposing any secret.  Passive
    # defaults remain informational and do not replace the legacy local checks.
    model_settings_status: dict[str, dict[str, Any]] = {}
    llm_has_active_card = False
    try:
        model_store = ModelSettingsStore(settings.db_path)
        for kind, config in model_store.get_all().items():
            models = [item for item in config.get("models", []) if isinstance(item, dict)]
            active = next((item for item in models if item.get("isCurrent")), None)
            if kind == "whisper":
                item = whisper_effective_config(model_store)
            else:
                # Isolate per-kind errors (e.g. disabled tts) so they never wipe out llm status.
                try:
                    card = active_model_card(model_store, kind)
                except HTTPException:
                    card = None
                if card is not None:
                    item = card
                elif active is not None:
                    merged = dict(config)
                    merged.pop("apiKey", None)
                    merged.update(active)
                    item = merged
                else:
                    item = dict(config)
            if kind == "llm":
                llm_has_active_card = active is not None
            model_settings_status[kind] = {
                "runtimeManaged": bool(config.get("_runtimeManaged")),
                "enabled": bool(config.get("enabled", True) and item.get("enabled", True)),
                "provider": item.get("provider", ""),
                "model": item.get("model", ""),
                "hasApiKey": bool(str(item.get("apiKey") or item.get("api_key") or "").strip()),
                "cardId": active.get("id") if active else None,
            }
            if kind == "whisper":
                from src.service.model_manager import model_manager
                model_settings_status[kind]["status"] = whisper_inventory_status(
                    item, model_manager.list_models(), missing_uninstalled=bool(config.get("_runtimeManaged")),
                )
    except Exception:
        model_settings_status = {}

    active_llm = model_settings_status.get("llm")
    llm_runtime_managed = bool(active_llm and active_llm.get("runtimeManaged"))
    if active_llm and llm_runtime_managed and active_llm.get("enabled"):
        # A saved unified key is the active credential source.
        deepseek_ready = bool(deepseek_ready or active_llm.get("hasApiKey"))

    # Keep a small, redacted view of the configuration that a new task would
    # actually use.  This is deliberately advisory: task creation performs
    # the stricter provider/model checks before enqueueing.
    effective_models: dict[str, dict[str, Any]] = {}
    for kind, status in model_settings_status.items():
        managed = bool(status.get("runtimeManaged") and status.get("enabled"))
        ready = True
        reason = None
        if kind == "llm":
            provider = str(status.get("provider") or "").strip().lower()
            model_name = str(status.get("model") or "").strip()
            if managed and not llm_has_active_card:
                ready = False
                reason = "model_not_selected"
            elif provider and provider not in _LLM_PROVIDERS:
                ready = False
                reason = "unsupported_provider"
            else:
                ready = bool(status.get("hasApiKey") and provider and model_name)
                if not ready:
                    reason = "missing_api_key_or_model"
        elif kind == "whisper":
            ready = status.get("status") == "READY"
            if not ready:
                reason = "unsupported_provider" if status.get("status") == "UNAVAILABLE" else "local_model_not_ready"
        elif kind == "tts" and managed:
            provider = str(status.get("provider") or "").lower()
            ready = provider in {"kokoro", "local"}
            if provider in {"kokoro", "local"} and not importlib.util.find_spec("kokoro"):
                ready = False
                reason = "kokoro_dependency_missing"
            elif not ready:
                reason = "unsupported_provider"
        effective_models[kind] = {
            "source": "unified" if managed else "legacy",
            "provider": status.get("provider", ""),
            "model": status.get("model", ""),
            "cardId": status.get("cardId"),
            "hasApiKey": bool(status.get("hasApiKey")),
            "enabled": bool(status.get("enabled", True)),
            "ready": bool(ready),
            "reason": reason,
        }

    llm_effective = effective_models.get("llm", {})
    unified_llm_ready = bool(
        llm_effective.get("source") == "unified"
        and llm_effective.get("enabled")
        and llm_effective.get("ready")
    )

    # When unified LLM management is enabled, _resolve_engine("deepseek") routes to the
    # unified LLM card instead of the translation-store "deepseek" record.
    active_cloud_engines = [
        rec
        for rec in cloud_engines
        if not (llm_runtime_managed and getattr(rec, "id", None) == "deepseek")
    ]
    if not llm_runtime_managed and any(
        getattr(rec, "id", None) == "deepseek"
        and getattr(rec, "enabled", False)
        and _has_value(getattr(rec, "api_key", None))
        for rec in active_cloud_engines
    ):
        deepseek_ready = True

    ready_cloud_engines = [
        rec
        for rec in active_cloud_engines
        if getattr(rec, "enabled", False)
        and _has_value(getattr(rec, "api_key", None))
        and getattr(rec, "availability", None) == "AVAILABLE"
    ]
    preferred_cloud_engine = next(
        (rec for rec in ready_cloud_engines if getattr(rec, "id", None) == "deepseek"),
        ready_cloud_engines[0] if ready_cloud_engines else None,
    )
    cloud_engine_ready = preferred_cloud_engine is not None

    translation_ready = bool(local_translation_ready or unified_llm_ready or cloud_engine_ready)
    if local_translation_ready:
        default_translation_engine = DEFAULT_TRANSLATION_ENGINE_ID
    elif unified_llm_ready:
        default_translation_engine = "deepseek"
    elif preferred_cloud_engine is not None:
        default_translation_engine = preferred_cloud_engine.id
    else:
        default_translation_engine = DEFAULT_TRANSLATION_ENGINE_ID

    if unified_llm_ready:
        default_multilingual_translation_engine: str | None = "deepseek"
    elif preferred_cloud_engine is not None:
        default_multilingual_translation_engine = preferred_cloud_engine.id
    else:
        default_multilingual_translation_engine = None
    ffmpeg_status = _check_binary(settings.ffmpeg_bin)
    ffprobe_status = _check_binary(settings.ffprobe_bin)
    yt_dlp_status = "available" if importlib.util.find_spec("yt_dlp") else "missing"
    js_runtime_info = detect_js_runtime()
    data_dir_status = _check_writable_directory(settings.data_dir)
    db_dir_status = _check_writable_directory(settings.db_path.parent)

    hard_burn_ready = (
        ffmpeg_status == "available"
        and has_subtitles_filter(settings.ffmpeg_bin)
    )
    configured_whisper_device = str(getattr(settings, "local_whisper_device", "cpu") or "cpu")
    whisper_is_hf = False
    try:
        from src.service.model_manager import model_manager

        whisper_model_name = (
            model_settings_status.get("whisper", {}).get("model")
            or getattr(settings, "local_whisper_model", "tiny")
        )
        canonical_name = str(whisper_model_name).removeprefix("local:")
        if canonical_name:
            whisper_is_hf = bool(model_manager.is_hf(canonical_name))
    except Exception:
        whisper_is_hf = False
    whisper_device = resolve_whisper_device(
        configured_whisper_device,
        is_hf=whisper_is_hf,
        allow_torch_import=False,
    )
    whisper_available_devices = detect_available_whisper_devices(allow_torch_import=False)
    if hard_burn_ready:
        hard_burn_hardware_encoders = detect_hardware_burn_encoders(settings.ffmpeg_bin)
        hard_burn_encoder = resolve_burn_encoder(
            settings.ffmpeg_bin,
            getattr(settings, "burn_encoder", "auto"),
        )
    else:
        hard_burn_hardware_encoders = []
        hard_burn_encoder = None

    download_ready = (
        ffmpeg_status == "available"
        and ffprobe_status == "available"
        and yt_dlp_status == "available"
        and data_dir_status == "writable"
        and db_dir_status == "writable"
    )
    full_pipeline_ready = download_ready and translation_ready
    hard_pipeline_ready = full_pipeline_ready and hard_burn_ready

    missing: list[str] = []
    if not translation_ready:
        if local_engine is not None:
            if not local_engine_enabled:
                missing.append("本地翻译引擎已停用")
            if not local_model_ready:
                missing.append("本地翻译模型未就绪，请在翻译引擎设置中点击“下载并转换”")
            if not local_dependency_ready:
                dependency_names = local_dependencies.get("missing", [])
                if dependency_names:
                    missing.append("本地翻译依赖缺失：" + ", ".join(dependency_names))
                else:
                    missing.append("本地翻译依赖未就绪")
        else:
            missing.append("本地翻译引擎配置不可用")
        if any(
            getattr(rec, "enabled", False)
            and _has_value(getattr(rec, "api_key", None))
            and getattr(rec, "availability", None) in {"UNKNOWN", "CHECKING"}
            for rec in active_cloud_engines
        ):
            missing.append("云端翻译引擎尚未通过可用性检测，请先在翻译引擎设置中完成检测")
        if any(
            getattr(rec, "enabled", False)
            and _has_value(getattr(rec, "api_key", None))
            and getattr(rec, "availability", None) == "UNAVAILABLE"
            for rec in active_cloud_engines
        ):
            missing.append("云端翻译引擎可用性检测未通过，请检查 API Key 或 Base URL 配置")
    if ffmpeg_status != "available":
        missing.append("ffmpeg")
    if ffprobe_status != "available":
        missing.append("ffprobe")
    if yt_dlp_status != "available":
        missing.append("yt-dlp")
    if data_dir_status != "writable":
        missing.append("数据目录可写权限（检查 config.local.json 的 paths.dataDir）")
    if db_dir_status != "writable":
        missing.append("数据库目录可写权限（检查 config.local.json 的 paths.dbPath）")
    if ffmpeg_status == "available" and not hard_burn_ready:
        missing.append("FFmpeg subtitles 滤镜（通常由 libass 提供）")

    local_install_actionable = bool(
        not translation_ready
        and local_engine is not None
        and local_engine_enabled
        and not local_translation_ready
    )
    if not full_pipeline_ready:
        if local_install_actionable:
            message = (
                "本地翻译模型尚未就绪，请在翻译引擎设置中下载并转换；"
                "同时确认 FFmpeg、FFprobe 和 yt-dlp 可用。"
            )
        else:
            message = (
                "业务服务尚未完成初始化。请配置可用的翻译引擎，"
                "并确认 FFmpeg、FFprobe 和 yt-dlp 可用。"
            )
        agent_action = "ask_user_to_configure"
        # Model downloads and optional Python dependencies are loaded lazily;
        # fixing either does not require restarting the FastAPI process.
        restart_required = not local_install_actionable
    elif not hard_burn_ready:
        message = (
            "基础流水线已就绪，但当前 FFmpeg 不支持硬字幕滤镜；"
            "请安装带 libass 的 ffmpeg-full，或将 burn 设置为 soft。"
        )
        agent_action = "use_soft_burn_or_install_libass"
        restart_required = False
    else:
        if local_translation_ready:
            message = "业务服务已就绪，可以运行完整字幕流水线。"
        elif unified_llm_ready:
            message = "业务服务已就绪（当前使用统一托管 LLM 翻译路径），可以运行完整字幕流水线。"
        else:
            message = "业务服务已就绪（当前使用云端翻译引擎路径），可以运行完整字幕流水线。"
        agent_action = "continue"
        restart_required = False

    return {
        "ok": hard_pipeline_ready,
        "initialized": full_pipeline_ready,
        "config_file": str(config_file),
        "config_file_present": config_file.is_file(),
        "required_environment": [],
        "model_settings": model_settings_status,
        "effective": effective_models,
        "checks": {
            "api_token_required": os.environ.get("SUBTRANS_TRIAL_AUTH") == "1",
            "deepseek_api_key": "available" if deepseek_ready else "missing",
            "translation_engine": "available" if translation_ready else "missing",
            "local_translation_model": "available" if local_model_ready else "not_ready",
            "local_translation_dependencies": "available" if local_dependencies.get("ready") else "missing",
            "ffmpeg": ffmpeg_status,
            "ffprobe": ffprobe_status,
            "yt_dlp": yt_dlp_status,
            "js_runtime": js_runtime_info["status"],
            "data_directory": data_dir_status,
            "database_directory": db_dir_status,
            "subtitle_filter": "available" if hard_burn_ready else "missing",
            "model_settings": model_settings_status,
        },
        "capabilities": {
            "download": download_ready,
            "ffprobe_available": ffprobe_status == "available",
            "youtube_ejs": bool(js_runtime_info["available"]),
            "full_pipeline": full_pipeline_ready,
            "hard_burn": hard_burn_ready,
            "hard_burn_encoder": hard_burn_encoder,
            "hard_burn_hardware_encoders": hard_burn_hardware_encoders,
            "soft_burn": full_pipeline_ready,
            "whisper_device": whisper_device,
            "whisper_available_devices": whisper_available_devices,
            "default_translation_engine": default_translation_engine,
            "default_multilingual_translation_engine": default_multilingual_translation_engine,
            "max_concurrent_tasks": settings.pipeline_workers,
            "max_concurrent_downloads": getattr(
                settings,
                "download_workers",
                settings.pipeline_workers,
            ),
        },
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "max_video_minutes": settings.max_video_minutes,
        },
        "missing": missing,
        "agent_action": agent_action,
        "restart_required": restart_required,
        "message": message,
    }
