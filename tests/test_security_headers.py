"""Regression tests for response headers and the actual served HTML templates."""

import asyncio
import base64
import hashlib
from importlib import import_module
import re

import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response

from src.handler.app import create_app
from src.handler.security_headers import SecurityHeadersMiddleware
from test_api import _payload, client, creation_plugins  # noqa: F401


def _check(response, status=200, media_type=None):
    assert response.status_code == status
    if media_type:
        assert response.headers["content-type"].split(";")[0] == media_type
    for name, value in {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "no-referrer",
    }.items():
        assert response.headers.get_list(name) == [value]
    policy, = response.headers.get_list("content-security-policy")
    assert "'unsafe-eval'" not in policy
    directives = {}
    for directive in policy.split(",")[0].split(";"):
        name, *sources = directive.split()
        assert name not in directives
        directives[name] = sources
    for name in ("default-src", "base-uri", "form-action"):
        assert directives[name] == ["'self'"]
    for name in ("object-src", "frame-ancestors"):
        assert directives[name] == ["'none'"]
    for name in ("script", "style", "img", "font", "media", "connect"):
        assert "*" not in directives[f"{name}-src"]
    assert "'unsafe-inline'" not in directives["script-src"]
    return directives


@pytest.mark.parametrize("path", ["/", "/index.html", "/editor", "/preview"])
def test_workbench(monkeypatch, path):
    monkeypatch.delenv("SUBTRANS_CSP_API_ORIGINS", raising=False)
    policy = _check(TestClient(create_app()).get(path), 200, "text/html")
    for name in ("script-src", "style-src", "font-src"):
        assert policy[name] == ["'self'"]
    assert policy["style-src-attr"] == ["'unsafe-inline'"]
    assert policy["connect-src"] == ["'self'", "http://127.0.0.1:8787"]
    assert policy["media-src"] == ["'self'"]
    assert policy["img-src"] == ["'self'", "data:", "http:", "https:"]


def test_api_origins(monkeypatch):
    monkeypatch.setenv(
        "SUBTRANS_CSP_API_ORIGINS",
        " HTTPS://API.Example:443/ ,http://localhost:08080,https://api.example,"
        "http://192.0.2.1:80, ,*,http:,https:,https://*.example,http://host:*,"
        "ftp://files.example,https://user:pass@private.example,https://@empty.example,"
        "https://path.example/api,https://query.example?q,https://fragment.example#,"
        "http://bad:65536,http://bad:0,http://bad:,http://bad..example,http://127.1,"
        "https://bad.example; script-src *,https://one.example https://two.example,"
        "https://bad.example\r\nX-Injected: yes",
    )
    app_client = TestClient(create_app())
    origins = ["https://api.example", "http://localhost:8080", "http://192.0.2.1"]
    for path in ("/", "/developer.html", "/__preview_test.html", "/api/health"):
        response = app_client.get(path, headers={
            "Host": "untrusted.example", "Origin": "https://other.example",
            "X-Forwarded-Host": "proxy.example",
        })
        policy = _check(response)
        assert "," not in response.headers["content-security-policy"]
        assert policy["connect-src"] == ["'self'", "http://127.0.0.1:8787", *origins]
        assert policy["media-src"] == ["'self'", *origins]
        assert policy["img-src"] == ["'self'", "data:", "http:", "https:"]
    for path in ("/docs", "/docs/oauth2-redirect", "/redoc"):
        policy = _check(app_client.get(path))
        assert policy["connect-src"] == policy["media-src"] == ["'self'"]


def _hash(body):
    digest = hashlib.sha256(body.replace(b"\r\n", b"\n")).digest()
    return "'sha256-" + base64.b64encode(digest).decode() + "'"


@pytest.mark.parametrize("path", ["/developer.html", "/__preview_test.html"])
def test_phosphor_pages(client, path):
    page = client.get(path)
    policy = _check(page, 200, "text/html")
    package = "https://unpkg.com/@phosphor-icons/web@2.1.1"
    assert package in policy["script-src"]
    for name in ("style-src", "font-src"):
        assert policy[name] == ["'self'", package + "/src/"]
    for tag, name in [(b"script", "script-src"), (b"style", "style-src-elem")]:
        for content in re.findall(b"<" + tag + b">(.*?)</" + tag + b">", page.content, re.S):
            assert _hash(content) in policy[name]


