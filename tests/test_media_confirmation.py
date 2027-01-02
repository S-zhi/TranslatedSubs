import pytest
from media_support import call, read

from src.media_cli.fingerprints import encode

pytest_plugins = ["media_fixtures"]


@pytest.mark.parametrize("name", ["index.html", ".state/review.json"])
def test_cached_html_returns_confirmation(work, capsys, name):
    first = call(capsys, work, "render")
    again = call(capsys, work, "render")
    assert again == dict(first, cached=True)
    assert again["confirmation_token"] == "review-v1-" + first["review_digest"]
    (work / name).write_text("{}")
    call(
        capsys,
        work,
        "render",
        "--format",
        "mp4",
        "--confirm",
        again["confirmation_token"],
        code=9,
    )
    assert call(capsys, work, "render") == first


def test_html_never_starts_encoder(work, capsys, monkeypatch):
    from src.media_cli.render import burn

    monkeypatch.setattr(burn, "encode_video", lambda *_: pytest.fail())
    call(capsys, work, "render")
    assert not (work / "exports").exists()


@pytest.mark.parametrize(
    "field,value", [("translation", "Changed"), ("bbox", [1, 2, 3, 4])]
)
def test_modified_bundle_invalidates_confirmation(work, capsys, field, value):
    token = call(capsys, work, "render")["confirmation_token"]
    p = work / "bundle.json"
    data = read(p)
    data["elements"][0][field] = value
    p.write_bytes(encode(data))
    result = call(capsys, work, "render", "--format", "mp4", "--confirm", token, code=9)
    assert "confirmation_token" not in result


def test_force_does_not_bypass_confirmation(work, capsys):
    call(capsys, work, "render", "--format", "mp4", "--force", code=9)
