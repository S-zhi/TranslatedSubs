"""路由共享依赖。"""

from __future__ import annotations

import hmac
import os

from fastapi import HTTPException, Request

from src.config import settings
from src.config.redis_store import ConfigUnavailable
from src.store import ProbeStore, TaskStore, TranslationEngineStore

# 存储单例（懒加载，便于测试用依赖覆盖替换）
_store: TaskStore | None = None
_probe_store: ProbeStore | None = None
_translation_engine_store: TranslationEngineStore | None = None


def get_store() -> TaskStore:
    global _store
    if _store is None:
        _store = TaskStore(settings.db_path)
    return _store


def get_probe_store() -> ProbeStore:
    global _probe_store
    if _probe_store is None:
        _probe_store = ProbeStore(settings.db_path)
    return _probe_store


def get_translation_engine_store() -> TranslationEngineStore:
    global _translation_engine_store
    if _translation_engine_store is None:
        # This store is backed by the aggregate Redis provider; db_path is a
        # compatibility constructor argument and must not trigger bootstrap
        # file access on normal request paths.
        _translation_engine_store = TranslationEngineStore()
        _translation_engine_store.ensure_local_ct2()
    return _translation_engine_store


def reset_singletons() -> None:
    """供测试在替换 monkeypatch 后重置单例。"""
    global _store, _probe_store, _translation_engine_store
    _store = None
    _probe_store = None
    _translation_engine_store = None


# #309：EventSource 和浏览器直接加载的媒体、文件 URL 无法设置认证头，仅这些路由允许查询 Token。
_QUERY_TOKEN_METHODS = {
    "/api/tasks/{task_id}/stream": {"GET", "HEAD"},
    "/api/tasks/{task_id}/source": {"GET", "HEAD"},
    "/api/tasks/{task_id}/download": {"GET", "HEAD"},
    "/api/tasks/{task_id}/dubbed": {"GET", "HEAD"},
    "/api/tasks/{task_id}/subtitle": {"GET"},
    "/api/tasks/{task_id}/file": {"GET"},
}


def require_api_token(request: Request) -> None:
    """仅云端试用启用 Token 校验；桌面端可覆盖此依赖。"""
    if os.environ.get("SUBTRANS_TRIAL_AUTH") != "1":
        return
    try:
        expected = settings.api_token
    except ConfigUnavailable as exc:
        raise HTTPException(status_code=503, detail="Redis 配置存储不可用") from exc

    authorization = request.headers.get("authorization")
    provided = None
    if authorization:
        provided = authorization.removeprefix("Bearer ").strip()
    else:
        provided = request.headers.get("X-API-Token")
        if not provided:
            path = getattr(request.scope.get("route"), "path", None)
            if request.method in _QUERY_TOKEN_METHODS.get(path, ()):
                provided = request.query_params.get("token")
        if provided:
            provided = provided.strip()
    if (
        not expected
        or not provided
        or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
    ):
        raise HTTPException(
            status_code=401,
            detail="未提供有效的 API Token",
            headers={"WWW-Authenticate": "Bearer"},
        )
