"""可独立运行的本地 Whisper 转写服务。

启动：
    uv run uvicorn src.transcriber_server:app --host 0.0.0.0 --port 8010

在业务设置页/API 中将转写后端设为自定义 HTTP，并把服务地址设为
http://127.0.0.1:8010/transcribe。
"""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import shutil
import socket
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from src.config import settings
from src.core.transcriber import (
    LocalWhisperTranscriber,
    TranscribeError,
    TranscribeRequest,
)

app = FastAPI(title="Local Whisper Transcriber", version="1.0.0")
_service: Optional[LocalWhisperTranscriber] = None


_MAX_AUDIO_REDIRECTS = 5
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_UNSAFE_REDIRECT = "audio_url 重定向不安全"


def _audio_host(url: str | None) -> str | None:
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


def _audio_target_allowed(url: str) -> bool:
    host = _audio_host(url)
    if not host:
        return False
    if os.getenv("SUBTRANS_ALLOW_PRIVATE_AUDIO_URLS", "").strip().lower() in {"1", "true", "yes"}:
        return True
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(addresses) and all(_is_public_address(info[4][0]) for info in addresses)
    except (OSError, ValueError):
        # UnicodeError is a ValueError. Never log resolver details or the URL.
        return False


def _redirect_url(current: str, location: str | None) -> str:
    # urljoin can silently strip controls or repair an empty authority.
    if not location or not location.isprintable() or any(c.isspace() for c in location):
        raise HTTPException(status_code=400, detail=_UNSAFE_REDIRECT)
    try:
        parsed = urlsplit(location)
        if (parsed.scheme or location.startswith("//")) and not parsed.netloc:
            raise HTTPException(status_code=400, detail=_UNSAFE_REDIRECT)
        return urljoin(current, location)
    except ValueError:
        raise HTTPException(status_code=400, detail=_UNSAFE_REDIRECT) from None


async def _download_audio(url: str) -> bytes:
    visited: set[httpx.URL] = set()
    try:
        async with httpx.AsyncClient(
            timeout=settings.transcriber_timeout,
            follow_redirects=False,
        ) as client:
            while True:
                if not await run_in_threadpool(_audio_target_allowed, url):
                    detail = _UNSAFE_REDIRECT if visited else "audio_url 指向不允许访问的地址"
                    raise HTTPException(status_code=400, detail=detail)
                target = httpx.URL(url).copy_with(fragment=None)
                if target in visited:
                    raise HTTPException(status_code=400, detail="audio_url 重定向循环")
                visited.add(target)
                async with client.stream("GET", target, follow_redirects=False) as response:
                    if response.status_code not in _REDIRECT_CODES:
                        response.raise_for_status()
                        return await response.aread()
                    if len(visited) > _MAX_AUDIO_REDIRECTS:
                        raise HTTPException(status_code=400, detail="audio_url 重定向次数过多")
                    url = _redirect_url(url, response.headers.get("location"))
    except (ValueError, httpx.InvalidURL):
        raise HTTPException(status_code=400, detail=_UNSAFE_REDIRECT) from None
    except httpx.HTTPError as exc:
        # HTTPX parses Location for next_request even with automatic redirects off.
        if isinstance(exc, httpx.RemoteProtocolError) and str(exc).startswith("Invalid URL in location header"):
            raise HTTPException(status_code=400, detail=_UNSAFE_REDIRECT) from None
        raise HTTPException(status_code=502, detail=f"下载 audio_url 失败: {exc}") from exc


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "backend": "faster-whisper"}


@app.post("/transcribe")
async def transcribe_audio(request: Request, authorization: Optional[str] = Header(None)) -> dict:
    """接收音频文件并返回标准 segments 响应。"""
    expected_key = settings.transcriber_api_key
    if not expected_key:
        raise HTTPException(status_code=503, detail="请先在设置页/API 配置转写服务 API Key")
    provided_key = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else ""
    if not secrets.compare_digest(provided_key, expected_key):
        raise HTTPException(status_code=401, detail="无效的转写服务 API Key")

    audio: Optional[UploadFile] = None
    task_id = "external"
    language: Optional[str] = None
    model: Optional[str] = None
    audio_url: Optional[str] = None
    content_type = request.headers.get("content-type") or ""
    if "application/json" in content_type:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON 请求体必须是对象")
        audio_url = body.get("audio_url")
        task_id = body.get("task_id") or task_id
        language = body.get("language") or language
        model = body.get("model") or model
        if not isinstance(audio_url, str) or not audio_url:
            raise HTTPException(status_code=400, detail="audio_url 必须是 HTTP(S) URL")
    elif "multipart/form-data" in content_type:
        form = await request.form()
        candidate = form.get("audio")
        if not hasattr(candidate, "filename") or not hasattr(candidate, "file"):
            raise HTTPException(status_code=400, detail="请上传 audio 文件或提供 audio_url")
        audio = candidate  # type: ignore[assignment]
        task_id = str(form.get("task_id") or task_id)
        language = str(form.get("language")) if form.get("language") else None
        model = str(form.get("model")) if form.get("model") else None
    else:
        raise HTTPException(status_code=415, detail="仅支持 application/json 或 multipart/form-data")
    if not isinstance(task_id, str):
        raise HTTPException(status_code=400, detail="task_id 必须是字符串")
    if language is not None and not isinstance(language, str):
        raise HTTPException(status_code=400, detail="language 必须是字符串或 null")
    if model is not None and not isinstance(model, str):
        raise HTTPException(status_code=400, detail="model 必须是字符串或 null")
    suffix = Path((audio.filename if audio else "audio.wav") or "audio.wav").suffix or ".wav"
    temp_path: Optional[Path] = None
    try:
        if audio is not None:
            with tempfile.NamedTemporaryFile(prefix="subtrans-", suffix=suffix, delete=False) as handle:
                temp_path = Path(handle.name)
                await run_in_threadpool(shutil.copyfileobj, audio.file, handle)
        elif audio_url:
            content = await _download_audio(audio_url)
            with tempfile.NamedTemporaryFile(prefix="subtrans-", suffix=suffix, delete=False) as handle:
                temp_path = Path(handle.name)
                await run_in_threadpool(handle.write, content)
        global _service
        if _service is None:
            _service = LocalWhisperTranscriber(
                model_name=settings.local_whisper_model,
                device=settings.local_whisper_device,
                compute_type=settings.local_whisper_compute_type,
                download_root=settings.local_whisper_download_root,
                beam_size=settings.local_whisper_beam_size,
                require_model_ready=True,
            )
        service = _service
        response = await run_in_threadpool(
            service.transcribe,
            TranscribeRequest(
                audio_path=temp_path,
                task_id=task_id,
                language=None if language in (None, "", "auto") else language,
                model_name=model,
            ),
        )
        return {
            **response.output,
            "language": response.language,
            "language_probability": response.language_probability,
            "duration": response.duration,
        }
    except TranscribeError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": str(exc)}) from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
