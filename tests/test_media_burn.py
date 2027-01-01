from types import SimpleNamespace

import pytest
from media_support import call, example, generate, read

from src.media_cli import transcribe
from src.media_cli.errors import MediaError
from src.media_cli.fetch import probe
from src.media_cli.render import burn
from src.media_cli.workspace import begin_bundle, publish_bundle

pytest_plugins = ["media_fixtures"]


def test_clip_rebases_audio_and_overlays(tmp_path, monkeypatch, capsys):
    root = tmp_path / "work"
    call(capsys, root, "fetch", generate(tmp_path / "in.mp4", audio=True))
    model = tmp_path / "model"
    model.mkdir()
    monkeypatch.setattr(
        transcribe, "infer", lambda *_: ([], SimpleNamespace(language="en"))
    )
    call(capsys, root, "transcribe", "--model", model)
    call(capsys, root, "vision", "--ocr", "none")
    publish_bundle(root, begin_bundle(root), example(root))
    token = call(capsys, root, "render")["confirmation_token"]
    result = call(
        capsys,
        root,
        "render",
        "--format",
        "clip",
        "--confirm",
        token,
        "--start",
        "0.5",
        "--end",
        "1.5",
    )
    info = probe(root / result["artifacts"][0])
    assert info["has_audio"] and abs(info["duration_ms"] - 1000) <= 100
    assert "overlay_skipped_title" in result["warnings"]


def test_dynamic_regions_are_not_drawn(work, capsys):
    d = read(work / "bundle.json")
    d["elements"][0].update(dynamic=True, dynamic_kind="ticker", placement="overlay")
    d["review"]["notes"] = ["time:title:0-2000:adjacent frames"]
    publish_bundle(work, begin_bundle(work), d)
    token = call(capsys, work, "render")["confirmation_token"]
    result = call(capsys, work, "render", "--format", "mp4", "--confirm", token)
    assert "overlay_skipped_title" in result["warnings"]


def test_failed_burn_keeps_html(work, capsys, monkeypatch):
    def fail(*_):
        raise MediaError(10, "encode_failed")

    token = call(capsys, work, "render")["confirmation_token"]
    monkeypatch.setattr(burn, "encode_video", fail)
    call(capsys, work, "render", "--format", "mp4", "--confirm", token, code=10)
    assert call(capsys, work, "render")["cached"]
    assert not (work / "exports/translated.mp4").exists()


def test_opaque_video_layer_is_rebased(work, capsys):
    import shutil
    import subprocess

    pytest.importorskip("PIL.ImageFont")
    if not shutil.which("fc-match"):
        pytest.skip("No system font discovery")
    d = read(work / "bundle.json")
    d["elements"][0].update(
        background_color="#00CC11", placement="overlay", start_ms=400, end_ms=1200
    )
    d["review"]["notes"] = ["time:title:400-1200:adjacent frames verified"]
    publish_bundle(work, begin_bundle(work), d)
    call(capsys, work, "render")
    token = call(capsys, work, "render")["confirmation_token"]
    result = call(
        capsys,
        work,
        "render",
        "--format",
        "clip",
        "--confirm",
        token,
        "--start",
        "0.5",
        "--end",
        "1.8",
    )

    def sample(t):
        return subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(t),
                "-i",
                work / result["artifacts"][0],
                "-vf",
                "crop=4:4:36:22,scale=1:1",
                "-frames:v",
                "1",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ]
        )

    assert sample(0.2)[1] > 160 and sample(0.9)[1] < 35


def test_face_check_and_clip_range(work, capsys):
    d = read(work / "bundle.json")
    d["review"]["face_checked"] = False
    publish_bundle(work, begin_bundle(work), d)
    token = call(capsys, work, "render")["confirmation_token"]
    call(capsys, work, "render", "--format", "mp4", "--confirm", token, code=9)
    call(
        capsys,
        work,
        "render",
        "--format",
        "clip",
        "--start",
        "0",
        "--end",
        "2.001",
        "--confirm",
        token,
        code=2,
    )
