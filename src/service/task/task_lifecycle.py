"""任务生命周期业务实现。

本模块不依赖 FastAPI。HTTP 层通过显式传入校验、文件路径和流水线回调，
把请求转换成任务记录和生命周期动作。
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Literal, Optional

from fastapi import Depends, File, Form, Header, HTTPException, Query, UploadFile

from src.config import SOURCE_VIDEO_STEM, settings as default_settings
from src.config.config import settings_scope
from src.core.downloader import clear_probe_cache_for_url
from src.handler.deps import get_probe_store, get_store, get_translation_engine_store, require_api_token
from src.handler.schemas import (
    ErrorDetail,
    ProbeBatchStatusOut,
    ProbeRecordOut,
    ProbeRecordsClearOut,
    TaskCreate,
    RetryOptions,
    TaskOut,
    TaskProbeIn,
    TaskProbeOut,
    YtDlpEnvInfo,
    _probe_record_to_out,
    to_out,
)
from src.service.probe_batch import probe_batch_manager
from src.service.plugin_plan import (
    parse_plugin_plan,
    resolve_plugin_defaults,
    resolve_plugin_plan,
    resolve_translate_concurrency,
    serialize_plugin_plan,
)
from src.service.plugin_preflight import preflight_plugin_plan
from src.plugin_system import PluginError
from src.service.task_operations import get_task_operation_lock
from src.store import DEFAULT_TRANSLATION_ENGINE_ID, ProbeStore, TaskStore, TranslationEngineStore
from src.service.asset_resolver import AssetResolver
from src.service.task.task import task_error_boundary


from fastapi import APIRouter

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class UploadTaskError(RuntimeError):
    """上传任务无法创建时使用的领域错误。"""

    def __init__(self, status_code: int, detail: Any) -> None:
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail


class LifecycleConflictError(RuntimeError):
    """Expected lifecycle state conflict suitable for HTTP 409."""


@contextmanager
def _desktop_task_admission():
    """Serialize admission with model publication, only at the route boundary.

    Keep validation, configuration snapshots, persistence and enqueue in one
    critical section. Service callbacks must not acquire this non-reentrant
    lock again; enqueue only submits background processing, never waits for it.
    """
    if os.environ.get("SUBTRANS_DESKTOP") != "1":
        yield
        return
    from src.desktop.models import model_mutation_lock

    with model_mutation_lock:
        yield


def _ensure_desktop_models_ready(need_subtitle: bool) -> None:
    """Read the coordinator snapshot while the admission lock is held."""
    if not need_subtitle or os.environ.get("SUBTRANS_DESKTOP") != "1":
        return
    from src.desktop.models import get_desktop_model_manager

    snapshot = get_desktop_model_manager().status()
    if not snapshot.get("ready", False):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DESKTOP_MODELS_NOT_READY",
                "message": "桌面模型尚未准备完成，请等待模型准备完成后重试。",
                "state": snapshot.get("state", "not_started"),
            },
        )


def _creation_runtime_inputs(
    engines: Any, config_snapshot: Any = None,
) -> tuple[Any, Any | None]:
    """Pin real engine stores to the aggregate config read used for creation."""
    if not isinstance(engines, TranslationEngineStore):
        return engines, config_snapshot
    config_snapshot = config_snapshot or engines._read()
    return TranslationEngineStore(
        provider=engines._provider, snapshot=config_snapshot
    ), config_snapshot


def require(store: Any, task_id: str) -> Any:
    rec = store.get(task_id)
    if rec is None:
        raise LookupError("任务不存在")
    return rec


def _resolve_creation_plan(
    *,
    source_type: str,
    source_lang: str,
    target_lang: str,
    mode: str,
    burn: str,
    model: str,
    engine: str,
    need_subtitle: bool,
    quality: str | None,
    tts_enabled: bool,
    tts_voice: str,
    original_voice_mode: str,
    subtitle_style: str | None = None,
    auto_segment: bool = True,
    settings: Any,
    engines: Any,
    ensure_supported_translation_languages: Callable[..., None],
    ensure_local_model_ready: Callable[..., None],
    ensure_translation_engine: Callable[..., None],
    runtime_snapshot: dict[str, Any] | None = None,
    plugin_defaults: Mapping[str, Mapping[str, str]] | None = None,
    config_snapshot: Any = None,
    plugin_manager: Any = None,
    instance_selection: Any = None,
) -> str:
    """Snapshot selected slots, retain legacy errors, then preflight factories."""
    plan_settings = settings or default_settings

    def resolve_plan() -> str:
        return resolve_plugin_plan(
            source_type=source_type,
            source_lang=source_lang,
            target_lang=target_lang,
            mode=mode,
            burn=burn,
            model=model,
            engine=engine,
            need_subtitle=need_subtitle,
            auto_segment=auto_segment,
            quality=quality,
            tts_enabled=tts_enabled,
            tts_voice=tts_voice,
            original_voice_mode=original_voice_mode,
            subtitle_style=subtitle_style,
            settings=plan_settings,
            engines=engines,
            plugin_defaults=plugin_defaults,
        )

    try:
        if runtime_snapshot:
            with settings_scope(runtime_snapshot["business"]):
                plan_json = resolve_plan()
        else:
            plan_json = resolve_plan()
    except ValueError as exc:
        # Preserve the old create-time 422 for an unknown configured engine;
        # resolving the plan now happens before readiness checks by design.
        if str(exc) in {
            "translation engine configuration does not exist",
            "translation engine store is required for subtitle tasks",
        }:
            raise HTTPException(status_code=422, detail="翻译引擎配置不存在") from exc
        if str(exc) == "local_ct2 only supports en to zh-CN or zh":
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNSUPPORTED_TRANSLATION_LANGUAGE",
                    "message": "本地翻译模型只支持源语言 en 和目标语言 zh-CN/zh。",
                },
            ) from exc
        raise
    plan = parse_plugin_plan(plan_json)
    slots = plan["slots"]
    if runtime_snapshot:
        translate = slots.get("translate")
        if translate and translate["plugin_id"] == "builtin.translation_engine":
            engine_snapshot = runtime_snapshot["engine"]
            provider = engine_snapshot["provider"]
            translate["config"].update({
                "api_type": "local_ct2" if provider == "local" else (
                    "anthropic_compatible" if provider in {"anthropic", "anthropic_compatible"}
                    else "openai_compatible"
                ),
                "base_url": engine_snapshot["baseUrl"],
                "model": engine_snapshot["model"],
                "concurrency": resolve_translate_concurrency(
                    (engine_snapshot.get("params") or {}).get("concurrency", 1)
                ),
            })
        tts = slots.get("tts")
        if tts and tts["plugin_id"] == "builtin.kokoro":
            tts_snapshot = runtime_snapshot["tts"]
            tts["config"].update({
                "speed": tts_snapshot["speed"],
                "model_id": tts_snapshot["model"] or None,
                "output_format": tts_snapshot["format"],
            })
        transcribe_slot = slots.get("transcribe")
        if transcribe_slot and transcribe_slot["plugin_id"] == "builtin.whisper":
            whisper_snapshot = runtime_snapshot.get("whisper") or {}
            if transcribe_slot["config"].get("backend") == "local_whisper":
                if isinstance(whisper_snapshot.get("wordTimestamps"), bool):
                    transcribe_slot["config"]["word_timestamps"] = whisper_snapshot["wordTimestamps"]
                raw_threads = whisper_snapshot.get("threads")
                if type(raw_threads) is int and 0 <= raw_threads <= 512:
                    transcribe_slot["config"]["cpu_threads"] = raw_threads
                raw_device = whisper_snapshot.get("device")
                if isinstance(raw_device, str):
                    normalized_device = raw_device.strip().lower()
                    if normalized_device in {"auto", "cpu", "cuda", "mps"}:
                        transcribe_slot["config"]["device"] = normalized_device

    transcribe = slots.get("transcribe")
    if transcribe and transcribe["plugin_id"] == "builtin.whisper" and not runtime_snapshot:
        snapshot_backend = transcribe["config"].get("backend")
        # The real resolver already checks the pinned local route; compatibility
        # callers without a runtime resolver retain the historic readiness hook.
        if str(model or "").partition(":")[0].strip().lower() == "replicate":
            ensure_local_model_ready(model)
        elif snapshot_backend == "local_whisper":
            ensure_local_model_ready(f"local:{transcribe['config'].get('model', '')}")

    translate = slots.get("translate")
    if translate and translate["plugin_id"] == "builtin.translation_engine":
        ensure_supported_translation_languages(engine, need_subtitle, source_lang, target_lang)
        # Avoid re-reading model/engine settings after the aggregate was pinned.
        if not runtime_snapshot:
            ensure_translation_engine(engine, need_subtitle, engines)
    tts = slots.get("tts")
    if tts and tts["plugin_id"] == "builtin.kokoro" and not runtime_snapshot:
        from src.service.model_runtime import _validate_tts_voice

        _validate_tts_voice(tts_voice, target_lang)

    if instance_selection is not None:
        from src.service.plugin_selection import build_instance_plan
        try:
            plan = parse_plugin_plan(build_instance_plan(serialize_plugin_plan(plan), instance_selection,
                                                         manager=plugin_manager, runtime_snapshot=runtime_snapshot))
        except PluginError as exc:
            raise HTTPException(status_code=422, detail=exc.to_dict()) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    business = (runtime_snapshot or {}).get("business")
    if business is None and config_snapshot is not None:
        business = default_settings.capture_business_snapshot(config_snapshot=config_snapshot)
    if business is not None:
        with settings_scope(business):
            preflight_plugin_plan(
                plan, source_lang=source_lang, target_lang=target_lang,
                plugin_manager=plugin_manager,
            )
    else:
        preflight_plugin_plan(
            plan, source_lang=source_lang, target_lang=target_lang,
            plugin_manager=plugin_manager,
        )
    return serialize_plugin_plan(plan)


@dataclass
class _CreationPrep:
    """create 前奏的中间结果：选实例、runtime 快照、plan JSON、生效的模型三元组。"""

    plugin_plan_json: str
    style_fields: dict
    runtime_config_json: str | None
    runtime_snapshot: dict[str, Any] | None
    model: str
    engine: str
    tts_voice: str


def _prepare_creation(
    *,
    source_type: str,
    source_lang: str,
    target_lang: str,
    mode: str,
    burn: str,
    model: str,
    engine: str,
    need_subtitle: bool,
    quality: str | None,
    tts_enabled: bool,
    tts_voice: str,
    original_voice_mode: str,
    subtitle_style: str | None = None,
    auto_segment: bool = True,
    plugin_instances: dict[str, str] | None,
    engines: Any,
    settings: Any,
    plugin_defaults: Mapping[str, Mapping[str, str]] | None,
    config_snapshot: Any,
    plugin_manager: Any,
    ensure_supported_translation_languages: Callable[..., None],
    ensure_local_model_ready: Callable[..., None],
    ensure_translation_engine: Callable[..., None],
    resolve_runtime: Callable[..., Any] | None,
    error_422: Callable[[Any], Exception],
    pre_plan_check: Callable[[], None] | None = None,
) -> _CreationPrep:
    """URL / 上传建任务共用的前奏：选实例、解 runtime、解析 plan。

    pre_plan_check 是调用方在解析 plan 之前必须跑的特有校验
    （upload 的扩展名检查原来就夹在 runtime 和 plan 之间，顺序不能动）；
    url 不传。
    """
    selected_plugins = resolve_plugin_defaults(plugin_defaults if plugin_defaults is not None else {})
    runtime_snapshot = None
    runtime_config_json = None
    runtime_engines = engines
    instance_selection = None
    effective_model, effective_engine, effective_voice = model, engine, tts_voice
    if resolve_runtime is not None and plugin_defaults is None:
        from src.service.plugin_selection import prepare_instance_selection
        from src.config.config_repository import get_config_provider
        runtime_engines, config_snapshot = _creation_runtime_inputs(engines, config_snapshot)
        config_snapshot = config_snapshot or get_config_provider().read()
        try:
            instance_selection = prepare_instance_selection(
                config_snapshot, plugin_instances,
                request_model=model, engine=engine, tts_voice=tts_voice,
                source_type=source_type, need_subtitle=need_subtitle, tts_enabled=tts_enabled,
                original_voice_mode=original_voice_mode, manager=plugin_manager,
            )
        except PluginError as exc:
            raise error_422(exc.to_dict()) from exc
        except ValueError as exc:
            raise error_422(str(exc)) from exc
        config_snapshot = instance_selection.config_snapshot
        selected_plugins = instance_selection.plugin_defaults
        effective_model, effective_engine, effective_voice = (
            instance_selection.request_model, instance_selection.engine, instance_selection.tts_voice
        )
    if resolve_runtime is not None:
        runtime_engines, config_snapshot = _creation_runtime_inputs(engines, config_snapshot)
        runtime_kwargs = dict(
            engine=effective_engine,
            need_subtitle=need_subtitle,
            request_model=effective_model,
            source_lang=source_lang,
            target_lang=target_lang,
            tts_enabled=tts_enabled,
            tts_voice=effective_voice,
            engines=runtime_engines,
            ensure_local_model_ready=ensure_local_model_ready,
            plugin_defaults=selected_plugins,
            compat_settings=settings or default_settings,
        )
        if config_snapshot is not None:
            runtime_kwargs["config_snapshot"] = config_snapshot
        runtime_snapshot = resolve_runtime(**runtime_kwargs).snapshot
        runtime_config_json = json.dumps(runtime_snapshot, ensure_ascii=False, separators=(",", ":"))

    if pre_plan_check is not None:
        pre_plan_check()

    from src.core.subtitle_style import freeze, preset, style_fields
    snapshot = None
    if need_subtitle:
        business = (runtime_snapshot or {}).get("business")
        if business is None:
            business = config_snapshot.values["business"] if config_snapshot else {}
        try:
            chosen = preset(subtitle_style) if subtitle_style else business.get("default_subtitle_style")
            snapshot = freeze(chosen if chosen is not None else preset())
        except ValueError as exc:
            raise error_422("无效的字幕样式") from exc
    subtitle_style = snapshot["selection"].get("preset") if snapshot else None
    plugin_plan_json = _resolve_creation_plan(
        source_type=source_type,
        source_lang=source_lang,
        target_lang=target_lang,
        mode=mode,
        burn=burn,
        model=(runtime_snapshot or {}).get("whisper", {}).get("model") or effective_model,
        engine=effective_engine,
        need_subtitle=need_subtitle,
        auto_segment=auto_segment,
        quality=quality,
        tts_enabled=tts_enabled,
        tts_voice=(runtime_snapshot or {}).get("tts", {}).get("voice") or effective_voice,
        original_voice_mode=original_voice_mode,
        subtitle_style=subtitle_style,
        settings=settings,
        engines=runtime_engines,
        ensure_supported_translation_languages=ensure_supported_translation_languages,
        ensure_local_model_ready=ensure_local_model_ready,
        ensure_translation_engine=ensure_translation_engine,
        runtime_snapshot=runtime_snapshot,
        plugin_defaults=selected_plugins,
        config_snapshot=config_snapshot,
        plugin_manager=plugin_manager,
        instance_selection=instance_selection,
    )
    if snapshot:
        plan = parse_plugin_plan(plugin_plan_json)
        slot = plan["slots"].get("render.subtitle")
        if slot and slot["plugin_id"] == "builtin.ffmpeg_render":
            slot["config"]["styleSnapshot"] = snapshot
            plugin_plan_json = serialize_plugin_plan(plan)
        elif slot and snapshot["selection"]["kind"] == "custom" and burn == "hard":
            raise error_422("渲染插件不支持自定义字幕样式")
    return _CreationPrep(
        style_fields=style_fields(snapshot) if snapshot else {},
        plugin_plan_json=plugin_plan_json,
        runtime_config_json=runtime_config_json,
        runtime_snapshot=runtime_snapshot,
        model=effective_model,
        engine=effective_engine,
        tts_voice=effective_voice,
    )


def create_url_task(
    *,
    body: Any,
    store: Any,
    engines: Any,
    ensure_supported_translation_languages: Callable[..., None],
    ensure_local_model_ready: Callable[..., None],
    ensure_translation_engine: Callable[..., None],
    resolve_runtime: Callable[..., Any] | None = None,
    task_origin: str = "web",
    settings: Any = None,
    plugin_defaults: Mapping[str, Mapping[str, str]] | None = None,
    config_snapshot: Any = None,
    plugin_manager: Any = None,
) -> tuple[Any, bool]:
    """校验并创建 URL 任务；入队由 HTTP 门面在冲突检查后完成。"""

    subtitle_style = (getattr(body, "subtitleStyle", None) or "").strip() or None
    prep = _prepare_creation(
        source_type="url",
        source_lang=body.sourceLang,
        target_lang=body.targetLang,
        mode=body.mode,
        burn=body.burn,
        model=body.model,
        engine=body.engine,
        need_subtitle=body.needSubtitle,
        auto_segment=getattr(body, "autoSegment", None) is not False,
        quality=body.quality,
        tts_enabled=body.ttsEnabled,
        tts_voice=body.ttsVoice,
        original_voice_mode=body.originalVoiceMode,
        subtitle_style=subtitle_style,
        plugin_instances=getattr(body, "pluginInstances", None),
        engines=engines,
        settings=settings,
        plugin_defaults=plugin_defaults,
        config_snapshot=config_snapshot,
        plugin_manager=plugin_manager,
        ensure_supported_translation_languages=ensure_supported_translation_languages,
        ensure_local_model_ready=ensure_local_model_ready,
        ensure_translation_engine=ensure_translation_engine,
        resolve_runtime=resolve_runtime,
        error_422=lambda detail: HTTPException(status_code=422, detail=detail),
    )
    return store.create_if_no_recent_active(
        url=body.url,
        source_lang=body.sourceLang,
        target_lang=body.targetLang,
        mode=body.mode,
        burn=body.burn,
        model=prep.model,
        engine=prep.engine,
        need_subtitle=body.needSubtitle,
        quality=body.quality,
        task_origin="mcp" if task_origin.strip().lower() == "mcp" else "web",
        tts_enabled=body.ttsEnabled,
        tts_voice=(prep.runtime_snapshot or {}).get("tts", {}).get("voice") or prep.tts_voice,
        original_voice_mode=body.originalVoiceMode,
        **prep.style_fields,
        plugin_plan_json=prep.plugin_plan_json,
        runtime_config_json=prep.runtime_config_json,
        webhook_url=getattr(body, "webhookUrl", None),
    )


def create_upload_task(
    *,
    file: Any,
    source_lang: str,
    target_lang: str,
    mode: str,
    burn: str,
    model: str,
    engine: str,
    need_subtitle: bool,
    tts_enabled: bool,
    tts_voice: str,
    original_voice_mode: str,
    subtitle_style: str | None = None,
    auto_segment: bool = True,
    store: Any,
    engines: Any,
    settings: Any,
    task_dir: Callable[[str], Path],
    probe_duration: Callable[[Path, str], float | None],
    enqueue_pipeline: Callable[[str], None],
    release_lock: Callable[[str], None],
    ensure_supported_translation_languages: Callable[..., None],
    ensure_local_model_ready: Callable[..., None],
    ensure_translation_engine: Callable[..., None],
    upload_error: Callable[..., Exception],
    resolve_runtime: Callable[..., Any] | None = None,
    http_exception_type: type[BaseException],
    source_video_stem: str,
    upload_video_extensions: set[str],
    plugin_defaults: Mapping[str, Mapping[str, str]] | None = None,
    config_snapshot: Any = None,
    plugin_manager: Any = None,
    plugin_instances: dict[str, str] | None = None,
) -> Any:
    """保存上传文件、校验媒体并创建任务。"""

    if tts_enabled and not need_subtitle:
        raise UploadTaskError(422, "配音需要启用字幕翻译")
    max_upload_bytes = settings.max_upload_mb * 1024 * 1024
    filename = (file.filename or "").strip()
    ext = Path(filename).suffix.lower()

    def _check_video_extension() -> None:
        if ext not in upload_video_extensions:
            supported_formats = sorted(upload_video_extensions)
            raise upload_error(
                400,
                code="UNSUPPORTED_FORMAT",
                message=f"不支持的视频格式：{ext or '未知'}（支持 {', '.join(supported_formats)}）",
                limits={"supportedFormats": supported_formats},
                suggestion="请将视频转换为受支持的格式后重新上传。",
            )

    normalized_style = (
        subtitle_style.strip() or None
        if isinstance(subtitle_style, str)
        else None
    )
    prep = _prepare_creation(
        source_type="upload",
        source_lang=source_lang,
        target_lang=target_lang,
        mode=mode,
        burn=burn,
        model=model,
        engine=engine,
        need_subtitle=need_subtitle,
        auto_segment=auto_segment,
        quality="480p",
        tts_enabled=tts_enabled,
        tts_voice=tts_voice,
        original_voice_mode=original_voice_mode,
        subtitle_style=normalized_style,
        plugin_instances=plugin_instances,
        engines=engines,
        settings=settings,
        plugin_defaults=plugin_defaults,
        config_snapshot=config_snapshot,
        plugin_manager=plugin_manager,
        ensure_supported_translation_languages=ensure_supported_translation_languages,
        ensure_local_model_ready=ensure_local_model_ready,
        ensure_translation_engine=ensure_translation_engine,
        resolve_runtime=resolve_runtime,
        error_422=lambda detail: UploadTaskError(422, detail),
        pre_plan_check=_check_video_extension,
    )
    model, engine, tts_voice = prep.model, prep.engine, prep.tts_voice
    rec = store.create(
        url=filename,
        source_lang=source_lang,
        target_lang=target_lang,
        mode=mode,
        burn=burn,
        model=model,
        engine=engine,
        source_type="upload",
        need_subtitle=need_subtitle,
        title=Path(filename).stem or "上传的视频",
        tts_enabled=tts_enabled,
        tts_voice=tts_voice,
        original_voice_mode=original_voice_mode,
        **prep.style_fields,
        plugin_plan_json=prep.plugin_plan_json,
        runtime_config_json=prep.runtime_config_json,
    )

    directory = task_dir(rec.id)
    dest_part = directory / f"{source_video_stem}{ext}.part"
    dest = directory / f"{source_video_stem}{ext}"

    def _rollback_upload() -> None:
        store.delete(rec.id)
        shutil.rmtree(directory, ignore_errors=True)

    try:
        directory.mkdir(parents=True, exist_ok=True)
        written_bytes = 0
        with dest_part.open("wb") as output:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                written_bytes += len(chunk)
                if written_bytes > max_upload_bytes:
                    raise upload_error(
                        413,
                        code="UPLOAD_TOO_LARGE",
                        message=f"上传文件大小超过最大限制 ({settings.max_upload_mb} MB)",
                        limits={"maxMb": settings.max_upload_mb},
                        suggestion="请压缩或切分视频，也可以改用 URL 任务模式。",
                    )
                output.write(chunk)
    except http_exception_type:
        _rollback_upload()
        raise
    except Exception as exc:
        _rollback_upload()
        raise UploadTaskError(500, "保存上传文件失败") from exc
    finally:
        file.file.close()

    try:
        if not dest_part.exists() or dest_part.stat().st_size == 0:
            raise UploadTaskError(400, "上传的视频文件为空")
        duration_sec = probe_duration(dest_part, settings.ffprobe_bin)
    except UploadTaskError:
        _rollback_upload()
        raise
    except Exception as exc:
        _rollback_upload()
        raise UploadTaskError(500, "视频时长探测失败") from exc

    if duration_sec is None:
        _rollback_upload()
        raise UploadTaskError(400, "无法解析视频时长，请确认文件格式正确且 ffprobe 可用")

    if duration_sec > settings.max_video_minutes * 60:
        _rollback_upload()
        release_lock(rec.id)
        raise upload_error(
            400,
            code="UPLOAD_DURATION_EXCEEDED",
            message=(
                f"视频时长 ({duration_sec / 60:.1f} 分钟) 超过最大限制 "
                f"({settings.max_video_minutes} 分钟)"
            ),
            limits={
                "maxMinutes": settings.max_video_minutes,
                "durationMinutes": round(duration_sec / 60, 1),
            },
            suggestion="请裁剪或切分视频后重新上传。",
        )

    try:
        dest_part.replace(dest)
        enqueue_pipeline(rec.id)
    except UploadTaskError:
        _rollback_upload()
        raise
    except Exception as exc:
        _rollback_upload()
        raise UploadTaskError(500, "提交上传任务失败") from exc

    return store.get(rec.id) or rec


def list_tasks(
    *,
    store: Any,
    to_out: Callable[..., Any],
    offset: int = 0,
    limit: int = 50,
    before_id: str | None = None,
    after_id: str | None = None,
    origin: str | None = None,
) -> list[Any]:
    return [
        to_out(r)
        for r in store.list(
            limit=limit,
            offset=offset,
            before_id=before_id,
            after_id=after_id,
            task_origin=origin,
        )
    ]


def get_task(*, store: Any, task_id: str, to_out: Callable[..., Any]) -> Any:
    return to_out(require(store, task_id))


def delete_task(
    *,
    store: Any,
    task_id: str,
    task_dir: Callable[[str], Path],
    cleanup_partial_artifacts: Callable[[str], None],
    release_lock: Callable[[str], None],
) -> None:
    with get_task_operation_lock(task_id):
        rec = require(store, task_id)
        if rec.is_cancelling:
            raise LifecycleConflictError("任务正在取消，请稍后再试")
        if rec.status not in {"SUCCESS", "FAILED", "CANCELLED"}:
            raise LifecycleConflictError("任务运行中，请先等待或调用取消接口")
        conditional_delete = getattr(store, "delete_if_status", None)
        if callable(conditional_delete):
            deleted = conditional_delete(task_id, (rec.status,))
            if not deleted:
                raise LifecycleConflictError("任务状态已变化，请稍后重试")
        else:
            store.delete(task_id)
        cleanup_partial_artifacts(task_id)
        AssetResolver.cleanup_cancelled_artifacts(
            task_id, current_step=rec.current_step, source_type=rec.source_type
        )
        shutil.rmtree(task_dir(task_id), ignore_errors=True)
        release_lock(task_id)


def cancel_task(
    *,
    store: Any,
    task_id: str,
    cancel_pipeline: Callable[[str], None],
    to_out: Callable[..., Any],
) -> Any:
    with get_task_operation_lock(task_id):
        rec = require(store, task_id)
        if str(rec.current_step or "").startswith(("reburn:", "subtitle_edit:")):
            raise LifecycleConflictError("字幕操作进行中，请稍后重试")
        if rec.status in {"SUCCESS", "FAILED", "CANCELLED"}:
            raise LifecycleConflictError("任务非运行状态，无法取消")
        cancel_pipeline(task_id)
        return to_out(store.get(task_id) or rec)


def _refresh_download(plan):
    from src.config.config_repository import read_config_snapshot
    from src.config.endpoint import valid_download_proxy

    snapshot = read_config_snapshot().values
    business = snapshot["business"]
    slot = plan["slots"].get("download")
    if not slot or slot["plugin_id"] not in {"builtin.ytdlp", "builtin.cobalt"}:
        return
    config = slot["config"]
    instance = snapshot.get("plugins", {}).get("byId", {}).get(slot.get("instance_id"), {})
    if instance.get("plugin_id") == slot["plugin_id"] and "proxy" in instance.get("config", {}):
        config.update(proxy=instance["config"]["proxy"], proxy_from_instance=True)
    elif instance or not config.get("proxy_from_instance"):
        config.pop("proxy_from_instance", None)
        config["proxy"] = business.get("download_proxy") or None
    if config.get("proxy") and not valid_download_proxy(config["proxy"]):
        raise LifecycleConflictError("下载代理地址无效或含有不支持的凭据")
    mode = business.get("cookies_mode", "when_needed")
    config["cookies_mode"] = mode
    config["cookies_ref"] = (
        "settings:cookies_file" if mode != "off" and business.get("cookies_file") else None
    )


def retry_task(
    *,
    download_settings: str | None = None,
    store: Any,
    task_id: str,
    enqueue_pipeline: Callable[[str], None],
    to_out: Callable[..., Any],
) -> Any:
    with get_task_operation_lock(task_id):
        rec = require(store, task_id)
        if rec.status not in {"FAILED", "CANCELLED"}:
            raise LifecycleConflictError("只有失败或已取消任务可以重试")
        original_status = rec.status
        original_progress = rec.progress
        original_step = rec.current_step
        original_error = rec.error
        # Leave NULL plans for Runner's first atomic legacy migration.
        from src.service.asset_resolver import task_dir

        is_url = getattr(rec, "source_type", None) == "url"
        mode = download_settings or ("latest" if original_step == "DOWNLOADING" else "original")
        fields = dict(status="PENDING", progress=0, current_step=None, error=None, error_code=None)
        if rec.plugin_plan_json is not None:
            plan = parse_plugin_plan(rec.plugin_plan_json)
            if is_url and mode == "latest":
                _refresh_download(plan)
                fields["plugin_plan_json"] = serialize_plugin_plan(plan)
                parse_plugin_plan(fields["plugin_plan_json"])
        conditional_update = getattr(store, "update_if_status", None)
        if callable(conditional_update):
            updated = conditional_update(task_id, (original_status,), **fields)
            if updated is None:
                raise LifecycleConflictError("任务状态已变化，请稍后重试")
        else:
            updated = store.update(task_id, **fields)
        try:
            if is_url and mode == "latest":
                clear_probe_cache_for_url(rec.url)
            enqueue_pipeline(task_id)
        except Exception:
            rollback_fields = dict(
                status=original_status,
                progress=original_progress,
                current_step=original_step,
                error=original_error,
                error_code=getattr(rec, "error_code", None),
                plugin_plan_json=rec.plugin_plan_json,
            )
            try:
                if callable(conditional_update):
                    # Keep a worker that claimed the retry from being overwritten.
                    conditional_update(task_id, ("PENDING",), **rollback_fields)
                else:
                    # Legacy stores have no CAS primitive; check before restoring.
                    current = store.get(task_id)
                    if current is not None and current.status == "PENDING":
                        store.update(task_id, **rollback_fields)
            except Exception:
                # The enqueue error is the actionable failure and must be preserved.
                pass
            raise
        if is_url:
            directory = task_dir(task_id)
            try:
                directory.mkdir(parents=True, exist_ok=True)
                (directory / "retry-settings.json").write_text(
                    json.dumps({"mode": mode, "at": int(time.time() * 1000)})
                )
            except OSError:
                # A metadata write cannot undo an already claimed retry.
                pass
        return to_out(updated)


# HTTP endpoints are kept in this module so the lifecycle router owns the
# complete route registration.  Mutable application dependencies are resolved
# through handler.tasks at call time for backwards compatible monkeypatching.


@router.post("", response_model=TaskOut, status_code=201, dependencies=[Depends(require_api_token)])
def create_task_route(
    body: TaskCreate,
    store: TaskStore = Depends(get_store),
    engines: TranslationEngineStore = Depends(get_translation_engine_store),
    task_origin: str = Header("web", alias="X-Task-Origin"),
) -> TaskOut:
    from src.handler import tasks as compat

    with _desktop_task_admission():
        _ensure_desktop_models_ready(body.needSubtitle)
        rec, created = compat._task_lifecycle.create_url_task(
            body=body,
            store=store,
            engines=engines,
            ensure_supported_translation_languages=compat._ensure_supported_translation_languages,
            ensure_local_model_ready=compat._ensure_local_model_ready,
            ensure_translation_engine=compat._ensure_translation_engine,
            resolve_runtime=compat.resolve_runtime,
            task_origin=task_origin,
            settings=compat.settings,
        )
        if not created:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "TASK_ALREADY_RUNNING",
                    "message": "该 URL 已有任务正在处理，请复用现有 task_id",
                    "taskId": rec.id,
                },
            )
        try:
            compat.enqueue_pipeline(rec.id)
        except Exception:
            try:
                store.delete_if_status(rec.id, ("PENDING",))
            except Exception:
                # Preserve the enqueue failure if cleanup itself is unavailable.
                pass
            raise
        return compat.to_out(rec)


@router.post("/upload", response_model=TaskOut, status_code=201, dependencies=[Depends(require_api_token)])
def create_upload_task_route(
    file: UploadFile = File(..., description="本地视频文件"),
    sourceLang: str = Form("en", min_length=1),
    targetLang: str = Form("zh-CN", min_length=1),
    mode: Literal["mono", "bilingual"] = Form("mono"),
    burn: Literal["hard", "soft"] = Form("hard"),
    model: str = Form("local:tiny", min_length=1),
    engine: str = Form(DEFAULT_TRANSLATION_ENGINE_ID, min_length=1),
    needSubtitle: bool = Form(True),
    autoSegment: bool = Form(True),
    ttsEnabled: bool = Form(False),
    ttsVoice: str = Form("auto"),
    originalVoiceMode: Literal["keep", "lower", "replace"] = Form("keep"),
    subtitleStyle: Optional[str] = Form(None),
    pluginInstances: Optional[str] = Form(None),
    store: TaskStore = Depends(get_store),
    engines: TranslationEngineStore = Depends(get_translation_engine_store),
) -> TaskOut:
    from src.handler import tasks as compat

    try:
        plugin_instances = json.loads(pluginInstances) if pluginInstances is not None else None
        if plugin_instances is not None and (
            not isinstance(plugin_instances, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in plugin_instances.items()
            )
        ):
            raise ValueError("pluginInstances must be a stage-to-instance mapping")
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="pluginInstances 必须是有效的阶段到实例 JSON 对象") from exc

    with _desktop_task_admission():
        _ensure_desktop_models_ready(needSubtitle)
        try:
            rec = compat._task_lifecycle.create_upload_task(
                file=file,
                source_lang=sourceLang,
                target_lang=targetLang,
                mode=mode,
                burn=burn,
                model=model,
                engine=engine,
                need_subtitle=needSubtitle,
                auto_segment=autoSegment is not False,
                tts_enabled=ttsEnabled,
                tts_voice=ttsVoice,
                original_voice_mode=originalVoiceMode,
                subtitle_style=subtitleStyle if isinstance(subtitleStyle, str) else None,
                store=store,
                engines=engines,
                settings=compat.settings,
                task_dir=compat.task_dir,
                probe_duration=compat.probe_duration,
                enqueue_pipeline=compat.enqueue_pipeline,
                release_lock=compat.release_lock,
                ensure_supported_translation_languages=compat._ensure_supported_translation_languages,
                ensure_local_model_ready=compat._ensure_local_model_ready,
                ensure_translation_engine=compat._ensure_translation_engine,
                upload_error=compat._upload_error,
                resolve_runtime=compat.resolve_runtime,
                http_exception_type=HTTPException,
                source_video_stem=SOURCE_VIDEO_STEM,
                upload_video_extensions=compat._UPLOAD_VIDEO_EXTS,
                plugin_instances=plugin_instances,
            )
        except compat._task_lifecycle.UploadTaskError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        return compat.to_out(rec)


@router.get("", response_model=List[TaskOut], dependencies=[Depends(require_api_token)])
def list_tasks_route(
    offset: int = Query(0, ge=0, description="跳过前 N 条记录"),
    limit: int = Query(50, ge=1, le=200, description="单页最大记录数，取值范围 1 到 200，默认 50"),
    before_id: Optional[str] = Query(None, description="游标：仅返回 ID 早于该任务的记录"),
    after_id: Optional[str] = Query(None, description="游标：仅返回 ID 晚于该任务的记录"),
    origin: Optional[Literal["web", "mcp"]] = Query(None, description="任务来源"),
    store: TaskStore = Depends(get_store),
) -> List[TaskOut]:
    from src.handler import tasks as compat

    return compat._task_lifecycle.list_tasks(
        store=store,
        to_out=compat.to_out,
        offset=offset,
        limit=limit,
        before_id=before_id,
        after_id=after_id,
        origin=origin,
    )


@router.get("/{task_id}", response_model=TaskOut, dependencies=[Depends(require_api_token)])
def get_task_route(task_id: str, store: TaskStore = Depends(get_store)) -> TaskOut:
    from src.handler import tasks as compat

    try:
        return compat._task_lifecycle.get_task(store=store, task_id=task_id, to_out=compat.to_out)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="任务不存在") from exc


@router.post("/probe", response_model=TaskProbeOut, dependencies=[Depends(require_api_token)])
def probe_task_route(
    body: TaskProbeIn,
    probes: ProbeStore = Depends(get_probe_store),
) -> TaskProbeOut:
    from src.handler import tasks as compat

    if body.cookiesFromBrowser and not compat.settings.allow_cookies_from_browser:
        raise HTTPException(
            status_code=409,
            detail=ErrorDetail(
                code="BROWSER_COOKIES_DISABLED",
                message="浏览器 Cookie 探测未启用",
                suggestion="请在 Redis 业务配置中启用 allow_cookies_from_browser 后重试。",
            ).model_dump(exclude_none=True),
        )
    try:
        result, _record = compat._task_runtime.probe_and_record(
            url=body.url,
            cookies_from_browser=body.cookiesFromBrowser,
            plugin_instances=body.pluginInstances,
            quality=body.quality,
            probes=probes,
            probe_video=compat.probe_video,
            probe_batch_manager=compat.probe_batch_manager,
        )
    except PluginError as exc:
        raise HTTPException(status_code=422, detail=exc.to_dict()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return TaskProbeOut(
        errorCode=getattr(result, "error_code", None),
        ok=result.ok,
        title=result.title,
        extractor=result.extractor,
        duration=result.duration,
        formatsCount=result.formats_count,
        webpageUrl=result.webpage_url,
        reason=result.reason,
        detail=result.detail,
        cached=result.cached,
        language=result.language,
        availableQualities=result.available_qualities,
        formats=result.formats,
        thumbnail=result.thumbnail,
        uploader=result.uploader,
    )


@router.get("/probe/startup-status", response_model=ProbeBatchStatusOut, dependencies=[Depends(require_api_token)])
def get_probe_startup_status_route() -> ProbeBatchStatusOut:
    from src.handler import tasks as compat

    return ProbeBatchStatusOut.model_validate(compat.probe_batch_manager.status())


@router.get("/probe/records", response_model=List[ProbeRecordOut], dependencies=[Depends(require_api_token)])
def list_probe_records_route(
    limit: int = Query(50, ge=1, le=500),
    probes: ProbeStore = Depends(get_probe_store),
) -> List[ProbeRecordOut]:
    from src.handler import tasks as compat

    return [
        _probe_record_to_out(r)
        for r in compat._task_runtime.list_probe_records(limit=limit, probes=probes)
    ]


@router.delete("/probe/records", response_model=ProbeRecordsClearOut, dependencies=[Depends(require_api_token)])
def clear_probe_records_route(
    probes: ProbeStore = Depends(get_probe_store),
) -> ProbeRecordsClearOut:
    from src.handler import tasks as compat

    return ProbeRecordsClearOut(deleted=compat._task_runtime.clear_probe_records(probes=probes))


@router.delete("/probe/records/{record_id}", status_code=204, dependencies=[Depends(require_api_token)])
def delete_probe_record_route(
    record_id: str,
    probes: ProbeStore = Depends(get_probe_store),
) -> None:
    from src.handler import tasks as compat

    if not compat._task_runtime.delete_probe_record(record_id=record_id, probes=probes):
        raise HTTPException(status_code=404, detail="测试记录不存在")


@router.get("/probe/ytdlp-info", response_model=YtDlpEnvInfo, dependencies=[Depends(require_api_token)])
def get_ytdlp_info_route() -> YtDlpEnvInfo:
    from src.handler import tasks as compat
    return YtDlpEnvInfo.model_validate(compat._task_runtime.ytdlp_info(compat.settings))


@router.delete("/{task_id}", status_code=204, dependencies=[Depends(require_api_token)])
@task_error_boundary
def delete_task_route(task_id: str, store: TaskStore = Depends(get_store)) -> None:
    from src.handler import tasks as compat

    compat._task_lifecycle.delete_task(
        store=store,
        task_id=task_id,
        task_dir=compat.task_dir,
        cleanup_partial_artifacts=compat._cleanup_partial_artifacts,
        release_lock=compat.release_lock,
    )


@router.post("/{task_id}/cancel", response_model=TaskOut, dependencies=[Depends(require_api_token)])
@task_error_boundary
def cancel_task_route(task_id: str, store: TaskStore = Depends(get_store)) -> TaskOut:
    from src.handler import tasks as compat

    return compat._task_lifecycle.cancel_task(
        store=store,
        task_id=task_id,
        cancel_pipeline=compat.cancel_pipeline,
        to_out=compat.to_out,
    )


@router.post("/{task_id}/retry", response_model=TaskOut, dependencies=[Depends(require_api_token)])
@task_error_boundary
def retry_task_route(
    task_id: str,
    store: TaskStore = Depends(get_store),
    body: RetryOptions | None = None,
) -> TaskOut:
    from src.handler import tasks as compat

    with _desktop_task_admission():
        rec = compat._task_lifecycle.require(store, task_id)
        _ensure_desktop_models_ready(bool(rec.need_subtitle))
        if str(rec.model or "").partition(":")[0].strip().lower() == "replicate":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "REPLICATE_BACKEND_REMOVED",
                    "message": "该历史任务使用已移除的 Replicate 转写，请新建任务并选择本地 Whisper 模型",
                },
            )
        return compat._task_lifecycle.retry_task(
            download_settings=body.downloadSettings if body else None,
            store=store,
            task_id=task_id,
            enqueue_pipeline=compat.enqueue_pipeline,
            to_out=compat.to_out,
        )
