"""Offline tests for the credential boundary and the download-only proxy."""
import dataclasses
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.config import settings, update_runtime_settings
from src.handler import download_settings as routes

BASE = "/api/settings/download"
SECRET = "TS_COOKIE_SENTINEL_IMPORT"
DATA = ("# Netscape HTTP Cookie File\n"
        f"#HttpOnly_.example.test\tTRUE\t/\tTRUE\t0\tsid\t{SECRET}\n"
        f"example.test\tFALSE\t/\tFALSE\t9876543210\tid\t{SECRET}\n").encode()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "settings", dataclasses.replace(settings, data_dir=tmp_path / "data"))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        yield client


def upload(client, data=DATA):
    return client.put(BASE + "/cookies/file", files={"file": ("cookies.txt", data)})


def test_preview_import_replace_delete(client, tmp_path, caplog):
    preview = client.post(BASE + "/cookies/preview", files={"file": ("cookies.txt", DATA)})
    assert preview.json() == {"domains": [{"domain": "example.test", "count": 2}], "totalCount": 2}
    assert not settings.cookies_file
    response = upload(client)
    assert response.status_code == 200
    cookies = response.json()["cookies"]
    assert cookies["mode"] == "when_needed" and cookies["readable"] and cookies["updatedAt"]
    assert cookies["source"] == "file" and cookies["domains"] == preview.json()["domains"]
    path = Path(settings.cookies_file)
    assert not path.is_relative_to(tmp_path / "data")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with path.open("rb") as old:
        assert upload(client, DATA.replace(b"IMPORT", b"REPLACE")).status_code == 200
        assert old.read() == DATA and b"REPLACE" in path.read_bytes()
    for text in (preview.text, response.text, client.get(BASE).text, caplog.text):
        assert "TS_COOKIE_SENTINEL" not in text and str(tmp_path) not in text
    for body, mode in [({"enabled": False}, "off"), ({"enabled": True}, "when_needed"),
                       ({"mode": "always"}, "always"), ({"mode": "off"}, "off")]:
        assert client.patch(BASE + "/cookies", json=body).status_code == 200
        state = client.get(BASE).json()["cookies"]
        assert state["mode"] == mode and state["enabled"] == settings.cookies_enabled == (mode != "off")
    assert path.exists()
    assert not client.delete(BASE + "/cookies").json()["cookies"]["configured"]
    assert not path.exists() and settings.cookies_file is None


@pytest.mark.parametrize("data,code", [
    (b"", "COOKIES_EMPTY"), (b"# HTTP Cookie File\n", "COOKIES_EMPTY"),
    (b"invalid", "COOKIES_FORMAT_INVALID"), (DATA + b"broken", "COOKIES_FORMAT_INVALID"),
    (DATA.replace(b"TRUE", b"yes"), "COOKIES_FORMAT_INVALID"),
    (DATA.replace(b"9876543210", b"1.2"), "COOKIES_FORMAT_INVALID"),
    (None, "COOKIES_TOO_LARGE"),
])
def test_invalid_preserves_state(client, data, code):
    original = upload(client).json()
    result = upload(client, data if data is not None else b"x" * (5 * 1024 * 1024 + 1))
    assert result.status_code == (413 if data is None else 422)
    assert result.json()["detail"]["code"] == code
    assert SECRET not in result.text
    assert client.get(BASE).json() == original
    assert Path(settings.cookies_file).read_bytes() == DATA


def test_external_is_read_only(client, tmp_path):
    external = tmp_path / "external.txt"
    external.write_bytes(DATA)
    update_runtime_settings({"cookies_file": str(external)})
    assert client.get(BASE).json()["cookies"]["source"] == "external"
    assert client.delete(BASE + "/cookies").status_code == 200
    update_runtime_settings({"cookies_file": str(external)})
    assert upload(client).json()["cookies"]["source"] == "file"
    assert settings.cookies_file != str(external)
    assert external.read_bytes() == DATA


