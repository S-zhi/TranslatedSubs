import json
import subprocess
import sys

import pytest
from media_support import cli


def test_help_without_services():
    result = subprocess.run(
        [sys.executable, "-S", "-m", "src.media_cli", "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0 and "transcribe" in result.stdout
    assert "1.0.2" in cli("--version").stdout


def test_json_stdout_is_single_object(tmp_path):
    r = cli("fetch", "nonexistent", "-w", tmp_path, "--json")
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "failed"


@pytest.mark.parametrize(
    "args",
    [
        "transcribe --beam-size 0",
        "fetch",
        "vision --require-ocr --ocr none",
        "vision --scene-threshold nan",
        "render --format clip --start 2 --end 1",
        "render --confirm abc",
        "render --start .1",
        "render --format clip --start 0 --end 1.0004",
        "fetch local --cookies-mode off",
        "fetch https://example.invalid/?secret=private --unknown",
    ],
)
def test_invalid_arguments_exit_2(args, tmp_path):
    r = cli(*args.split(), "--json", "-w", tmp_path)
    assert r.returncode == 2 and not json.loads(r.stdout)["ok"]
    assert "private" not in r.stdout + r.stderr and not list(tmp_path.iterdir())


def test_internal_error_is_sanitized(tmp_path, monkeypatch, capsys):
    from media_support import call

    from src.media_cli import fetch

    def crash(*_):
        raise RuntimeError("sensitive diagnostic")

    monkeypatch.setattr(fetch, "build", crash)
    source = tmp_path / "source"
    source.write_bytes(b"synthetic")
    result = call(capsys, tmp_path / "work", "fetch", source, code=1)
    assert result["error"]["code"] == "internal_error"
    assert "sensitive" not in json.dumps(result)


def test_invalid_local_media(tmp_path):
    import shutil

    source = tmp_path / "broken"
    source.write_bytes(b"broken")
    result = cli("fetch", source, "-w", tmp_path / "work", "--json", "--offline")
    assert result.returncode == (6 if shutil.which("ffprobe") else 4)
    assert not json.loads(result.stdout)["artifacts"]
