"""Download-only settings. Never return parser errors or underlying credentials."""
from __future__ import annotations

import io
import ipaddress
import os
import re
import tempfile
import time
from collections import Counter
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from httpx_socks import ProxyTimeoutError, ProxyType, SyncProxyTransport
from yt_dlp.cookies import extract_cookies_from_browser

from src.config import settings
from src.config.bootstrap import load_bootstrap
from src.config.config import update_runtime_settings
from src.config.endpoint import url_contains_credentials, valid_download_proxy
from src.core.downloader import BROWSER_COOKIE_SOURCES, clear_probe_cache
from src.handler.deps import require_api_token


class _PrivateRoute(APIRoute):
    """FastAPI normally echoes invalid request inputs in validation errors."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError:
                _fail("INVALID_DOWNLOAD_SETTINGS", "请检查请求字段和文件格式")

        return handle


router = APIRouter(prefix="/api/settings/download", dependencies=[Depends(require_api_token)],
                   route_class=_PrivateRoute)
_LIMIT = 5 * 1024 * 1024
_lock = RLock()


def _fail(code, message, status=422):
    raise HTTPException(status, detail={"code": code, "message": message})


def _managed():
    return settings.data_dir.parent / "config" / "cookies" / "download-cookies.txt"


def _summary(data: bytes):
    if len(data) > _LIMIT:
        _fail("COOKIES_TOO_LARGE", "文件超过 5 MB", 413)
    if not data.strip():
        _fail("COOKIES_EMPTY", "Cookie 文件为空")
    try:
        lines = iter(line for line in data.decode("utf-8-sig").splitlines() if line.strip())
        if next(lines, "") not in ("# Netscape HTTP Cookie File", "# HTTP Cookie File"):
            raise ValueError
        counts = Counter()
        for line in lines:
            if line.startswith("#") and not line.startswith("#HttpOnly_"):
                continue
            domain, include, _, secure, expiry, _, _ = line.removeprefix("#HttpOnly_").split("\t")
            if (include not in ("TRUE", "FALSE") or secure not in ("TRUE", "FALSE")
                    or not re.fullmatch(r"-?[0-9]+", expiry) or "\0" in line
                    or not re.fullmatch(r"\.?[a-zA-Z0-9_-][a-zA-Z0-9._:-]*", domain)):
                raise ValueError
            counts[domain.lstrip(".").lower()] += 1
    except ValueError:
        _fail("COOKIES_FORMAT_INVALID", "请导入 Netscape 格式的 cookies.txt")
    if not counts:
        _fail("COOKIES_EMPTY", "未找到 Cookie 条目")
    return {"domains": [{"domain": k, "count": n} for k, n in sorted(counts.items())],
            "totalCount": sum(counts.values())}


def _browser_available(request=None):
    if (os.getenv("SUBTRANS_TRIAL_AUTH") == "1" or os.getenv("SUBTRANS_TRIAL_ID")
            or os.getenv("container") or Path("/.dockerenv").exists()
            or Path("/run/.containerenv").exists() or os.getenv("KUBERNETES_SERVICE_HOST")):
        return False
    host = os.getenv("SUBTRANS_HTTP_HOST") or load_bootstrap()["http"]["host"]
    if os.getenv("SUBTRANS_DESKTOP") == "1":
        return True
    try:
        if request:
            for peer in (request.client, request.scope.get("server")):
                if not peer:
                    continue
                try:
                    address = ipaddress.ip_address(peer[0])
                except ValueError:
                    # In-process ASGI transports need not supply a socket address.
                    continue
                if not address.is_loopback:
                    return False
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _proxy(value):
    if not isinstance(value, str) or not value:
        _fail("INVALID_PROXY", "请填写 HTTP 或 SOCKS 代理地址")
    if url_contains_credentials(value):
        _fail("PROXY_CREDENTIALS_UNSUPPORTED", "暂不支持包含用户名或密码的代理")
    if not valid_download_proxy(value):
        _fail("INVALID_PROXY", "代理地址无效")
    return value


@router.get("")
def get_download_settings(request: Request):
    return status(request)


def status(request=None):
    with _lock:
        raw = settings.cookies_file
        mode = settings.cookies_mode
        managed = bool(raw and Path(raw) == _managed())
        source = (settings.cookies_source or "file") if managed else "external" if raw else None
        cookies = dict(configured=bool(raw), mode=mode, enabled=mode != "off", source=source,
                       browser=settings.cookies_browser if source == "browser" else None,
                       updatedAt=settings.cookies_updated_at if managed else None,
                       domains=[], totalCount=0, readable=False)
        if raw:
            try:
                if not Path(raw).is_file():
                    raise OSError
                with Path(raw).open("rb") as stream:
                    cookies.update(_summary(stream.read(_LIMIT + 1)), readable=True)
            except (HTTPException, OSError, ValueError):
                pass
        proxy = settings.download_proxy
        try:
            value = _proxy(proxy) if proxy else None
        except HTTPException:
            value = None
        available = _browser_available(request)
        return dict(cookies=cookies, proxy=dict(configured=bool(proxy), value=value),
                    browserCookies=dict(supported=sorted(BROWSER_COOKIE_SOURCES), available=available,
                                        unavailableReason=None if available else
                                        "容器、远程或共享环境不可读取浏览器，请导入 cookies.txt"))


def _replace(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.parent.parent.is_symlink():
        raise OSError
    path.parent.chmod(0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _save(data, browser=None):
    _summary(data)
    with _lock:
        path = _managed()
        try:
            previous = path.read_bytes() if path.is_file() and not path.is_symlink() else None
            _replace(path, data)
            try:
                update_runtime_settings(dict(cookies_file=str(path), cookies_browser=browser,
                                             cookies_source="browser" if browser else "file",
                                             cookies_updated_at=int(time.time() * 1000)))
            except Exception:
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    _replace(path, previous)
                raise
        except OSError:
            _fail("COOKIES_WRITE_FAILED", "无法保存 Cookie，请检查目录权限", 500)
        clear_probe_cache()
        return status()


@router.post("/cookies/preview")
def preview(file: UploadFile):
    return _summary(file.file.read(_LIMIT + 1))


@router.put("/cookies/file")
def import_file(file: UploadFile):
    return _save(file.file.read(_LIMIT + 1))


@router.post("/cookies/browser")
def read_browser(body: dict, request: Request):
    browser = body.get("browser")
    if (not isinstance(browser, str) or browser not in BROWSER_COOKIE_SOURCES
            or body.get("confirm") is not True):
        _fail("BROWSER_CONFIRM_REQUIRED", "请选择支持的浏览器并确认读取")
    if not _browser_available(request):
        _fail("BROWSER_COOKIES_UNAVAILABLE", "此环境不可读取浏览器，请导入 cookies.txt", 409)
    try:
        jar = extract_cookies_from_browser(browser)
        buffer = io.StringIO()
        jar.save(buffer)
        data = buffer.getvalue().encode("utf-8")
        _summary(data)
    except Exception:
        _fail("BROWSER_COOKIES_FAILED", "无法读取或解密浏览器数据，请检查权限或改用导入 cookies.txt")
    return _save(data, browser)


@router.patch("/cookies")
def mode(body: dict):
    value = body.get("mode")
    if "mode" not in body and type(body.get("enabled")) is bool:
        value = "when_needed" if body["enabled"] else "off"
    if value not in ("off", "when_needed", "always"):
        _fail("INVALID_COOKIE_MODE", "请选择 Cookie 使用方式")
    update_runtime_settings({"cookies_mode": value})
    clear_probe_cache()
    return status()


@router.delete("/cookies")
def delete():
    with _lock:
        path = _managed()
        update_runtime_settings(dict(cookies_file=None, cookies_browser=None,
                                     cookies_source=None, cookies_updated_at=None))
        clear_probe_cache()
        try:
            if not path.parent.is_symlink() and not path.parent.parent.is_symlink():
                path.unlink(missing_ok=True)
        except OSError:
            _fail("COOKIES_DELETE_FAILED", "已解除引用，文件删除失败，请检查权限", 500)
        return status()


@router.put("/proxy")
def save_proxy(body: dict):
    value = body.get("proxy", "")
    update_runtime_settings({"download_proxy": None if value is None else _proxy(value)})
    return status()


@router.post("/proxy/test")
def test_proxy(body: dict):
    proxy = _proxy(body.get("proxy"))
    url = urlsplit(proxy)
    start = time.monotonic()
    result = {"ok": False}
    try:
        options = {"proxy": proxy}
        if url.scheme.startswith("socks"):
            options = {"transport": SyncProxyTransport(
                proxy_type=ProxyType.SOCKS5 if url.scheme == "socks5" else ProxyType.SOCKS4,
                proxy_host=url.hostname, proxy_port=url.port or 1080,
                rdns=url.scheme != "socks4", trust_env=False,
            )}
        with httpx.Client(**options, timeout=10, trust_env=False, follow_redirects=False) as client:
            response = client.get("https://www.youtube.com/generate_204")
        result.update(statusCode=response.status_code, ok=response.status_code == 204)
        if not result["ok"]:
            result["error"] = "proxy_auth_required" if response.status_code == 407 else "connect_failed"
    except (httpx.TimeoutException, TimeoutError, ProxyTimeoutError):
        result["error"] = "timeout"
    except ValueError:
        result["error"] = "invalid_proxy"
    except Exception as exc:
        result["error"] = "proxy_auth_required" if "407" in str(exc) else "connect_failed"
    return dict(result, elapsedMs=round((time.monotonic() - start) * 1000))
