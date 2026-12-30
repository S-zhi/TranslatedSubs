"""字幕编辑相关路由（业务域：subtitle_editor）。

提供：
  - GET   /api/tasks/{id}/subtitles        解析 original / translated 为结构化 JSON
  - PUT   /api/tasks/{id}/subtitles        保存编辑后的单轨 SRT（覆盖或写入版本文件）
  - PUT   /api/tasks/{id}/subtitles/batch  原子联合保存双轨/单轨编辑后的 SRT
  - POST  /api/tasks/{id}/subtitles/burn   基于当前 SRT 重新烧录成品视频
  - GET   /api/tasks/{id}/subtitles/burn/status   最近一次后台重烧结果

保存与重烧共用任务操作锁和状态认领；重烧只执行任务保存的 render.subtitle 插槽。
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path
from contextlib import contextmanager
from typing import Generator, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from src.config import ORIGINAL_SRT, OUTPUT_VIDEO_NAMES, TRANSLATED_SRT, task_dir
from src.core.ass_utils import remove_ass_artifact
from src.core.srt_utils import Subtitle, parse_srt, read_srt_content, write_srt
from src.handler.deps import get_store, require_api_token
from src.plugin_system import PluginCancelled, PluginError
from src.service.subtitle_reburn import (
    SubtitleOperationError,
    SubtitlePublication,
    _sync_directory,
    discard_subtitle_publication,
    read_reburn_status,
    reburn_task,
    require_terminal_task,
    restore_operation,
)
from src.service.task_operations import get_task_operation_lock
from src.store import TaskStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tasks", tags=["subtitle-editor"])

# 编辑保存的并发写：每个 task_id 一把锁，避免边写边读竞态
class _LockEntry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ref_count = 0


_write_locks: dict[str, _LockEntry] = {}
_write_locks_guard = threading.Lock()
_MAX_WRITE_LOCKS = 1000


def _prune_unlocked_locks_locked() -> None:
    """清理无活性绑定的锁条目（ref_count <= 0）。必须在持有 _write_locks_guard 时调用。"""
    to_remove = [tid for tid, entry in _write_locks.items() if entry.ref_count <= 0]
    for tid in to_remove:
        _write_locks.pop(tid, None)


@contextmanager
def task_write_lock(task_id: str) -> Generator[None, None, None]:
    """RAII 风格任务写锁上下文管理器，安全维护 ref_count 并在无活跃引用时自动清除。"""
    with _write_locks_guard:
        entry = _write_locks.get(task_id)
        if entry is None:
            if len(_write_locks) >= _MAX_WRITE_LOCKS:
                _prune_unlocked_locks_locked()
            entry = _LockEntry()
            _write_locks[task_id] = entry
        entry.ref_count += 1

    try:
        with get_task_operation_lock(task_id), entry.lock:
            yield
    finally:
        with _write_locks_guard:
            entry.ref_count -= 1
            if entry.ref_count <= 0:
                _write_locks.pop(task_id, None)


def _lock_for(task_id: str) -> threading.Lock:
    """为兼容性保留，获取或创建任务的底层 Lock 对象。"""
    with _write_locks_guard:
        entry = _write_locks.get(task_id)
        if entry is None:
            if len(_write_locks) >= _MAX_WRITE_LOCKS:
                _prune_unlocked_locks_locked()
            entry = _LockEntry()
            _write_locks[task_id] = entry
        return entry.lock


def release_lock(task_id: str) -> None:
    """清理进程内锁字典 _write_locks 中的任务锁（若无活跃持有者），防止内存泄漏。"""
    with _write_locks_guard:
        entry = _write_locks.get(task_id)
        if entry is not None and entry.ref_count <= 0:
            _write_locks.pop(task_id, None)


def _require(store: TaskStore, task_id: str):
    rec = store.get(task_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return rec


_Locale = Literal["original", "translated"]
_LOCALE_TO_FILENAME = {"original": ORIGINAL_SRT, "translated": TRANSLATED_SRT}
_VERSION_RE = re.compile(r"[A-Za-z0-9._-]{1,16}")
_VERSION_FILE_PATTERNS = tuple(
    re.compile(
        rf"^{re.escape(Path(filename).stem)}\.(?P<version>[A-Za-z0-9._-]{{1,16}}){re.escape(Path(filename).suffix)}$"
    )
    for filename in (ORIGINAL_SRT, TRANSLATED_SRT)
)


def _normalize_version(v: Optional[str]) -> Optional[str]:
    """校验并规范化字幕版本号。None / 空串代表当前主字幕；拒绝路径穿越与非法字符。"""
    if v is None or v == "":
        return None
    if ".." in v or v.startswith(".") or v.endswith(".") or not _VERSION_RE.fullmatch(v):
        raise ValueError("version 仅支持字母/数字/点/下划线/连字符，长度 1-16，且不能以点开头/结尾或包含 ..")
    return v


# ---------- Pydantic 模型 ----------

class SubtitleEntry(BaseModel):
    """前端编辑用单条字幕。id 用于让前端在编辑期稳定引用某一行。"""

    id: str = Field(default_factory=lambda: "sub_" + uuid.uuid4().hex[:8])
    index: int = Field(ge=1)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str

    @field_validator("end")
    @classmethod
    def _end_after_start(cls, v: float, info):
        start = info.data.get("start")
        if start is not None and v <= start:
            # 零时长（end == start）或逆序（end < start）均不合法，直接 422
            raise ValueError("end 必须大于 start")
        return v


class SubtitleDocument(BaseModel):
    """PUT 请求体：一条 locale 的全部字幕。"""

    locale: _Locale
    entries: List[SubtitleEntry] = Field(min_length=1)
    # 可选：写入版本文件而不是覆盖。例 "v2" -> original.v2.srt
    version: Optional[str] = None

    @field_validator("version")
    @classmethod
    def _validate_version(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_version(v)


class SubtitleUpdateOut(BaseModel):
    ok: bool = True
    taskId: str
    locale: _Locale
    path: str  # 落盘的文件名（相对任务目录）
    count: int


class SubtitleBatchItem(BaseModel):
    """批量保存中的单条轨道字幕。"""

    locale: _Locale
    entries: List[SubtitleEntry] = Field(min_length=1)


class SubtitleBatchRequest(BaseModel):
    """PUT /subtitles/batch 请求体：支持单轨或双轨原子保存。"""

    documents: List[SubtitleBatchItem] = Field(min_length=1, max_length=2)
    version: Optional[str] = None

    @field_validator("version")
    @classmethod
    def _validate_version(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_version(v)

    @model_validator(mode="after")
    def _unique_locales(self) -> "SubtitleBatchRequest":
        locales = [doc.locale for doc in self.documents]
        if len(set(locales)) != len(locales):
            raise ValueError("documents 中的 locale 不能重复")
        return self


class SubtitleBatchUpdateOut(BaseModel):
    ok: bool = True
    taskId: str
    items: List[SubtitleUpdateOut]
    count: int


class SubtitlesOut(BaseModel):
    taskId: str
    title: Optional[str] = None
    burn: str
    hasOriginal: bool
    hasTranslated: bool
    original: List[SubtitleEntry] = Field(default_factory=list)
    translated: List[SubtitleEntry] = Field(default_factory=list)
    currentVersion: Optional[str] = None
    versions: List[str] = Field(default_factory=list)


class ReburnOut(BaseModel):
    ok: bool = True
    taskId: str
    mode: str
    outputPath: Optional[str] = None  # 同步路径；后台模式下可能为 None


# ---------- 辅助 ----------

def _list_subtitle_versions(d: Path) -> List[str]:
    """扫描任务目录下合法的字幕历史版本（original.<ver>.srt / translated.<ver>.srt），去重排序。"""
    if not d.is_dir():
        return []
    resolved_dir = d.resolve()
    versions: set[str] = set()
    for p in d.iterdir():
        if p.is_symlink() or not p.is_file():
            continue
        try:
            if p.resolve().parent != resolved_dir:
                continue
        except OSError:
            continue
        for pattern in _VERSION_FILE_PATTERNS:
            match = pattern.fullmatch(p.name)
            if not match:
                continue
            candidate = match.group("version")
            try:
                normalized = _normalize_version(candidate)
            except ValueError:
                continue
            if normalized is not None:
                versions.add(normalized)
            break
    return sorted(versions)


def _read_locale_entries(
    d: Path,
    locale: _Locale,
    version: Optional[str] = None,
) -> tuple[bool, List[SubtitleEntry]]:
    """读取任务目录对应 locale（及可选 version）的 SRT，返回 (是否存在, 结构化条目)。"""
    path, _ = _resolve_target_path(d, locale, version)
    if path.is_symlink() or not path.is_file():
        return False, []
    try:
        if path.resolve().parent != d.resolve():
            return False, []
    except OSError:
        return False, []
    subs = parse_srt(path)
    return True, [_to_entry(s, i) for i, s in enumerate(subs)]


def _to_entry(s: Subtitle, fallback_index: int) -> SubtitleEntry:
    return SubtitleEntry(
        id="sub_" + uuid.uuid4().hex[:8],
        index=s.index if s.index > 0 else fallback_index + 1,
        start=round(float(s.start), 3),
        end=round(float(s.end), 3),
        text=s.text,
    )


def _resolve_target_path(d: Path, locale: _Locale, version: Optional[str]) -> tuple[Path, str]:
    """根据 locale + version 决定最终落盘路径。返回 (绝对路径, 相对文件名)。"""
    base = _LOCALE_TO_FILENAME[locale]
    if version is None:
        return d / base, base
    stem = Path(base).stem
    suffix = Path(base).suffix
    fname = f"{stem}.{version}{suffix}"
    return d / fname, fname


# ---------- 路由 ----------

@router.get("/{task_id}/subtitles", response_model=SubtitlesOut, dependencies=[Depends(require_api_token)])
def get_subtitles(
    task_id: str,
    version: Optional[str] = None,
    store: TaskStore = Depends(get_store),
) -> SubtitlesOut:
    """读取任务当前或指定版本的 ORIGINAL_SRT / TRANSLATED_SRT，解析为结构化 JSON 供前端编辑。

    没有生成的 locale 返回空数组 + hasX=False，前端据此隐藏对应面板。
    """
    rec = _require(store, task_id)
    try:
        normalized_version = _normalize_version(version)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    d = task_dir(task_id)
    has_o, originals = _read_locale_entries(d, "original", normalized_version)
    has_t, translateds = _read_locale_entries(d, "translated", normalized_version)

    if not has_o and not has_t:
        if normalized_version is not None:
            raise HTTPException(
                status_code=404,
                detail=f"字幕版本 {normalized_version} 不存在",
            )
        raise HTTPException(
            status_code=409,
            detail="该任务尚未生成字幕，请先运行一次完整流水线",
        )

    return SubtitlesOut(
        taskId=task_id,
        title=rec.title,
        burn=rec.burn,
        hasOriginal=has_o,
        hasTranslated=has_t,
        original=originals,
        translated=translateds,
        currentVersion=normalized_version,
        versions=_list_subtitle_versions(d),
    )


def _sort_subtitle_documents(
    documents: List[SubtitleBatchItem],
) -> List[tuple[_Locale, List[SubtitleEntry]]]:
    """排序待保存字幕。双轨等长时使用同一共享置换序，防止同 start 下错位。"""
    if len(documents) == 2:
        by_locale = {doc.locale: doc.entries for doc in documents}
        if "original" in by_locale and "translated" in by_locale:
            orig = by_locale["original"]
            trans = by_locale["translated"]
            if len(orig) == len(trans):
                order = sorted(range(len(orig)), key=lambda idx: (orig[idx].start, orig[idx].index, idx))
                return [(doc.locale, [doc.entries[idx] for idx in order]) for doc in documents]
    return [
        (doc.locale, sorted(doc.entries, key=lambda e: (e.start, e.index)))
        for doc in documents
    ]


def _save_subtitle_documents(
    store: TaskStore,
    task_id: str,
    documents: List[SubtitleBatchItem],
    *,
    version: Optional[str],
) -> List[SubtitleUpdateOut]:
    """在单次锁与事务日志保护下原子保存一条或两条字幕轨道。"""
    sorted_docs = _sort_subtitle_documents(documents)
    try:
        require_terminal_task(store, task_id)
        with task_write_lock(task_id):
            require_terminal_task(store, task_id)
            d = task_dir(task_id).resolve()
            if not d.is_dir():
                raise HTTPException(status_code=409, detail="任务目录尚未生成")

            targets: List[tuple[_Locale, Path, str, List[Subtitle]]] = []
            for locale, sorted_entries in sorted_docs:
                target_path, rel_name = _resolve_target_path(d, locale, version)
                if version is not None and rel_name in {ORIGINAL_SRT, TRANSLATED_SRT, *OUTPUT_VIDEO_NAMES}:
                    raise HTTPException(status_code=400, detail="非法的版本文件名")
                subs = [
                    Subtitle(index=e.index, start=float(e.start), end=float(e.end), text=e.text)
                    for e in sorted_entries
                ]
                targets.append((locale, target_path, rel_name, subs))

            claimed = store.claim_operation(task_id, operation="subtitle_edit")
            if claimed is None:
                raise HTTPException(status_code=409, detail="任务正在处理，请稍后重试")
            previous, token = claimed
            publication = None
            temporaries: List[Path] = []
            try:
                discard_subtitle_publication(task_id, d)
                encodings: List[str] = []
                for _, target_path, _, _ in targets:
                    encoding = "utf-8-sig"
                    if target_path.exists():
                        try:
                            _, encoding = read_srt_content(target_path)
                        except Exception:
                            pass
                    encodings.append(encoding)
                    fd, name = tempfile.mkstemp(prefix=".subtitle-edit-", suffix=".srt", dir=d)
                    os.close(fd)
                    temporaries.append(Path(name))

                publication = SubtitlePublication(
                    d,
                    tuple(target_path for _, target_path, _, _ in targets),
                    record=previous,
                    token=token,
                    temporary_names=tuple(temp.name for temp in temporaries),
                )
                for (_, _, _, subs), temp, encoding in zip(targets, temporaries, encodings):
                    try:
                        write_srt(subs, temp, encoding=encoding)
                    except ValueError as exc:
                        raise HTTPException(status_code=422, detail=str(exc)) from exc
                for (_, target_path, _, _), temp in zip(targets, temporaries):
                    os.replace(temp, target_path)
                _sync_directory(d)
                if restore_operation(store, previous, token) is None:
                    raise HTTPException(status_code=409, detail="字幕保存时任务状态已改变")
                publication.discard_backups()
                if version is None and any(locale == "translated" for locale, _, _, _ in targets):
                    if remove_ass_artifact(d):
                        _sync_directory(d)
            except BaseException:
                if publication is not None:
                    publication.restore()
                restore_operation(store, previous, token)
                raise
            finally:
                for temp in temporaries:
                    temp.unlink(missing_ok=True)
    except SubtitleOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    results: List[SubtitleUpdateOut] = []
    for locale, _, rel_name, subs in targets:
        logger.info(
            "字幕已保存: task=%s locale=%s version=%s count=%d -> %s",
            task_id, locale, version or "-", len(subs), rel_name,
        )
        results.append(
            SubtitleUpdateOut(
                ok=True,
                taskId=task_id,
                locale=locale,
                path=rel_name,
                count=len(subs),
            )
        )
    return results


@router.put("/{task_id}/subtitles", response_model=SubtitleUpdateOut, dependencies=[Depends(require_api_token)])
def save_subtitles(
    task_id: str,
    body: SubtitleDocument,
    store: TaskStore = Depends(get_store),
) -> SubtitleUpdateOut:
    """把编辑后的字幕写回 SRT。

    默认覆盖 `original.srt` / `translated.srt`；
    当 `version` 给出时（如 "v2"）写入 `original.v2.srt`，原文件保留。
    """
    items = _save_subtitle_documents(
        store,
        task_id,
        [SubtitleBatchItem(locale=body.locale, entries=body.entries)],
        version=body.version,
    )
    return items[0]


@router.put("/{task_id}/subtitles/batch", response_model=SubtitleBatchUpdateOut, dependencies=[Depends(require_api_token)])
def save_subtitles_batch(
    task_id: str,
    body: SubtitleBatchRequest,
    store: TaskStore = Depends(get_store),
) -> SubtitleBatchUpdateOut:
    """原子保存单轨或双轨编辑后的字幕。"""
    items = _save_subtitle_documents(
        store,
        task_id,
        body.documents,
        version=body.version,
    )
    return SubtitleBatchUpdateOut(
        ok=True,
        taskId=task_id,
        items=items,
        count=sum(item.count for item in items),
    )


@router.get("/{task_id}/subtitles/burn/status", dependencies=[Depends(require_api_token)])
def reburn_status(task_id: str, store: TaskStore = Depends(get_store)) -> dict:
    if store.get(task_id) is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    try:
        return read_reburn_status(task_id)
    except SubtitleOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{task_id}/subtitles/burn", response_model=ReburnOut, dependencies=[Depends(require_api_token)])
def reburn_subtitles(
    task_id: str,
    body: Optional[dict] = None,
    store: TaskStore = Depends(get_store),
) -> ReburnOut | JSONResponse:
    """只运行保存计划中的 render.subtitle，验证后原子发布新成品。

    background 为 true 时认领任务后返回 202，后台执行渲染。
    请求体可选 {"mode": "hard" | "soft", "subtitleStyle": "..."}，仅覆盖本次调用的插槽副本。
    """
    payload = body or {}
    background = payload.get("background", False)
    if not isinstance(background, bool):
        raise HTTPException(status_code=400, detail="非法的 background 参数")
    revision = payload.get("expectedStyleRevision")
    if revision is not None and (type(revision) is not int or revision < 0):
        raise HTTPException(422, "无效的样式版本")
    mode = payload.get("mode")
    if mode is None and "subtitleStyle" in payload:
        mode = getattr(store.get(task_id), "burn", None)
    raw_style = None if mode == "soft" else payload.get("subtitleStyle")
    if raw_style is not None and not isinstance(raw_style, str):
        raise HTTPException(status_code=400, detail="非法的 subtitleStyle 参数")
    from src.core.ass_utils import ASS_STYLES
    if raw_style and raw_style not in ASS_STYLES:
        raise HTTPException(422, "无效的字幕样式")
    try:
        output = reburn_task(
            store,
            task_id,
            mode=payload.get("mode"),
            subtitle_style=raw_style or None, background=background,
            expected_style_revision=revision,
        )
    except SubtitleOperationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except PluginError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except PluginCancelled as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(output, str):
        return JSONResponse(status_code=202, content={
            "ok": True, "taskId": task_id, "mode": output,
            "outputPath": None, "background": True,
        })
    return ReburnOut(
        ok=True, taskId=task_id,
        mode="soft" if output.name == "output_soft.mp4" else "hard",
        outputPath=output.name,
    )


class StyleUpdate(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    expectedRevision: int = Field(ge=0)
    selection: dict


def _style_response(record):
    from src.core.subtitle_fonts import available_fonts, font_status
    from src.core.subtitle_style import effective

    try:
        snapshot = effective(record)
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(409, "任务样式损坏") from exc
    chosen = snapshot["selection"]
    return {
        "selection": chosen, "revision": record.subtitle_style_revision,
        "renderedStyleRevision": record.rendered_style_revision,
        **font_status(chosen, available_fonts()),
    }


@router.get("/{task_id}/subtitle-style", dependencies=[Depends(require_api_token)])
def get_subtitle_style(task_id: str, store: TaskStore = Depends(get_store)):
    record = store.get(task_id)
    if not record:
        raise HTTPException(404, "任务不存在")
    return _style_response(record)


@router.put("/{task_id}/subtitle-style", dependencies=[Depends(require_api_token)])
def put_subtitle_style(task_id: str, body: StyleUpdate, store: TaskStore = Depends(get_store)):
    from src.core.subtitle_fonts import check_font
    from src.core.subtitle_style import freeze

    if not store.get(task_id):
        raise HTTPException(404, "任务不存在")
    try:
        snapshot = freeze(body.selection)
        check_font(snapshot["selection"])
    except ValueError as exc:
        raise HTTPException(422, "无效的字幕样式或字体不可用") from exc
    lock = get_task_operation_lock(task_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "任务忙或样式已更改，请重新加载")
    try:
        try:
            record = store.save_subtitle_style(task_id, body.expectedRevision, snapshot)
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(409, "任务样式损坏") from exc
        if not record:
            raise HTTPException(409, "任务忙或样式已更改，请重新加载")
        if record.subtitle_style_revision != body.expectedRevision:
            remove_ass_artifact(task_dir(task_id))
    finally:
        lock.release()
    return _style_response(record)
