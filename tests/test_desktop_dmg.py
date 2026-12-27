"""Offline tests for the DMG verifier. No macOS tools or real DMG required."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


SPEC = importlib.util.spec_from_file_location(
    "verify_dmg", Path(__file__).resolve().parents[1] / "scripts/desktop/verify_dmg.py",
)
verify_dmg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify_dmg)


def test_environment_is_allowlisted_and_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "https://proxy.example")
    monkeypatch.setenv("PYTHONPATH", "/source")
    monkeypatch.setenv("SECRET", "sensitive")
    resources = tmp_path / "app resources"
    env = verify_dmg.isolated_environment(
        tmp_path, resources, "https://127.0.0.1:1234", "test-token", "1.2.3",
    )
    assert env["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"
    assert env["HOME"] == str(tmp_path / "home")
    assert env["SUBTRANS_DESKTOP_HOME"] == str(tmp_path / "home/TranslateSub")
    assert env["SUBTRANS_DESKTOP_FFMPEG"] == str(resources / "bin/ffmpeg")
    assert env["HF_HUB_OFFLINE"] == env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["HF_ENDPOINT"] == env["SUBTRANS_DESKTOP_MODEL_ENDPOINT"]
    assert env["NO_PROXY"] == env["no_proxy"] == "*"
    assert not {"HTTPS_PROXY", "PYTHONPATH", "SECRET"} & env.keys()


def test_mount_detaches_when_copy_fails(tmp_path, monkeypatch):
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        if args[0].endswith("ditto"):
            raise OSError("copy failed")
        if args[1] == "attach":
            (tmp_path / "mount/TranslateSub.app").mkdir()
            (tmp_path / "mount/Applications").symlink_to("/Applications")

    monkeypatch.setattr(verify_dmg, "run", run)
    with pytest.raises(OSError, match="copy failed"):
        verify_dmg.copy_app(tmp_path / "sample.dmg", tmp_path)
    assert calls[0][1:4] == ("attach", "-readonly", "-nobrowse")
    assert calls[-1][1] == "detach"


def test_mount_rejects_wrong_applications_link(tmp_path, monkeypatch):
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        if args[1] == "attach":
            (tmp_path / "mount/App.app").mkdir()
            (tmp_path / "mount/Applications").symlink_to("/elsewhere")

    monkeypatch.setattr(verify_dmg, "run", run)
    with pytest.raises(RuntimeError, match="symlink"):
        verify_dmg.copy_app(tmp_path / "sample.dmg", tmp_path)
    assert calls[-1][1] == "detach"


def test_session_must_match_child_and_valid_port(tmp_path):
    session = tmp_path / "session.json"
    process = SimpleNamespace(pid=123, poll=lambda: None)
    session.write_text(json.dumps({"pid": 123, "port": 456, "instance_id": "abc"}))
    assert verify_dmg.wait_session(process, session) == 456
    session.write_text(json.dumps({"pid": 999, "port": 456, "instance_id": "abc"}))
    with pytest.raises(RuntimeError, match="belong"):
        verify_dmg.wait_session(process, session)
    session.write_text(json.dumps({"pid": 123, "port": True, "instance_id": "abc"}))
    with pytest.raises(RuntimeError, match="port"):
        verify_dmg.wait_session(process, session)


def test_backend_checks_auth_version_and_shutdown(tmp_path, monkeypatch):
    calls = []
    process = SimpleNamespace(wait=lambda timeout: 0)
    monkeypatch.setattr(verify_dmg.subprocess, "Popen", lambda *a, **kw: process)
    monkeypatch.setattr(verify_dmg, "wait_session", lambda *a: 1234)
    monkeypatch.setattr(verify_dmg, "stop_process", lambda p: calls.append("cleanup"))

    def request(port, path, token=None, method="GET"):
        calls.append((path, token, method))
        assert port == 1234
        if token is None:
            return 401, b""
        if path == "/api/health":
            return 200, b'{"ok":true}'
        if path in ("/", "/config.js"):
            return 404, b""
        if path == "/api/tasks?limit=1":
            return 200, b"[]"
        if path == "/api/desktop/status":
            return 200, b'{"version":"1.2.3"}'
        return 200, b'{"shutting_down":true}'

    monkeypatch.setattr(verify_dmg, "request", request)
    verify_dmg.check_backend(tmp_path, tmp_path, {}, "secret", "1.2.3")
    assert calls == [
        ("/api/health", None, "GET"), ("/api/health", "secret", "GET"),
        ("/", "secret", "GET"), ("/config.js", "secret", "GET"),
        ("/api/tasks?limit=1", "secret", "GET"), ("/api/desktop/status", "secret", "GET"),
        ("/api/desktop/shutdown", "secret", "POST"), "cleanup",
    ]


def test_backend_cleans_up_on_failure(tmp_path, monkeypatch):
    process = object()
    cleaned = []
    monkeypatch.setattr(verify_dmg.subprocess, "Popen", lambda *a, **kw: process)
    monkeypatch.setattr(verify_dmg, "wait_session", lambda *a: 1234)
    monkeypatch.setattr(verify_dmg, "request", lambda *a: (200, b""))
    monkeypatch.setattr(verify_dmg, "stop_process", cleaned.append)
    with pytest.raises(RuntimeError, match="Unauthenticated"):
        verify_dmg.check_backend(tmp_path, tmp_path, {}, "secret", "1.2.3")
    assert cleaned == [process]


def test_subtitle_check_rejects_unchanged_frames(tmp_path, monkeypatch):
    monkeypatch.setattr(verify_dmg, "run", lambda *a, **kw: b"# header\nframe\n")
    with pytest.raises(RuntimeError, match="render subtitles"):
        verify_dmg.check_subtitles(tmp_path, tmp_path, {})
    assert "你好" in (tmp_path / "sample.srt").read_text(encoding="utf-8")


def test_native_linkage_requires_real_frameworks(monkeypatch, tmp_path):
    executable = tmp_path / "TranslateSub"
    def run(*args):
        assert args == ("/usr/bin/otool", "-L", executable)
        return (b"/System/Library/Frameworks/SwiftUI.framework/Versions/A/SwiftUI\n"
                b"/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit\n"
                b"/System/Library/Frameworks/AVKit.framework/Versions/A/AVKit\n")
    monkeypatch.setattr(verify_dmg, "run", run)
    verify_dmg.check_native_linkage(executable)


@pytest.mark.parametrize("missing", ["SwiftUI", "AppKit", "AVKit"])
def test_native_linkage_rejects_missing_framework(monkeypatch, tmp_path, missing):
    dependencies = "\\n".join(
        f"/System/Library/Frameworks/{name}.framework/Versions/A/{name}"
        for name in ("SwiftUI", "AppKit", "AVKit") if name != missing
    ) + "\\n/usr/lib/swift/_AVKit_SwiftUI.dylib"
    monkeypatch.setattr(verify_dmg, "run", lambda *args: dependencies.encode())
    with pytest.raises(RuntimeError, match=missing):
        verify_dmg.check_native_linkage(tmp_path / "TranslateSub")


def test_native_linkage_rejects_webkit(monkeypatch, tmp_path):
    dependencies = b"/SwiftUI.framework/ /AppKit.framework/ /AVKit.framework/ /WebKit.framework/"
    monkeypatch.setattr(verify_dmg, "run", lambda *args: dependencies)
    with pytest.raises(RuntimeError, match="WebKit"):
        verify_dmg.check_native_linkage(tmp_path / "TranslateSub")