@pytest.mark.parametrize("prefix", ["", "/proxy"])
def test_generated_docs(prefix):
    with_client = TestClient(create_app(), root_path=prefix)
    for path in ("/docs", "/docs/oauth2-redirect", "/redoc"):
        page = with_client.get(prefix + path)
        policy = _check(page, 200, "text/html")
        assert policy["connect-src"] == ["'self'"]
        assert "unpkg.com" not in page.headers["content-security-policy"]
        for url in re.findall(r'<script src="([^"]+)"', page.text):
            assert url in policy["script-src"]
        if path == "/redoc":
            assert "https://fonts.googleapis.com" in policy["style-src"]
            assert "https://fonts.gstatic.com" in policy["font-src"]
            assert "https://cdn.redoc.ly/redoc/logo-mini.svg" in policy["img-src"]
            assert policy["worker-src"] == ["blob:"]
        else:
            script, = re.findall(rb"<script>(.*?)</script>", page.content, re.S)
            assert _hash(script) in policy["script-src"]
            if path == "/docs":
                assert f"'{prefix}/openapi.json'" in page.text
                assert re.search(r'href="([^"]+\.css)"', page.text)[1] in policy["style-src"]
    _check(with_client.get(prefix + "/openapi.json"), 200, "application/json")


def test_static_api_errors_and_redirect(client, memory_config_provider, monkeypatch, tmp_path):
    health = client.get("/api/health")
    assert health.json() == {"ok": True}
    _check(health, 200, "application/json")
    css = client.get("/styles/base.css")
    _check(css, 200, "text/css")
    _check(client.get("/styles/base.css", headers={"If-None-Match": css.headers["etag"]}), 304)
    _check(client.get("/missing.html"), 404)
    _check(client.post("/api/tasks", json={}), 422)
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    memory_config_provider.mutate(lambda doc: doc["business"].update(api_token="secret"))
    _check(client.get("/api/tasks"), 401, "application/json")

    # StaticFiles redirects directory requests only when an index exists.
    folder = tmp_path / "example"
    folder.mkdir()
    (folder / "index.html").write_text("example", encoding="utf-8")
    monkeypatch.setattr(import_module("src.handler.app"), "_WEB_DIR", tmp_path)
    redirect = TestClient(create_app()).get("/example", follow_redirects=False)
    _check(redirect, 307)
    assert redirect.headers["location"].endswith("/example/")


@pytest.mark.parametrize("origin,status", [("http://localhost:5273", 200), ("https://other.test", 400)])
def test_preflight(client, origin, status):
    response = client.options("/api/tasks", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
    })
    _check(response, status, "text/plain")
    if status == 200:
        assert response.headers["access-control-allow-origin"] == origin


def test_server_error_and_existing_policy():
    app = create_app()

    @app.middleware("http")
    async def respond(request, call_next):
        if request.url.path == "/fail":
            raise RuntimeError("unexpected error")
        return Response(headers={
            "Content-Security-Policy": "default-src 'none'",
            "X-Frame-Options": "SAMEORIGIN",
        })

    test_client = TestClient(app, raise_server_exceptions=False)
    _check(test_client.get("/fail"), 500, "text/plain")
    response = test_client.get("/restricted")
    _check(response)
    assert response.headers["content-security-policy"].endswith(", default-src 'none'")


def test_stream_and_download(client):
    created = client.post("/api/tasks", json=_payload())
    _check(created, 201, "application/json")
    task_id = created.json()["id"]
    client._store.update(task_id, status="SUCCESS", progress=100)
    directory = client._tmp / task_id
    directory.mkdir(exist_ok=True)
    (directory / "output.mp4").write_bytes(b"VIDEO")
    base = f"/api/tasks/{task_id}"
    stream = client.get(base + "/stream")
    _check(stream, 200, "text/event-stream")
    assert "event: end" in stream.text
    download = client.get(base + "/download")
    _check(download, 200, "video/mp4")
    assert download.content == b"VIDEO"
    _check(client.head(base + "/download"), 204)
    part = client.get(base + "/download", headers={"Range": "bytes=1-2"})
    _check(part, 206, "video/mp4")
    assert part.content == b"ID"


@pytest.mark.parametrize("kind", ["http", "websocket", "lifespan"])
def test_asgi_forwards_immediately(kind):
    sent = []

    async def send(message):
        sent.append(message)

    async def downstream(scope, receive, forward):
        if kind != "http":
            assert forward is send
            return
        await forward({"type": "http.response.start", "status": 200, "headers": []})
        assert len(sent) == 1
        for more in (True, False):
            chunk = {"type": "http.response.body", "body": b"data", "more_body": more}
            await forward(chunk)
            assert sent[-1] is chunk

    asyncio.run(SecurityHeadersMiddleware(downstream)({"type": kind, "path": "/"}, None, send))
