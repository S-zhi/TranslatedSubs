"""Offline audio URL policy tests for the standalone transcriber."""

import socket
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from src import transcriber_server
from src.core.transcriber import TranscribeResponse

ALLOW_PRIVATE = "SUBTRANS_ALLOW_PRIVATE_AUDIO_URLS"
URL = "https://audio.example/path/a.wav?token=signed-secret"
PUBLIC = "93.184.216.34"


def _answers(*addresses):
    return [
        (socket.AF_INET6 if ":" in ip else socket.AF_INET,
         socket.SOCK_STREAM, 6, "", (ip, 0))
        for ip in addresses
    ]


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    monkeypatch.delenv(ALLOW_PRIVATE, raising=False)
    resolver = Mock(return_value=_answers(PUBLIC))
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("real connection"))
    return resolver


@pytest.fixture
def api(monkeypatch):
    requests = []
    responses = []
    downloads = []

    class FakeService:
        def transcribe(self, request):
            downloads.append(request.audio_path.read_bytes())
            return TranscribeResponse(
                output={"segments": []}, language="en", language_probability=0.9, duration=1.0,
            )

    def handler(request):
        requests.append(str(request.url))
        assert request.method == "GET"
        assert responses, "unexpected audio request"
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    class OfflineClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False
            super().__init__(transport=httpx.MockTransport(handler), **kwargs)

        async def send(self, request, **kwargs):
            assert kwargs["follow_redirects"] is False
            return await super().send(request, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", OfflineClient)
    monkeypatch.setattr(transcriber_server, "settings", SimpleNamespace(
        transcriber_api_key="local-secret", transcriber_timeout=10,
    ))
    monkeypatch.setattr(transcriber_server, "_service", FakeService())

    with TestClient(transcriber_server.app) as client:
        def post(url=URL):
            return client.post(
                "/transcribe", headers={"Authorization": "Bearer local-secret"},
                json={"audio_url": url},
            )

        yield SimpleNamespace(post=post, requests=requests, responses=responses, downloads=downloads)


def _blocked(api, url=URL, expected=()):
    response = api.post(url)
    assert response.status_code == 400
    assert response.json()["detail"] in {
        "audio_url 指向不允许访问的地址", "audio_url 重定向不安全",
        "audio_url 重定向循环", "audio_url 重定向次数过多",
    }
    assert api.requests == list(expected)
    assert not api.downloads


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://audio.example/a", "https:///missing", "http://:80/",
    "http://[::1/", "http://bad..example/", "http://audio.example:bad/",
    "http://audio.example:65536/", "http://audio.example:0/", "http://audio.example:/",
    "http://aud\tio.example/", URL + " a", URL + "\x00", URL + "\r\n",
])
def test_invalid_even_with_opt_in(api, dns, monkeypatch, url):
    _blocked(api, url)
    monkeypatch.setenv(ALLOW_PRIVATE, "1")
    _blocked(api, url)
    dns.assert_not_called()


@pytest.mark.parametrize("host", [
    "127.0.0.1", "localhost", "[::1]", "[::ffff:127.0.0.1]", "[fe80::1%25eth0]",
    "169.254.169.254", "10.0.0.1", "192.168.1.1", "[fd00:ec2::254]",
    "[2002:7f00:1::]", "[64:ff9b::7f00:1]",
])
def test_local_target(api, dns, host):
    ip = "127.0.0.1" if host == "localhost" else host.strip("[]").split("%")[0]
    dns.return_value = _answers(ip)
    path = "latest/meta-data/" if host == "169.254.169.254" else "a.wav"
    _blocked(api, f"http://{host}/{path}")


@pytest.mark.parametrize("addresses", [
    [], ["127.0.0.1"], ["169.254.169.254"], ["10.0.0.1"], [PUBLIC, "::1"],
    ["224.0.0.1"], ["240.0.0.1"], ["0.0.0.0"], ["::"], ["bad-address"],
])
def test_unsafe_dns(api, dns, addresses):
    dns.return_value = _answers(*addresses)
    _blocked(api)
    dns.assert_called_once_with("audio.example", None, type=socket.SOCK_STREAM)


def test_dns_error(api, dns):
    dns.side_effect = socket.gaierror("internal details")
    _blocked(api)


def _redirect(location, status=302):
    return httpx.Response(status, headers={"Location": location})


@pytest.mark.parametrize("location", [
    "http://127.0.0.1/secret", "http://169.254.169.254/latest/meta-data/",
    "//internal.example/secret", "../secret",
])
def test_revalidate_redirect(api, dns, location):
    dns.side_effect = [_answers(PUBLIC), _answers("127.0.0.1")]
    api.responses.append(_redirect(location))
    _blocked(api, expected=[URL])
    assert dns.call_count == 2


@pytest.mark.parametrize("location", [
    "", "http://[::1/", "https://audio.example:bad/", "https:///missing", "/a b", "file:///secret",
])
def test_invalid_redirect(api, monkeypatch, location):
    monkeypatch.setenv(ALLOW_PRIVATE, "yes")
    api.responses.append(_redirect(location))
    _blocked(api, expected=[URL])


def test_missing_location(api):
    api.responses.append(httpx.Response(302))
    _blocked(api, expected=[URL])


def test_loop(api):
    api.responses.extend([_redirect("/b"), _redirect(URL + "#again")])
    _blocked(api, expected=[URL, "https://audio.example/b"])


@pytest.mark.parametrize("exceed", [False, True])
def test_five_redirects(api, exceed):
    locations = ["../b", "https://cdn.example/c", "/d", "e", "/f"]
    for status, location in zip([301, 302, 303, 307, 308], locations):
        api.responses.append(_redirect(location, status))
    expected = [URL, "https://audio.example/b"] + [f"https://cdn.example/{c}" for c in "cdef"]
    if exceed:
        api.responses.append(_redirect("/g"))
        _blocked(api, expected=expected)
    else:
        api.responses.append(httpx.Response(200, content=b"audio"))
        assert api.post().status_code == 200
        assert api.requests == expected
        assert api.downloads == [b"audio"]


def test_public_download(api):
    api.responses.append(httpx.Response(200, content=b"audio"))
    assert api.post().status_code == 200
    assert api.requests == [URL]
    assert api.downloads == [b"audio"]


@pytest.mark.parametrize("value", ["1", " True ", "YES"])
def test_private_opt_in(api, dns, monkeypatch, value):
    monkeypatch.setenv(ALLOW_PRIVATE, value)
    dns.return_value = _answers("127.0.0.1")
    start = "http://127.0.0.1/a.wav"
    end = "http://10.0.0.1/b.wav"
    api.responses.extend([_redirect(end), httpx.Response(200, content=b"private")])
    assert api.post(start).status_code == 200
    assert api.requests == [start, end]
    assert api.downloads == [b"private"]


@pytest.mark.parametrize("result", [
    httpx.Response(304), httpx.Response(404), httpx.ConnectError("offline"),
])
def test_upstream_error(api, result):
    api.responses.append(result)
    response = api.post()
    assert response.status_code == 502
    assert response.json()["detail"].startswith("下载 audio_url 失败")
    assert api.requests == [URL]
    assert not api.downloads
