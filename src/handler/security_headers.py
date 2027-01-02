"""HTTP response hardening for the workbench and FastAPI's bundled documentation."""

from __future__ import annotations

import base64
import hashlib
import os
import re
from ipaddress import IPv4Address

from fastapi import FastAPI
from fastapi.openapi.docs import get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from starlette._utils import get_route_path
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


_BASE = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; "
    "frame-ancestors 'none'; form-action 'self'; "
)
_DRIVE = "http://127.0.0.1:8787"
_WORKBENCH = "script-src 'self'; style-src 'self'; font-src 'self'"
_PHOSPHOR = "https://unpkg.com/@phosphor-icons/web@2.1.1"
_ICONS = (
    f"style-src 'self' {_PHOSPHOR}/src/; font-src 'self' {_PHOSPHOR}/src/; "
    f"script-src 'self' {_PHOSPHOR} {_PHOSPHOR}/src/index.js"
)
# The standalone visual test has one fixed script and one style block.
_PREVIEW = (
    _ICONS + " 'sha256-3Eh5rn1r36joS0Tk0EEQ7WHoajyKfHru3w2h0/FyxHA='; "
    f"style-src-elem 'self' {_PHOSPHOR}/src/ "
    "'sha256-e1U6mxa3G2Qhr3W/Rl6tFDb/O0hEY/iuWa3elb6IJq4='"
)

_DOCS_BASE = _BASE + "media-src 'self'; connect-src 'self'; "
_DOCS_IMAGES = "img-src 'self' data: https://fastapi.tiangolo.com/img/favicon.png"
_DOCS = _DOCS_BASE + _DOCS_IMAGES + "; "
_CDN = "https://cdn.jsdelivr.net/npm"
_REDOC = (
    _DOCS_BASE + _DOCS_IMAGES + " https://cdn.redoc.ly/redoc/logo-mini.svg; "
    f"script-src {_CDN}/redoc@2/bundles/redoc.standalone.js; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; worker-src blob:"
)


def _api_origin(value: str) -> str | None:
    # Match the entire entry before emitting any part of it into a CSP header.
    match = re.fullmatch(
        r"(https?)://([a-z0-9.-]{1,253})(?::([0-9]{1,5}))?/?",
        value.strip().lower(),
    )
    if not match:
        return None
    scheme, host, port_text = match.groups()
    labels = host.split(".")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
           for label in labels):
        return None
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1]):
        try:
            IPv4Address(host)
        except ValueError:
            return None
    port = int(port_text) if port_text else None
    if port is not None and not 1 <= port <= 65535:
        return None
    default = 443 if scheme == "https" else 80
    suffix = f":{port}" if port and port != default else ""
    return f"{scheme}://{host}{suffix}"


def _ui_policy() -> str:
    # Alternate SUBTRANS_API_BASE_URL backends serve both SSE and video downloads.
    entries = os.getenv("SUBTRANS_CSP_API_ORIGINS", "").split(",")
    origins = dict.fromkeys(origin for entry in entries if (origin := _api_origin(entry)))
    media = " ".join(["'self'", *origins])
    connect = " ".join(dict.fromkeys(["'self'", _DRIVE, *origins]))
    # Site logos and probe thumbnails come from user-selected sites.
    return (
        _BASE + "img-src 'self' data: http: https:; "
        f"media-src {media}; connect-src {connect}; style-src-attr 'unsafe-inline'; "
    )


def _script_hash(html: bytes) -> str:
    script, = re.findall(rb"<script>(.*?)</script>", html, re.DOTALL)
    digest = hashlib.sha256(script).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def _policy(path: str, root: str, ui: str) -> str:
    if path == "/developer.html":
        return ui + _ICONS
    if path == "/__preview_test.html":
        return ui + _PREVIEW
    if path == "/redoc":
        return _REDOC
    # Hash FastAPI's trusted templates, never arbitrary response content.
    # Both paths embedded in Swagger's initializer include the ASGI prefix.
    if path == "/docs":
        html = get_swagger_ui_html(
            title="TranslatedSubs API",
            openapi_url=root + "/openapi.json",
            oauth2_redirect_url=root + "/docs/oauth2-redirect",
        )
        return (
            _DOCS + f"script-src {_CDN}/swagger-ui-dist@5/swagger-ui-bundle.js "
            f"{_script_hash(html.body)}; style-src 'self' 'unsafe-inline' "
            f"{_CDN}/swagger-ui-dist@5/swagger-ui.css; font-src 'self'"
        )
    if path == "/docs/oauth2-redirect":
        script = _script_hash(get_swagger_ui_oauth2_redirect_html().body)
        return _DOCS + f"script-src {script}; style-src 'self'; font-src 'self'"
    return ui + _WORKBENCH


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.ui = _ui_policy()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = get_route_path(scope)
        root = scope.get("root_path", "").rstrip("/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                policy = self.ui + _WORKBENCH
                if headers.get("content-type", "").startswith("text/html"):
                    policy = _policy(path, root, self.ui)
                # A comma-separated CSP list enforces every policy independently.
                policies = headers.getlist("content-security-policy")
                headers["Content-Security-Policy"] = ", ".join(dict.fromkeys([policy, *policies]))
            await send(message)

        await self.app(scope, receive, send_with_headers)


class SecurityHeadersFastAPI(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # add_middleware runs inside ServerErrorMiddleware, missing unhandled 500s.
        return SecurityHeadersMiddleware(super().build_middleware_stack())
