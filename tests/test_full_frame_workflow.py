import pytest
from full_frame_support import add_ocr, assembler, coverage, reviewed
from media_support import call, read

from src.media_cli import fetch, transcribe, vision
from src.media_cli.errors import MediaError
from src.media_cli.workspace import begin_bundle

pytest_plugins = ["full_frame_offline"]


def test_no_video_stream_stops_full_frame_delivery(pipeline):
    work = pipeline(video=False, audio=True)
    visual = read(work / "vision_candidates.json")
    assert (visual["status"], visual["reason"], visual["frames"]) == (
        "empty",
        "no_video_stream",
        [],
    )
    with pytest.raises(MediaError) as error:
        assembler.publish(work, begin_bundle(work), reviewed())
    assert (error.value.exit_code, error.value.code) == (3, "no_video_stream")
    assert not (work / "bundle.json").exists()
    assert not (work / "index.html").exists()


@pytest.mark.parametrize(
    "audio,reason", [(False, "no_audio_stream"), (True, "no_speech")]
)
def test_empty_transcript_keeps_visual_elements(pipeline, audio, reason):
    work = pipeline(audio=audio)
    speech = read(work / "transcript.json")
    assert (speech["status"], speech["reason"], speech["segments"]) == (
        "empty",
        reason,
        [],
    )
    assert not (work / "original.srt").read_text(encoding="utf-8-sig").strip()
    assert read(work / "vision_candidates.json")["status"] == "frames_only"
    assembler.publish(work, begin_bundle(work), reviewed())
    report = coverage.audit(work, "zh-CN", render=True)
    assert (report["speech"], report["visual"]) == (0, 1)
    (element,) = read(work / "bundle.json")["elements"]
    assert (element["origin"], element["translation"]) == ("visual", "欢迎")
    assert "欢迎" in (work / "index.html").read_text()


def test_frames_only_requires_visual_review(offline_work):
    with pytest.raises(MediaError, match="visual review required"):
        assembler.publish(
            offline_work,
            begin_bundle(offline_work),
            dict(reviewed(), visual_checked=False),
        )
    assert not (offline_work / "bundle.json").exists()


def test_reuses_current_artifacts(offline_work, monkeypatch, capsys):
    work = offline_work
    assembler.publish(work, begin_bundle(work), reviewed())
    before = begin_bundle(work)
    for module in (fetch, transcribe, vision):
        monkeypatch.setattr(
            module, "build", lambda *_: pytest.fail("unexpected rebuild")
        )
    for args in [
        ("fetch", work.parent / "input.mp4"),
        ("transcribe",),
        ("vision", "--ocr", "none"),
    ]:
        assert call(capsys, work, *args)["cached"] is True
    assert coverage.audit(work, "zh-CN")["visual"] == 1
    assert begin_bundle(work) == before


@pytest.mark.parametrize(
    "stage,code", [("fetch", 6), ("transcribe", 7), ("vision", 11)]
)
def test_cli_failures_preserve_artifacts(
    offline_work, capsys, monkeypatch, stage, code
):
    work = offline_work
    assembler.publish(work, begin_bundle(work), reviewed())
    coverage.audit(work, "zh-CN", render=True)
    paths = [p for p in work.rglob("*") if p.is_file() and p.name != "manifest.json"]
    prior = {p: p.read_bytes() for p in paths}
    module, args = {
        "fetch": (fetch, [work.parent / "input.mp4"]),
        "transcribe": (transcribe, []),
        "vision": (vision, ["--ocr", "none"]),
    }[stage]

    def fail(a, tmp):
        (tmp / "partial").write_bytes(b"interrupted")
        raise MediaError(code, "stage_failed")

    monkeypatch.setattr(module, "build", fail)
    result = call(capsys, work, stage, *args, "--force", code=code)
    assert result["error"]["code"] == "stage_failed" and not result["artifacts"]
    assert all(p.read_bytes() == data for p, data in prior.items())
    assert not list(work.rglob("partial"))


@pytest.mark.parametrize("path", ["/home/user/demo", "/tmp/demo", r"C:\demo"])
def test_screencast_paths_are_text(offline_work, path):
    expected = begin_bundle(offline_work)
    video, visual, speech = assembler.inputs(offline_work, expected)
    visual.update(status="ok", reason=None, ocr_backend="rapidocr", warnings=[])
    review = reviewed()
    review["elements"].clear()
    add_ocr(
        visual, review, "in_frame_text", [path], path, f"打开 {path}", [1, 1, 40, 8]
    )
    coverage.public_text(visual["raw_boxes"])
    data = assembler.assemble(expected, video, visual, speech, review)
    (item,) = data["elements"]
    assert item["raw_text"] == item["source"] == path
    assert item["translation"] == f"打开 {path}"


@pytest.mark.parametrize(
    "data",
    [
        {"review": {"notes": ["saved: /tmp/private"]}},
        {"frames": [{"path": "/home/user/demo.jpg"}]},
        {"video": {"path": r"C:\private\source.mp4"}},
        {"elements": [{"reason": "/workspace/private"}]},
        {"elements": [{"source": "Authorization: Bearer secret"}]},
        {"elements": [{"translation": "api_key=secret"}]},
        {"raw_text": "review-v1-private"},
        {"text": "https://user:pass@example.invalid/"},
    ],
)
def test_private_content_is_rejected(data):
    with pytest.raises(MediaError) as error:
        coverage.public_text(data)
    assert (error.value.exit_code, error.value.code) == (8, "private_content")
