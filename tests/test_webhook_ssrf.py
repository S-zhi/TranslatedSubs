"""Delivery-time SSRF policy, with no external DNS or HTTP traffic."""

import socket
from unittest.mock import Mock

import httpx
import pytest

from src.service.task_webhook import (
    deliver_webhook,
    is_valid_webhook_url,
    resolve_task_webhook_url,
)

URL = "https://hooks.example/callback"
PUBLIC = "93.184.216.34"
ALLOW_PRIVATE = "SUBTRANS_ALLOW_PRIVATE_WEBHOOKS"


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
    return resolver


def _assert_blocked(url):
    client = Mock()
    client.post.side_effect = AssertionError("unexpected HTTP request")
    sleep = Mock()
    assert deliver_webhook(url, {}, secret="signing-secret", client=client, sleeper=sleep) is False
    client.post.assert_not_called()
    sleep.assert_not_called()


@pytest.mark.parametrize("host, addresses", [
    ("127.0.0.1", ["127.0.0.1"]),
    ("localhost", ["127.0.0.1", "::1"]),
    ("[::1]", ["::1"]),
    ("[::ffff:127.0.0.1]", ["::ffff:127.0.0.1"]),
    ("[fe80::1%25eth0]", ["fe80::1"]),
    ("10.0.0.1", ["10.0.0.1"]),
    ("192.168.1.1", ["192.168.1.1"]),
    ("172.16.0.1", ["172.16.0.1"]),
])
def test_block_local_targets(host, addresses, dns):
    dns.return_value = _answers(*addresses)
    _assert_blocked(f"http://{host}/hook")
    dns.assert_called_once()
    if "%" in host:
        assert dns.call_args.args[0] == "fe80::1"


def test_block_metadata(dns):
    dns.return_value = _answers("169.254.169.254")
    _assert_blocked("http://169.254.169.254/latest/meta-data/")


@pytest.mark.parametrize("addresses", [
    [], ["127.0.0.1"], ["10.0.0.2"], ["169.254.169.254"], ["fd00:ec2::254"],
    ["224.0.0.1"], ["198.18.128.177"], ["0.0.0.0"], ["::"], ["::ffff:10.0.0.1"],
    ["2002:7f00:1::"], ["64:ff9b::7f00:1"], [PUBLIC, "::1"], [PUBLIC, "192.168.0.1"],
])
def test_block_empty_or_unsafe_dns_answers(addresses, dns):
    dns.return_value = _answers(*addresses)
    _assert_blocked(URL)
    dns.assert_called_once()


@pytest.mark.parametrize("error", [socket.gaierror, OSError, UnicodeError])
def test_resolution_failure_is_final_and_redacted(error, dns, caplog):
    dns.side_effect = error("sensitive-detail")
    _assert_blocked(URL + "?token=url-secret")
    dns.assert_called_once()
    assert any(record.levelname == "WARNING" for record in caplog.records)
    for value in ("signing-secret", "url-secret", "sensitive-detail"):
        assert value not in caplog.text


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://hooks.example/", "http:///hook", "https://:80/",
    "http://[::1/hook", "http://example.org:bad/", "http://example.org:65536/",
    "http://bad..example/", "https://hooks.example/a b", "http://ho\tst/",
    "https://hooks.example/\r\n", "http://example.org/\x00", "http://example.org/\x7f",
])
def test_invalid_syntax_even_with_opt_in(url, dns, monkeypatch):
    assert not is_valid_webhook_url(url)
    _assert_blocked(url)
    monkeypatch.setenv(ALLOW_PRIVATE, "1")
    _assert_blocked(url)
    dns.assert_not_called()


def test_config_validation_does_not_resolve(dns):
    assert is_valid_webhook_url(URL)
    assert resolve_task_webhook_url(URL, None) == URL
    assert resolve_task_webhook_url(None, URL) == URL
    dns.assert_not_called()


def test_public_delivery_disables_redirects(monkeypatch, dns):
    factory = Mock()
    monkeypatch.setattr(httpx, "Client", factory)
    client = factory.return_value
    client.post.return_value = httpx.Response(204)
    assert deliver_webhook(URL, {})
    dns.assert_called_once()
    assert dns.call_args.args[0] == "hooks.example"
    assert factory.call_args.kwargs["follow_redirects"] is False
    client.post.assert_called_once()
    assert client.post.call_args.args == (URL,)
    assert client.post.call_args.kwargs["follow_redirects"] is False
    client.close.assert_called_once()


def test_injected_client_cannot_follow_redirects():
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/"})

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        assert deliver_webhook(URL, {}, client=client, sleeper=pytest.fail) is False
    assert requests == [URL]


@pytest.mark.parametrize("value", ["1", "TrUe", "YES"])
def test_private_opt_in(value, monkeypatch, dns):
    monkeypatch.setenv(ALLOW_PRIVATE, value)
    dns.return_value = _answers("127.0.0.1")
    client = Mock()
    client.post.return_value = httpx.Response(200)
    assert deliver_webhook("http://127.0.0.1/hook", {}, client=client)
    client.post.assert_called_once()
