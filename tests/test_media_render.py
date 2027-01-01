from media_support import call, read

from src.media_cli.workspace import begin_bundle, publish_bundle

pytest_plugins = ["media_fixtures"]


def test_html_embeds_frames_and_data(work, capsys):
    call(capsys, work, "render")
    html = (work / "index.html").read_text()
    assert html.count("data:image/jpeg;base64,") == 1
    assert (
        "fetch(" not in html and "media/source" not in html and "innerHTML" not in html
    )
    assert "Hello" in html and "connect-src" in html


def test_untrusted_text_is_inert(work, capsys):
    d = read(work / "bundle.json")
    d["elements"][0]["translation"] = "</script><script>alert(1)</script>"
    publish_bundle(work, begin_bundle(work), d)
    call(capsys, work, "render")
    assert "</script><script>alert" not in (work / "index.html").read_text()


def test_long_content_moves_to_panel(work, capsys):
    d = read(work / "bundle.json")
    d["elements"][0].update(translation="长" * 4000, placement="overlay")
    d["review"]["notes"] = ["time:title:0-2000:adjacent frames"]
    publish_bundle(work, begin_bundle(work), d)
    call(capsys, work, "render")
    html = (work / "index.html").read_text()
    assert "画面空间不足" in html and "长" * 4000 in html


def test_overlay_respects_face_regions(work, capsys):
    d = read(work / "bundle.json")
    d["elements"][0]["placement"] = "overlay"
    d["review"]["notes"] = ["time:title:0-2000:adjacent frames"]
    d["protected_regions"] = [
        dict(
            id="face",
            scene_id="scene_000001",
            bbox=[63, 5, 10, 10],
            start_ms=0,
            end_ms=1000,
            kind="face",
            source="agent",
            confidence=0.9,
        )
    ]
    publish_bundle(work, begin_bundle(work), d)
    call(capsys, work, "render")
    assert "避免遮挡人脸" in (work / "index.html").read_text()
