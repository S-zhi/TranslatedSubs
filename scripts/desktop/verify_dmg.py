#!/usr/bin/env python3
"""Verify a relocated macOS desktop DMG without downloading models."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def run(*args, cwd=None, env=None, timeout=120):
    return subprocess.run(
        [str(arg) for arg in args], cwd=cwd, env=env, timeout=timeout,
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout


@contextmanager
def mounted(dmg: Path, mount: Path):
    mount.mkdir()
    attached = False
    try:
        run("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
            "-mountpoint", mount, dmg)
        attached = True
        yield mount
    finally:
        if attached or os.path.ismount(mount):
            try:
                run("/usr/bin/hdiutil", "detach", mount)
            except (subprocess.SubprocessError, OSError):
                run("/usr/bin/hdiutil", "detach", "-force", mount)


def copy_app(dmg: Path, work: Path) -> Path:
    with mounted(dmg, work / "mount") as volume:
        apps = [path for path in volume.glob("*.app") if path.is_dir() and not path.is_symlink()]
        link = volume / "Applications"
        if len(apps) != 1 or not link.is_symlink() or os.readlink(link) != "/Applications":
            raise RuntimeError("DMG must contain one app and an /Applications symlink")
        destination = work / "Relocated App" / apps[0].name
        destination.parent.mkdir()
        run("/usr/bin/ditto", apps[0], destination)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", destination)
    return destination


def isolated_environment(work: Path, resources: Path, endpoint: str, token: str, version: str):
    home = work / "home"
    home.mkdir()
    tmp = work / "tmp"
    tmp.mkdir()
    return {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "LANG": "en_US.UTF-8",
        "SUBTRANS_DESKTOP_HOME": str(home / "TranslateSub"),
        "SUBTRANS_DESKTOP": "1",
        "SUBTRANS_DESKTOP_VERSION": version,
        "SUBTRANS_DESKTOP_SESSION_TOKEN": token,
        "SUBTRANS_DESKTOP_FFMPEG": str(resources / "bin/ffmpeg"),
        "SUBTRANS_DESKTOP_FFPROBE": str(resources / "bin/ffprobe"),
        "SUBTRANS_DESKTOP_MODEL_ENDPOINT": endpoint,
        "HF_ENDPOINT": endpoint,
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "NO_PROXY": "*",
        "no_proxy": "*",
        "FONTCONFIG_FILE": str(resources / "fonts/fonts.conf"),
        "FONTCONFIG_PATH": str(resources / "fonts"),
    }


def check_subtitles(resources: Path, work: Path, env: dict):
    env = {key: value for key, value in env.items() if key != "SUBTRANS_DESKTOP_SESSION_TOKEN"}
    ffmpeg = resources / "bin/ffmpeg"
    ffprobe = resources / "bin/ffprobe"
    (work / "sample.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nHello world\n你好，世界\n", encoding="utf-8",
    )
    common = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
              "-f", "lavfi", "-i", "color=c=black:s=320x180:r=5:d=1"]
    # Compare decoded frames before encoding to establish that libass rendered text.
    baseline = run(*common, "-f", "framemd5", "-", cwd=work, env=env)
    rendered = run(*common, "-vf", "subtitles=sample.srt", "-f", "framemd5", "-",
                   cwd=work, env=env)
    def frames(data):
        return [line for line in data.splitlines() if not line.startswith(b"#")]

    if not frames(rendered) or frames(rendered) == frames(baseline):
        raise RuntimeError("Bundled FFmpeg did not render subtitles")
    run(*common, "-vf", "subtitles=sample.srt", "-c:v", "mpeg4", "sample.mp4",
        cwd=work, env=env)
    probe = json.loads(run(ffprobe, "-v", "error", "-show_streams", "-of", "json",
                           work / "sample.mp4", cwd=work, env=env))
    if not any(s.get("codec_type") == "video" and s.get("width") == 320
               and s.get("height") == 180 for s in probe.get("streams", [])):
        raise RuntimeError("Bundled ffprobe did not recognize the rendered video")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(port: int, path: str, token: str | None = None, method="GET"):
    if not 1 <= port <= 65535:
        raise RuntimeError("Invalid backend port")
    headers = {"X-API-Token": token} if token else {}
    req = Request(f"http://127.0.0.1:{port}{path}", headers=headers, method=method)
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=5) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def wait_session(process, session: Path, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Backend exited before startup (code {process.returncode})")
        try:
            descriptor = json.loads(session.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            time.sleep(0.1)
            continue
        if descriptor.get("pid") != process.pid or not descriptor.get("instance_id"):
            raise RuntimeError("Backend session does not belong to the launched process")
        port = descriptor.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            raise RuntimeError("Invalid backend session port")
        return port
    raise RuntimeError("Backend startup timed out")


def stop_process(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)
    except ProcessLookupError:
        process.wait(timeout=5)


def check_backend(resources: Path, work: Path, env: dict, token: str, version: str):
    session = work / "session.json"
    process = subprocess.Popen(
        [str(resources / "backend/translatedsubs-backend"), "--session-file", str(session)],
        cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        port = wait_session(process, session)
        if request(port, "/api/health")[0] != 401:
            raise RuntimeError("Unauthenticated backend request was not rejected")
        status, body = request(port, "/api/health", token)
        if status != 200 or json.loads(body).get("ok") is not True:
            raise RuntimeError("Backend health check failed")
        status, body = request(port, "/", token)
        if status != 404:
            raise RuntimeError("Backend must not serve a Web home page")
        status, body = request(port, "/config.js", token)
        if status != 404:
            raise RuntimeError("Backend must not serve Web configuration")
        status, body = request(port, "/api/tasks?limit=1", token)
        if status != 200 or not isinstance(json.loads(body), list):
            raise RuntimeError("Backend task list check failed")
        status, body = request(port, "/api/desktop/status", token)
        if status != 200 or json.loads(body).get("version") != version:
            raise RuntimeError("Desktop status version does not match the bundle")
        status, body = request(port, "/api/desktop/shutdown", token, "POST")
        if status != 200 or json.loads(body).get("shutting_down") is not True:
            raise RuntimeError("Backend shutdown request failed")
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Backend shutdown timed out") from exc
        if code != 0:
            raise RuntimeError(f"Backend exited with code {code}")
    finally:
        stop_process(process)


def check_native_linkage(executable: Path):
    """Require direct system framework linkage for the native UI and player."""
    dependencies = run("/usr/bin/otool", "-L", executable)
    if b"/WebKit.framework/" in dependencies:
        raise RuntimeError("Native application must not link WebKit")
    for framework in (b"/SwiftUI.framework/", b"/AppKit.framework/", b"/AVKit.framework/"):
        if framework not in dependencies:
            raise RuntimeError(f"Native application must link {framework.decode().strip('/')}")


def verify(dmg: Path):
    if sys.platform != "darwin":
        raise RuntimeError("DMG verification requires macOS")
    dmg = dmg.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="subtrans-dmg-", dir="/tmp") as temporary:
        work = Path(temporary).resolve()
        app = copy_app(dmg, work)
        with (app / "Contents/Info.plist").open("rb") as stream:
            version = plistlib.load(stream)["CFBundleShortVersionString"]
        resources = app / "Contents/Resources"
        if (resources / "backend/_internal/web").exists():
            raise RuntimeError("Bundle must not contain Web resources")
        executable = app / "Contents/MacOS" / plistlib.loads(
            (app / "Contents/Info.plist").read_bytes()
        )["CFBundleExecutable"]
        check_native_linkage(executable)
        # Reserve a non-listening loopback port so model HTTP requests cannot connect.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocked:
            blocked.bind(("127.0.0.1", 0))
            endpoint = f"https://127.0.0.1:{blocked.getsockname()[1]}"
            token = secrets.token_hex(32)
            env = isolated_environment(work, resources, endpoint, token, version)
            check_subtitles(resources, work, env)
            check_backend(resources, work, env, token, version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dmg", type=Path)
    args = parser.parse_args()
    try:
        verify(args.dmg)
    except (OSError, RuntimeError, ValueError, KeyError, URLError,
            subprocess.SubprocessError) as exc:
        # Avoid printing command output or environment, which may contain secrets.
        print(f"DMG verification failed ({type(exc).__name__})", file=sys.stderr)
        if isinstance(exc, RuntimeError):
            print(str(exc), file=sys.stderr)
        return 1
    print("DMG verification passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
