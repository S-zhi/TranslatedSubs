import base64
import json

import pytest
from full_frame_support import FIX, add_ocr, assembler, coverage, reviewed
from media_support import call, read

from src.media_cli.errors import MediaError
from src.media_cli.fingerprints import sha
from src.media_cli.render import burn
from src.media_cli.vision import ocr, tracking
from src.media_cli.workspace import begin_bundle

pytest_plugins = ["full_frame_offline"]


def deliver(work, review=None, **options):
    assembler.publish(work, begin_bundle(work), review or reviewed())
    return coverage.audit(work, "zh-CN", render=True, **options)


def viewer(work):
    html = (work / "index.html").read_text(encoding="utf8")
    payload = html.split('<script type="application/json" id="data">', 1)[1].split(
        "</script>", 1
    )[0]
    return json.loads(payload)


def test_default_delivery_never_burns(offline_work):
    work = offline_work
    result = deliver(work)
    assert result["render"]["artifacts"] == ["index.html"]
    assert result["render"]["bundle_sha256"] == sha(work / "bundle.json")
    assert (work / "index.html").is_file()
    assert read(work / "manifest.json")["exports"] == []
    assert not (work / "exports").exists()
    assert list(work.rglob("*.mp4")) == [work / "media/source.mp4"]


@pytest.mark.parametrize("args", [("mp4",), ("clip", "--start", "0", "--end", "1")])
def test_explicit_request_without_review_is_rejected(offline_work, capsys, args):
    deliver(offline_work)
    result = call(capsys, offline_work, "render", "--format", *args, code=9)
    assert result["error"]["code"] == "confirmation_required"
    assert not (offline_work / "exports").exists()


@pytest.mark.parametrize("change", [{"bbox": [5, 5, 50, 10]}, {"translation": "你好"}])
def test_changed_bbox_or_content_invalidates_authorization(
    offline_work, capsys, change
):
    work = offline_work
    old = deliver(work)["render"]["confirmation_token"]
    review = reviewed()
    review["elements"][0].update(change)
    current = deliver(work, review)["render"]["confirmation_token"]
    assert current != old
    result = call(capsys, work, "render", "--format", "mp4", "--confirm", old, code=9)
    assert result["error"]["code"] == "confirmation_stale"
    assert not (work / "exports").exists()


def test_cached_render_propagates_confirmation_token(offline_work):
    first = deliver(offline_work)["render"]
    cached = coverage.audit(offline_work, "zh-CN", render=True)["render"]
    assert first["cached"] is False
    assert cached == dict(first, cached=True)
    assert cached["confirmation_token"] == "review-v1-" + first["review_digest"]
    assert cached["bundle_sha256"] == sha(offline_work / "bundle.json")


def test_large_html_warning_keeps_all_keyframes(pipeline):
    work = pipeline(cuts=[1000])
    review = reviewed()
    review["titles"]["f000002"] = "第二幕"
    result = deliver(work, review, limit=1)
    assert "large_html_all_frames_embedded" in result["warnings"]
    assert result["html_bytes"] == (work / "index.html").stat().st_size
    frames = viewer(work)["frames"]
    originals = read(work / "vision_candidates.json")["frames"]
    assert len(frames) == len(originals) == 2
    for frame, original in zip(frames, originals):
        image = base64.b64encode((work / original["path"]).read_bytes()).decode()
        assert frame["image"] == "data:image/jpeg;base64," + image
        assert frame["time"] == original["time_ms"]


def test_malicious_text_is_inert_in_html(pipeline, monkeypatch):
    text = read(FIX / "malicious_text.json")
    review = reviewed()
    review["titles"]["f000001"] = text
    review["notes"].append(text)
    review["elements"].clear()

    def recognize(a, tmp, visual, samples):
        add_ocr(visual, review, "banner", [text], text, text, [10, 10, 55, 25])
        review["elements"][0]["reason"] = text

    monkeypatch.setattr(ocr, "select", lambda a: ("rapidocr", "mock", object()))
    monkeypatch.setattr(tracking, "process", recognize)
    work = pipeline()
    deliver(work, review)
    html = (work / "index.html").read_text()
    assert html.count("<script") == html.count("</script>") == 2
    assert "<img src=x" not in html and "<svg onload" not in html
    assert "innerHTML" not in html and "connect-src 'none'" in html
    assert "\u2028" not in html and "\u2029" not in html
    data = viewer(work)
    assert data["frames"][0]["title"] == data["notes"][0] == text
    cue = data["frames"][0]["items"][0]["element"]
    for field in ("raw_text", "source", "translation", "reason"):
        assert cue[field] == text


def test_face_conflict_avoids_moving_protected_regions(offline_work):
    review = reviewed()
    review["protected_regions"] = read(FIX / "face_conflict.json")
    heading = review["elements"][0]
    heading.update(start_ms=0, end_ms=2000, timing_evidence="stable throughout")
    review["elements"] = [
        dict(heading, key=key, bbox=[x, 12, 10, 15])
        for key, x in [("left", 20), ("right", 35), ("clear", 70)]
    ]
    deliver(offline_work, review)
    items = viewer(offline_work)["frames"][0]["items"]
    assert [item["reason"] for item in items] == ["避免遮挡人脸", "避免遮挡人脸", None]


def test_confirmed_version_can_export_clip(offline_work, capsys, monkeypatch):
    token = deliver(offline_work)["render"]["confirmation_token"]

    def encode(cmd, *_):
        if "-filter_complex" in cmd:
            assert "trim=start=0.5:end=1.5" in cmd[cmd.index("-filter_complex") + 1]
            cmd[-1].write_bytes(b"encoded clip")

    monkeypatch.setattr(burn, "run", encode)
    monkeypatch.setattr(
        burn, "probe", lambda p: dict(has_video=True, has_audio=False, duration_ms=1000)
    )
    result = call(
        capsys,
        offline_work,
        "render",
        "--format",
        "clip",
        "--start",
        "0.5",
        "--end",
        "1.5",
        "--confirm",
        token,
    )
    assert result["artifacts"] == ["exports/clip_500_1500.mp4"]
    assert (offline_work / result["artifacts"][0]).read_bytes() == b"encoded clip"


def test_failed_burn_keeps_previous_delivery(offline_work, capsys, monkeypatch):
    work = offline_work
    token = deliver(work)["render"]["confirmation_token"]
    output = work / "exports/translated.mp4"
    output.parent.mkdir()
    output.write_bytes(b"previous export")
    paths = [
        work / name for name in ("bundle.json", "index.html", ".state/review.json")
    ]
    prior = {p: p.read_bytes() for p in [*paths, output]}

    def fail(cmd, code, number):
        cmd[-1].write_bytes(b"partial video")
        raise MediaError(number, code)

    monkeypatch.setattr(burn, "run", fail)
    result = call(
        capsys, work, "render", "--format", "mp4", "--confirm", token, code=10
    )
    assert result["error"]["code"] == "encode_failed" and not result["artifacts"]
    assert all(path.read_bytes() == data for path, data in prior.items())
    assert not list((work / ".state/tmp").rglob("*.mp4"))
    assert coverage.audit(work, "zh-CN", render=True)["render"]["cached"]
