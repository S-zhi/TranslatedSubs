"""Fire-and-forget signed webhooks when a task reaches a terminal state.

Delivery never raises into the worker or API path. Transient failures are
retried with a short bounded backoff. The webhook secret is never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = frozenset({"SUCCESS", "FAILED", "CANCELLED"})
EVENT_BY_STATUS = {
    "SUCCESS": "task.completed",
    "FAILED": "task.failed",
    "CANCELLED": "task.cancelled",
}

DEFAULT_SIGNATURE_HEADER = "X-TranslatedSubs-Signature"
DEFAULT_TIMEOUT_SEC = 10
DEFAULT_MAX_RETRIES = 3
_BACKOFF_SECONDS = (0.5, 1.0, 2.0)

_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="task-webhook")
_EXECUTOR_LOCK = threading.Lock()


def _webhook_host(url: str | None) -> str | None:
    """Validate syntax without DNS and use the same ASCII host as HTTPX."""
    if not url or not url.isprintable() or any(c.isspace() for c in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.port == 0 or parsed.netloc.endswith(":"):
            return None
        host = httpx.URL(url).raw_host.decode("ascii")
        if ":" in host:
            return str(ipaddress.IPv6Address(host.split("%", 1)[0]))
        name = host.removesuffix(".")
        if len(name) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in name.split(".")
        ):
            return None
        return host
    except (ValueError, httpx.InvalidURL):
        return None


def is_valid_webhook_url(url: str | None) -> bool:
    """Return True when *url* is an absolute HTTP(S) callback address."""
    return _webhook_host(url) is not None


def _is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.sixtofour and not _is_public_address(str(ip.sixtofour)):
            return False
        elif ip in ipaddress.IPv6Network("64:ff9b::/96"):
            if not _is_public_address(str(ipaddress.IPv4Address(ip.packed[-4:]))):
                return False
    return ip.is_global and not (
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def _webhook_target_allowed(url: str) -> bool:
    host = _webhook_host(url)
    if not host:
        return False
    if (_env_text("SUBTRANS_ALLOW_PRIVATE_WEBHOOKS") or "").lower() in {"1", "true", "yes"}:
        return True
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(addresses) and all(_is_public_address(info[4][0]) for info in addresses)
    except (OSError, ValueError):
        # UnicodeError is a ValueError. Never log resolver details or the URL.
        return False


def _env_text(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _env_int(name: str) -> int | None:
    raw = _env_text(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        logger.warning("忽略无效的 webhook 整数环境变量: %s", name)
        return None


def _business_value(name: str, default: Any) -> Any:
    try:
        from src.config import settings

        value = getattr(settings, name, default)
    except Exception:
        return default
    return default if value is None else value


def resolve_webhook_config() -> dict[str, Any]:
    """Resolve global webhook settings. Environment variables override Redis."""
    url = _env_text("TRANSLATEDSUBS_WEBHOOK_URL")
    if url is None:
        configured = str(_business_value("webhook_url", "") or "").strip()
        url = configured or None
    secret = _env_text("TRANSLATEDSUBS_WEBHOOK_SECRET")
    if secret is None:
        secret = str(_business_value("webhook_secret", "") or "")
    header = _env_text("TRANSLATEDSUBS_WEBHOOK_SIGNATURE_HEADER")
    if header is None:
        header = str(
            _business_value("webhook_signature_header", DEFAULT_SIGNATURE_HEADER)
            or DEFAULT_SIGNATURE_HEADER
        ).strip() or DEFAULT_SIGNATURE_HEADER
    timeout = _env_int("TRANSLATEDSUBS_WEBHOOK_TIMEOUT_SEC")
    if timeout is None:
        try:
            timeout = int(_business_value("webhook_timeout_sec", DEFAULT_TIMEOUT_SEC))
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT_SEC
    retries = _env_int("TRANSLATEDSUBS_WEBHOOK_MAX_RETRIES")
    if retries is None:
        try:
            retries = int(_business_value("webhook_max_retries", DEFAULT_MAX_RETRIES))
        except (TypeError, ValueError):
            retries = DEFAULT_MAX_RETRIES
    return {
        "url": url,
        "secret": secret,
        "signature_header": header,
        "timeout_sec": max(1, timeout),
        "max_retries": max(0, retries),
    }


def resolve_task_webhook_url(task_webhook_url: str | None, global_url: str | None) -> str | None:
    """Per-task URL overrides the global default when it is a valid HTTP(S) URL."""
    per_task = str(task_webhook_url or "").strip()
    if per_task:
        return per_task if is_valid_webhook_url(per_task) else None
    global_value = str(global_url or "").strip()
    return global_value if is_valid_webhook_url(global_value) else None


def sign_webhook_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Return a Stripe-style ``t=<unix>,v1=<hex>`` HMAC-SHA256 signature."""
    signed = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def _iso_from_ms(value: Any) -> str | None:
    try:
        millis = int(value)
    except (TypeError, ValueError):
        return None
    if millis <= 0:
        return None
    return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _file_artifact(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_file() and not path.is_symlink():
            resolved = path.resolve()
            return {"path": str(resolved), "bytes": resolved.stat().st_size}
    except OSError:
        return None
    return None


def _dir_artifact(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_dir():
            return None
        resolved = path.resolve()
        total = 0
        for child in resolved.rglob("*"):
            if child.is_file() and not child.is_symlink():
                total += child.stat().st_size
        return {"path": str(resolved), "bytes": total}
    except OSError:
        return None


def _task_data_dir() -> Path:
    from src.config import settings

    return Path(settings.data_dir)


def collect_task_artifacts(task_id: str, *, data_dir: Path | str | None = None) -> dict[str, Any]:
    """Return absolute paths and byte sizes for generated files that exist."""
    from src.config.storage import (
        ORIGINAL_SRT,
        OUTPUT_VIDEO_HARD,
        OUTPUT_VIDEO_SOFT,
        SOURCE_VIDEO_STEM,
        TRANSLATED_SRT,
        ArtifactStore,
    )
    from src.core.ass_utils import ASS_FILENAME

    root = Path(data_dir) if data_dir is not None else _task_data_dir()
    directory = ArtifactStore(root).task_dir(task_id)
    artifacts: dict[str, Any] = {}
    task_dir_info = _dir_artifact(directory)
    if task_dir_info is not None:
        artifacts["task_dir"] = task_dir_info
    mapping = {
        "output_hard": directory / OUTPUT_VIDEO_HARD,
        "output_soft": directory / OUTPUT_VIDEO_SOFT,
        "original_srt": directory / ORIGINAL_SRT,
        "translated_srt": directory / TRANSLATED_SRT,
        "subtitles_ass": directory / ASS_FILENAME,
    }
    for key, path in mapping.items():
        info = _file_artifact(path)
        if info is not None:
            artifacts[key] = info
    source_info = None
    try:
        if directory.is_dir():
            for candidate in sorted(directory.glob(f"{SOURCE_VIDEO_STEM}.*")):
                if candidate.suffix.lower() in {".part", ".ytdl", ".tmp"}:
                    continue
                source_info = _file_artifact(candidate)
                if source_info is not None:
                    break
    except OSError:
        source_info = None
    if source_info is not None:
        artifacts["source"] = source_info
    return artifacts


def _probe_task_duration(task_id: str, artifacts: Mapping[str, Any]) -> float | None:
    source = artifacts.get("source") if isinstance(artifacts, Mapping) else None
    path = source.get("path") if isinstance(source, Mapping) else None
    if not path:
        return None
    try:
        from src.config import settings
        from src.core.ffmpeg_utils import probe_duration

        return probe_duration(path, getattr(settings, "ffprobe_bin", "ffprobe"))
    except Exception:
        return None


def build_webhook_payload(record: Any, *, data_dir: Path | str | None = None) -> dict[str, Any]:
    """Build the JSON body posted to the terminal-state webhook."""
    status = str(getattr(record, "status", "") or "")
    created_at = getattr(record, "created_at", 0) or 0
    finished_at = getattr(record, "updated_at", 0) or 0
    elapsed = None
    try:
        if created_at and finished_at:
            elapsed = max(0.0, (int(finished_at) - int(created_at)) / 1000.0)
    except (TypeError, ValueError):
        elapsed = None
    artifacts = collect_task_artifacts(str(record.id), data_dir=data_dir)
    error = None if status == "SUCCESS" else (getattr(record, "error", None) or None)
    return {
        "event": EVENT_BY_STATUS.get(status, "task.failed"),
        "task_id": record.id,
        "status": status,
        "url": getattr(record, "url", None),
        "title": getattr(record, "title", None),
        "duration": _probe_task_duration(str(record.id), artifacts),
        "created_at": _iso_from_ms(created_at),
        "finished_at": _iso_from_ms(finished_at),
        "elapsed_seconds": elapsed,
        "error": error,
        "artifacts": artifacts,
    }


def _is_transient_status(status_code: int) -> bool:
    return status_code >= 500 or status_code in {408, 429}


def deliver_webhook(
    url: str,
    payload: Mapping[str, Any],
    *,
    secret: str = "",
    signature_header: str = DEFAULT_SIGNATURE_HEADER,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    max_retries: int = DEFAULT_MAX_RETRIES,
    client: httpx.Client | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
) -> bool:
    """POST *payload* to *url* with retries. Returns True on HTTP 2xx."""
    if not _webhook_target_allowed(url):
        logger.warning("拒绝任务 webhook 投递: URL 无效、解析失败或目标地址受限")
        return False
    raw_body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_sec, follow_redirects=False)
    attempts = max(0, int(max_retries)) + 1
    last_error = "unknown"
    try:
        for attempt in range(1, attempts + 1):
            timestamp = int(clock())
            request_headers = dict(headers)
            if secret:
                request_headers[signature_header] = sign_webhook_payload(secret, timestamp, raw_body)
            try:
                response = http.post(
                    url, content=raw_body, headers=request_headers, follow_redirects=False
                )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
                last_error = type(exc).__name__
                logger.warning(
                    "任务 webhook 投递失败: task=%s attempt=%s/%s error=%s",
                    payload.get("task_id"), attempt, attempts, last_error,
                )
            else:
                if 200 <= response.status_code < 300:
                    logger.info(
                        "任务 webhook 投递成功: task=%s status=%s attempt=%s",
                        payload.get("task_id"), payload.get("status"), attempt,
                    )
                    return True
                last_error = f"HTTP {response.status_code}"
                logger.warning(
                    "任务 webhook 投递失败: task=%s attempt=%s/%s error=%s",
                    payload.get("task_id"), attempt, attempts, last_error,
                )
                if not _is_transient_status(response.status_code):
                    return False
            if attempt < attempts:
                sleeper(_BACKOFF_SECONDS[min(attempt - 1, len(_BACKOFF_SECONDS) - 1)])
        logger.error(
            "任务 webhook 最终失败: task=%s attempts=%s error=%s",
            payload.get("task_id"), attempts, last_error,
        )
        return False
    finally:
        if owns_client:
            http.close()


def _deliver_for_task(task_id: str, db_path: str, task_webhook_url: str | None) -> None:
    try:
        config = resolve_webhook_config()
        url = resolve_task_webhook_url(task_webhook_url, config.get("url"))
        if not url:
            if task_webhook_url:
                logger.warning("忽略无效的任务 webhook URL: task=%s", task_id)
            return
        from src.store.task_store import TaskStore

        record = TaskStore(db_path).get(task_id)
        if record is None or record.status not in TERMINAL_STATUSES:
            return
        payload = build_webhook_payload(record)
        deliver_webhook(
            url,
            payload,
            secret=str(config.get("secret") or ""),
            signature_header=str(config.get("signature_header") or DEFAULT_SIGNATURE_HEADER),
            timeout_sec=float(config.get("timeout_sec") or DEFAULT_TIMEOUT_SEC),
            max_retries=int(config.get("max_retries") if config.get("max_retries") is not None else DEFAULT_MAX_RETRIES),
        )
    except Exception:
        logger.exception("任务 webhook 处理异常: task=%s", task_id)


def notify_task_terminal(previous: Any, current: Any, *, store: Any = None) -> None:
    """Schedule webhook delivery after a transition into a terminal status."""
    try:
        if current is None:
            return
        status = str(getattr(current, "status", "") or "")
        if status not in TERMINAL_STATUSES:
            return
        previous_status = str(getattr(previous, "status", "") or "") if previous is not None else ""
        if previous_status in TERMINAL_STATUSES:
            return
        db_path = getattr(store, "db_path", None)
        if db_path is None:
            from src.config import settings

            db_path = settings.db_path
        task_webhook_url = getattr(current, "webhook_url", None)
        with _EXECUTOR_LOCK:
            _EXECUTOR.submit(
                _deliver_for_task,
                str(current.id),
                str(db_path),
                task_webhook_url,
            )
    except Exception:
        logger.exception(
            "无法调度任务 webhook: task=%s",
            getattr(current, "id", None),
        )
