import pytest
from media_support import call, read

from src.media_cli.errors import MediaError
from src.media_cli.fingerprints import encode
from src.media_cli.workspace import begin_bundle, locked, publish_bundle

pytest_plugins = ["media_fixtures"]


def test_cache_hit_preserves_artifacts(work, capsys, monkeypatch):
    from src.media_cli import vision

    monkeypatch.setattr(vision, "build", lambda *_: pytest.fail())
    assert call(capsys, work, "vision", "--ocr", "none")["cached"]


def test_transcribe_change_keeps_vision(work, capsys):
    call(capsys, work, "render")
    call(capsys, work, "transcribe", "--segment", "original")
    assert call(capsys, work, "vision", "--ocr", "none")["cached"]
    assert call(capsys, work, "render", code=3)["error"]["code"] == "upstream_stale"


@pytest.mark.parametrize(
    "stage,name,args",
    [
        ("transcribe", "original.srt", []),
        ("vision", "frames/f000001.jpg", ["--ocr", "none"]),
        ("vision", "vision_candidates.json", ["--ocr", "none"]),
    ],
)
def test_missing_artifact_recovers(work, capsys, stage, name, args):
    before = (work / name).read_bytes()
    (work / name).unlink()
    assert not call(capsys, work, stage, *args)["cached"]
    assert (work / name).read_bytes() == before


def test_interrupted_stage_is_resumable(work, capsys, monkeypatch):
    from src.media_cli import vision

    def stop(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(vision, "build", stop)
        call(capsys, work, "vision", "--ocr", "none", "--force", code=130)
    path = work / "manifest.json"
    m = read(path)
    assert m["stages"]["vision"]["status"] == "failed"
    m["stages"]["vision"]["status"] = "running"
    path.write_bytes(encode(m))
    assert not call(capsys, work, "vision", "--ocr", "none")["cached"]


def test_workspace_lock_rejects_concurrent_write(work, capsys):
    with locked(work):
        assert (
            call(capsys, work, "transcribe", code=11)["error"]["code"]
            == "workspace_busy"
        )


def test_external_bundle_publish_uses_workspace_lock(work):
    expected = begin_bundle(work)
    path = work / "bundle.json"
    data = read(path)
    data["producer"] = "updated"
    with locked(work), pytest.raises(MediaError) as error:
        publish_bundle(work, expected, data)
    assert error.value.exit_code == 11 and read(path) != data
    publish_bundle(work, expected, data)
    assert read(path) == data


@pytest.mark.parametrize(
    "name,code",
    [
        ("bundle.json", 11),
        ("transcript.json", 3),
        ("media/source.mp4", 3),
        ("vision_candidates.json", 3),
    ],
)
def test_external_bundle_publish_rejects_concurrent_change(work, name, code):
    expected = begin_bundle(work)
    path = work / "bundle.json"
    data = read(path)
    (work / name).write_bytes(b"changed")
    before = path.read_bytes()
    with pytest.raises(MediaError) as error:
        publish_bundle(work, expected, data)
    assert error.value.exit_code == code and path.read_bytes() == before


@pytest.mark.parametrize(
    "name",
    ["/tmp/escape.html", "../escape.html", "link/output.html", "frames/../index.html"],
)
def test_paths(work, capsys, name):
    (work / "link").symlink_to(work.parent)
    call(capsys, work, "render", "--output", name, code=3)


def test_bundle_publish_rejects_racing_creation_and_deletion(work):
    path = work / "bundle.json"
    draft = read(path)
    existing = begin_bundle(work)
    path.unlink()
    with pytest.raises(MediaError) as conflict:
        publish_bundle(work, existing, draft)
    assert conflict.value.exit_code == 11 and not path.exists()
    absent = begin_bundle(work)
    publish_bundle(work, absent, draft)
    with pytest.raises(MediaError) as conflict:
        publish_bundle(work, absent, draft)
    assert conflict.value.exit_code == 11 and read(path) == draft
