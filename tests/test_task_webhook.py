"""Terminal-state webhook payload, signing, retry, and delivery tests."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from src.service.task_webhook import (
    build_webhook_payload,
    deliver_webhook,
    notify_task_terminal,
    resolve_task_webhook_url,
    resolve_webhook_config,
    sign_webhook_payload,
)
from src.store.task_store import TaskStore


@pytest.fixture(autouse=True)
def _clear_webhook_env(monkeypatch):
    monkeypatch.setenv("SUBTRANS_ALLOW_PRIVATE_WEBHOOKS", "1")
    for name in (
        "TRANSLATEDSUBS_WEBHOOK_URL",
        "TRANSLATEDSUBS_WEBHOOK_SECRET",
        "TRANSLATEDSUBS_WEBHOOK_SIGNATURE_HEADER",
        "TRANSLATEDSUBS_WEBHOOK_TIMEOUT_SEC",
        "TRANSLATEDSUBS_WEBHOOK_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)


def _store(tmp_path) -> TaskStore:
    return TaskStore(tmp_path / "webhook.db")


def _create(store: TaskStore, **overrides):
    fields = dict(
        url="https://example.com/video",
        source_lang="en",
        target_lang="zh-CN",
        mode="bilingual",
        burn="hard",
        model="local:base",
        engine="local-opus-en-zh",
        title="Demo",
    )
    fields.update(overrides)
    return store.create(**fields)


class _CaptureHandler(BaseHTTPRequestHandler):
    received: list[dict] = []
    status_code = 200
    failures_before_success = 0
    seen = 0

    def log_message(self, format, *args):  # noqa: A003
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        type(self).seen += 1
        type(self).received.append({
            "path": self.path,
            "headers": {key: value for key, value in self.headers.items()},
            "body": body,
        })
        if type(self).seen <= type(self).failures_before_success:
            self.send_response(503)
        else:
            self.send_response(type(self).status_code)
        self.end_headers()
        self.wfile.write(b"ok")


@pytest.fixture
def webhook_server():
    _CaptureHandler.received = []
    _CaptureHandler.status_code = 200
    _CaptureHandler.failures_before_success = 0
    _CaptureHandler.seen = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _CaptureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=2)


def _wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_sign_webhook_payload_matches_stripe_style_hmac():
    secret = "whsec_test"
    timestamp = 1_700_000_000
    body = b'{"event":"task.completed"}'
    header = sign_webhook_payload(secret, timestamp, body)
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("utf-8") + body,
        hashlib.sha256,
    ).hexdigest()
    assert header == f"t={timestamp},v1={expected}"
    assert expected == expected.lower()


def test_build_webhook_payload_includes_artifacts_and_null_error_on_success(tmp_path, monkeypatch):
    store = _store(tmp_path)
    rec = _create(store)
    task_dir = tmp_path / rec.id
    task_dir.mkdir()
    (task_dir / "source.mp4").write_bytes(b"video-bytes")
    (task_dir / "original.srt").write_text("1\n", encoding="utf-8")
    (task_dir / "translated.srt").write_text("1\n", encoding="utf-8")
    (task_dir / "output_hard.mp4").write_bytes(b"hard")
    (task_dir / "subtitles.ass").write_text("[Script Info]\n", encoding="utf-8")
    finished = store.update(rec.id, status="SUCCESS", progress=100, title="Demo Title")
    monkeypatch.setattr("src.service.task_webhook._task_data_dir", lambda: tmp_path)
    monkeypatch.setattr(
        "src.service.task_webhook._probe_task_duration",
        lambda _task_id, _artifacts: 12.5,
    )

    payload = build_webhook_payload(finished, data_dir=tmp_path)
    assert payload["event"] == "task.completed"
    assert payload["task_id"] == rec.id
    assert payload["status"] == "SUCCESS"
    assert payload["url"] == "https://example.com/video"
    assert payload["title"] == "Demo Title"
    assert payload["duration"] == 12.5
    assert payload["error"] is None
    assert payload["created_at"].endswith("Z")
    assert payload["finished_at"].endswith("Z")
    assert payload["elapsed_seconds"] >= 0
    artifacts = payload["artifacts"]
    assert artifacts["task_dir"]["path"] == str(task_dir.resolve())
    assert artifacts["source"]["bytes"] == len(b"video-bytes")
    assert artifacts["output_hard"]["path"].endswith("output_hard.mp4")
    assert artifacts["original_srt"]["bytes"] > 0
    assert artifacts["translated_srt"]["bytes"] > 0
    assert artifacts["subtitles_ass"]["bytes"] > 0
    assert "output_soft" not in artifacts


def test_failed_payload_keeps_error_and_cancelled_event(tmp_path):
    store = _store(tmp_path)
    failed = store.update(_create(store).id, status="FAILED", error="boom")
    cancelled = store.update(_create(store, url="https://example.com/other").id, status="CANCELLED", error="用户取消")
    failed_payload = build_webhook_payload(failed, data_dir=tmp_path)
    cancelled_payload = build_webhook_payload(cancelled, data_dir=tmp_path)
    assert failed_payload["event"] == "task.failed"
    assert failed_payload["error"] == "boom"
    assert cancelled_payload["event"] == "task.cancelled"
    assert cancelled_payload["status"] == "CANCELLED"


def test_deliver_webhook_retries_transient_failures_then_succeeds():
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] < 3:
            return httpx.Response(503, request=request)
        return httpx.Response(200, request=request)

    sleeps: list[float] = []
    client = httpx.Client(transport=httpx.MockTransport(handler))
    ok = deliver_webhook(
        "https://hooks.example/callback",
        {"task_id": "task_1", "status": "SUCCESS"},
        secret="secret",
        max_retries=3,
        client=client,
        sleeper=sleeps.append,
        clock=lambda: 123,
    )
    assert ok is True
    assert attempts["count"] == 3
    assert sleeps == [0.5, 1.0]


def test_deliver_webhook_does_not_retry_client_errors():
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(400, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ok = deliver_webhook(
        "https://hooks.example/callback",
        {"task_id": "task_1"},
        max_retries=3,
        client=client,
        sleeper=lambda _delay: None,
    )
    assert ok is False
    assert attempts["count"] == 1


def test_deliver_webhook_signs_raw_body_and_omits_secret_from_logs(caplog):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        captured["body"] = request.content
        return httpx.Response(204, request=request)

    secret = "super-secret-value"
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with caplog.at_level("INFO"):
        ok = deliver_webhook(
            "https://hooks.example/callback",
            {"task_id": "task_signed", "status": "SUCCESS"},
            secret=secret,
            client=client,
            clock=lambda: 42,
        )
    assert ok is True
    expected = sign_webhook_payload(secret, 42, captured["body"])
    assert captured["headers"]["X-TranslatedSubs-Signature"] == expected
    assert secret not in caplog.text


def test_per_task_webhook_url_overrides_global_default():
    assert resolve_task_webhook_url(
        "https://task.example/hook",
        "https://global.example/hook",
    ) == "https://task.example/hook"
    assert resolve_task_webhook_url(None, "https://global.example/hook") == "https://global.example/hook"
    assert resolve_task_webhook_url("ftp://bad.example/hook", "https://global.example/hook") is None


def test_env_overrides_settings_for_webhook_config(monkeypatch):
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_URL", "https://env.example/hook")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_SECRET", "env-secret")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_SIGNATURE_HEADER", "X-Custom-Signature")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_TIMEOUT_SEC", "7")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_MAX_RETRIES", "2")
    config = resolve_webhook_config()
    assert config["url"] == "https://env.example/hook"
    assert config["secret"] == "env-secret"
    assert config["signature_header"] == "X-Custom-Signature"
    assert config["timeout_sec"] == 7
    assert config["max_retries"] == 2


def test_terminal_update_delivers_webhook_without_blocking_store(tmp_path, webhook_server, monkeypatch):
    store = _store(tmp_path)
    rec = _create(store, webhook_url=None)
    host, port = webhook_server.server_address
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_URL", f"http://{host}:{port}/hook")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_SECRET", "store-secret")
    monkeypatch.setattr("src.service.task_webhook._task_data_dir", lambda: tmp_path)
    started = time.perf_counter()
    updated = store.update(rec.id, status="SUCCESS", progress=100)
    elapsed = time.perf_counter() - started
    assert updated is not None and updated.status == "SUCCESS"
    assert elapsed < 0.5
    assert _wait_for(lambda: len(_CaptureHandler.received) == 1)
    payload = json.loads(_CaptureHandler.received[0]["body"])
    assert payload["task_id"] == rec.id
    assert payload["event"] == "task.completed"
    signature = _CaptureHandler.received[0]["headers"].get("X-TranslatedSubs-Signature")
    assert signature and signature.startswith("t=") and ",v1=" in signature


def test_per_task_url_is_used_instead_of_global(tmp_path, webhook_server, monkeypatch):
    store = _store(tmp_path)
    host, port = webhook_server.server_address
    rec = _create(store, webhook_url=f"http://{host}:{port}/task-hook")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_URL", "http://127.0.0.1:9/unused")
    monkeypatch.setattr("src.service.task_webhook._task_data_dir", lambda: tmp_path)
    store.update(rec.id, status="FAILED", error="nope")
    assert _wait_for(lambda: len(_CaptureHandler.received) == 1)
    assert _CaptureHandler.received[0]["path"] == "/task-hook"
    payload = json.loads(_CaptureHandler.received[0]["body"])
    assert payload["event"] == "task.failed"
    assert payload["error"] == "nope"


def test_webhook_delivery_failure_does_not_change_task_status(tmp_path, monkeypatch):
    store = _store(tmp_path)
    rec = _create(store)
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_URL", "http://127.0.0.1:9/missing")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_TIMEOUT_SEC", "1")
    monkeypatch.setenv("TRANSLATEDSUBS_WEBHOOK_MAX_RETRIES", "0")
    monkeypatch.setattr("src.service.task_webhook._task_data_dir", lambda: tmp_path)
    updated = store.update(rec.id, status="CANCELLED", error="用户取消")
    assert updated is not None
    time.sleep(0.3)
    current = store.get(rec.id)
    assert current is not None
    assert current.status == "CANCELLED"
    assert current.error == "用户取消"


def test_notify_skips_duplicate_terminal_updates(tmp_path, monkeypatch):
    store = _store(tmp_path)
    rec = _create(store)
    calls = []
    monkeypatch.setattr(
        "src.service.task_webhook._EXECUTOR.submit",
        lambda *args, **kwargs: calls.append(args),
    )
    first = store.update(rec.id, status="SUCCESS", progress=100)
    second = store.update(rec.id, status="SUCCESS", title="again")
    notify_task_terminal(first, second, store=store)
    assert len(calls) == 1