def test_browser_requires_consent_and_local_host(client, monkeypatch):
    endpoint = BASE + "/cookies/browser"
    body = {"browser": "chrome", "confirm": True}
    calls = []

    def extract(browser):
        calls.append(browser)
        return SimpleNamespace(save=lambda stream: stream.write(DATA.decode()))

    monkeypatch.setattr(routes, "extract_cookies_from_browser", extract)
    for value in (False, "true", 1, None):
        assert client.post(endpoint, json=dict(body, confirm=value)).status_code == 422
    assert client.post(endpoint, json=dict(body, browser="invalid")).status_code == 422
    monkeypatch.setenv("container", "docker")
    assert client.post(endpoint, json=body).status_code == 409
    monkeypatch.delenv("container")
    exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p: False if str(p) in (
        "/.dockerenv", "/run/.containerenv") else exists(p))
    monkeypatch.setenv("SUBTRANS_HTTP_HOST", "0.0.0.0")
    assert client.post(endpoint, json=body).status_code == 409
    monkeypatch.setenv("SUBTRANS_HTTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SUBTRANS_TRIAL_ID", "test")
    assert client.post(endpoint, json=body).status_code == 409
    monkeypatch.delenv("SUBTRANS_TRIAL_ID")
    assert not calls and not settings.allow_cookies_from_browser
    result = client.post(endpoint, json=body)
    assert result.json()["cookies"]["source"] == "browser"
    assert calls == ["chrome"] and Path(settings.cookies_file).read_bytes() == DATA
    assert SECRET not in result.text

    def denied(browser):
        raise PermissionError(SECRET)

    monkeypatch.setattr(routes, "extract_cookies_from_browser", denied)
    result = client.post(endpoint, json=body)
    assert result.status_code == 422 and SECRET not in result.text and "cookies.txt" in result.text


@pytest.mark.parametrize("scheme", ["http", "https", "socks4", "socks4a", "socks5"])
def test_proxy_validation(client, scheme):
    url = f"{scheme}://localhost:1080"
    assert client.put(BASE + "/proxy", json={"proxy": url}).json()["proxy"]["value"] == url
    for endpoint in ("/proxy", "/proxy/test"):
        method = client.put if endpoint == "/proxy" else client.post
        response = method(BASE + endpoint, json={"proxy": f"http://user:{SECRET}@localhost:80"})
        assert response.status_code == 422 and SECRET not in response.text
        assert response.json()["detail"]["code"] == "PROXY_CREDENTIALS_UNSUPPORTED"
        assert method(BASE + endpoint, json={"proxy": "ftp://bad"}).status_code == 422
    assert settings.download_proxy == url
    assert client.put(BASE + "/proxy", json={"proxy": None}).json()["proxy"]["value"] is None


@pytest.mark.parametrize("outcome,error", [
    (204, None), (302, "connect_failed"), (407, "proxy_auth_required"),
    (httpx.ConnectTimeout(SECRET), "timeout"), (httpx.ConnectError(SECRET), "connect_failed"),
])
def test_proxy_has_no_direct_fallback(client, monkeypatch, outcome, error):
    calls = []
    update_runtime_settings({"download_proxy": "http://saved:4444"})

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def get(self, target):
            calls.append(target)
            if isinstance(outcome, Exception):
                raise outcome
            return httpx.Response(outcome)

    monkeypatch.setattr(routes.httpx, "Client", Client)
    response = client.post(BASE + "/proxy/test", json={"proxy": "http://draft:3333"})
    assert calls == [dict(proxy="http://draft:3333", timeout=10, trust_env=False, follow_redirects=False),
                     "https://www.youtube.com/generate_204"]
    result = response.json()
    assert result["ok"] == (error is None) and result.get("error") == error
    assert result["elapsedMs"] >= 0 and SECRET not in response.text
    assert settings.download_proxy == "http://saved:4444"


def test_rejected_inputs_and_legacy_metadata_do_not_echo_credentials(client):
    from src.service.task.task_runtime import ytdlp_info
    from src.config.config_repository import get_config_provider

    bad_proxy = f"http://user:{SECRET}@example.test:8080"
    response = client.put(BASE + "/proxy", json=bad_proxy)
    assert response.status_code == 422 and SECRET not in response.text
    response = client.put(BASE + "/cookies/file", data={"file": SECRET})
    assert response.status_code == 422 and SECRET not in response.text
    get_config_provider().mutate(lambda doc: doc["business"].update(download_proxy=bad_proxy))
    assert SECRET not in client.get(BASE).text
    assert SECRET not in json.dumps(ytdlp_info(routes.settings))


def test_trial_requires_token(client, monkeypatch):
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    assert client.get(BASE).status_code == 401
    assert upload(client).status_code == 401
    assert not settings.cookies_file


def test_real_cookiejar_domain_scope_and_writeback(client):
    from yt_dlp.cookies import YoutubeDLCookieJar
    from src.core.download_policy import extract, pin_cookie

    assert upload(client).status_code == 200
    path = Path(settings.cookies_file)
    copies = []

    class OfflineJar:
        def __init__(self, options):
            copies.append(Path(options["cookiefile"]))
            self.jar = YoutubeDLCookieJar(options["cookiefile"])

        def __enter__(self):
            self.jar.load()
            return self

        def extract_info(self, url, download):
            assert SECRET in self.jar.get_cookie_header(url)
            assert not self.jar.get_cookie_header("https://other.test/")
            self.jar.clear()

        def __exit__(self, *_):
            self.jar.save()

    with pin_cookie(path, "always") as stream:
        extract(OfflineJar, {}, "https://example.test/", download=True, source=stream, mode="always")
    assert path.read_bytes() == DATA and not copies[0].exists()
