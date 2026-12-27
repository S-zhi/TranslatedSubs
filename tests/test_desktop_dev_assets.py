import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "prepare_dev_assets", ROOT / "scripts/desktop/prepare_dev_assets.py"
)
assets = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(assets)


def test_obtain_checks_cached_and_downloaded_bytes(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_bytes(b"pinned")
    expected = assets.digest(source)
    destination = tmp_path / "destination"
    assets.obtain("https://example.org/file", expected, source, destination)
    assert destination.read_bytes() == b"pinned"
    source.unlink()

    def download(command, check):
        assert check and command[0] == "/usr/bin/curl"
        assert "=https" in command
        Path(command[command.index("-o") + 1]).write_bytes(b"download")

    monkeypatch.setattr(subprocess, "run", download)
    with pytest.raises(ValueError, match="SHA-256"):
        assets.obtain("https://example.org/file", expected, source, destination)
    assets.obtain("https://example.org/file", assets.digest(destination), source, destination)


def test_obtain_rejects_symlink(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"data")
    link = tmp_path / "link"
    link.symlink_to(source)
    with pytest.raises(ValueError, match="Symlink"):
        assets.obtain("https://example.org/file", assets.digest(source), link, tmp_path / "out")


def test_prepare_inventories_and_reject_symlinks(tmp_path, monkeypatch):
    def obtain(url, expected, cached, destination):
        destination.write_bytes(url.encode())

    def extract(command, check):
        assert check and command[0] == "/usr/bin/tar"
        source = Path(command[-1]) / "ffmpeg-9.0.2-macos-arm64"
        (source / "bin").mkdir(parents=True)
        (source / "licenses").mkdir()
        for name in ("bin/ffmpeg", "bin/ffprobe", "licenses/COPYING", "build-info.json"):
            (source / name).write_text(name)

    monkeypatch.setattr(assets, "obtain", obtain)
    monkeypatch.setattr(subprocess, "run", extract)
    output = tmp_path / "prepared"
    assets.prepare(output)
    for kind in ("ffmpeg", "fonts"):
        inventory = json.loads((output / kind / "inventory.json").read_text())
        assert inventory["development_only"] is True
        assert inventory["source_sha256"] == assets.digest(output / f"{kind}.archive")
        for entry in inventory["files"]:
            assert entry["sha256"] == assets.digest(output / kind / entry["path"])
    with pytest.raises(ValueError, match="already exists"):
        assets.prepare(output)

    def extract_link(command, check):
        (Path(command[-1]) / "link").symlink_to("/tmp")

    monkeypatch.setattr(subprocess, "run", extract_link)
    with pytest.raises(ValueError, match="Symlinks"):
        assets.prepare(tmp_path / "unsafe")


def test_obtain_retries_tls_errors_with_bounded_timeouts(tmp_path, monkeypatch):
    import hashlib

    destination = tmp_path / "download"
    expected = hashlib.sha256(b"asset").hexdigest()
    commands = []

    def download(command, check):
        assert check
        commands.append(command)
        destination.write_bytes(b"asset")

    monkeypatch.setattr(subprocess, "run", download)
    assets.obtain("https://example.org/file", expected, tmp_path / "missing", destination)
    command, = commands
    assert "--retry-all-errors" in command
    for option, value in (("--retry", "3"), ("--connect-timeout", "20"),
                          ("--max-time", "300"), ("--retry-max-time", "600"),
                          ("--proto", "=https"), ("--proto-redir", "=https")):
        assert command[command.index(option) + 1] == value
