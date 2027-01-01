from importlib.resources import files
from pathlib import Path

from ..contracts import read
from ..errors import require
from ..fingerprints import installed, sha
from ..manifest import invalidate, verify_bundle
from ..workspace import safe
from . import confirmation


def review(a, m):
    path = safe(a.root, a.bundle)
    target = safe(a.root, a.output)
    require(
        a.output.split("/")[0] not in (".state", "media", "audio", "frames")
        and target != path
        and target.suffix.lower() == (".html" if a.format == "html" else ".mp4"),
        2,
        "invalid_argument",
    )
    require(
        path.suffix.lower() == ".json" and not a.bundle.startswith(".state/"),
        2,
        "invalid_argument",
    )
    if a.format == "clip":
        require(a.end <= a.media["duration_ms"], 2, "invalid_clip_range")
    a.data = read(path)
    a.visual = verify_bundle(a.root, m, a.data)
    bundle_hash = sha(path)
    a.font_hash = "browser-default"
    if a.font_file:
        font = Path(a.font_file).resolve()
        require(
            font.is_file() and font.suffix.lower() in (".ttf", ".ttc", ".otf"),
            4,
            "font_missing",
        )
        a.font_hash = sha(font)
    a.template = (
        files("src.media_cli")
        .joinpath("render", "templates", "viewer.html")
        .read_text(encoding="utf8")
    )
    a.review = confirmation.metadata(a, bundle_hash, a.template)
    a.review_valid = confirmation.valid(a, m)
    if a.format != "html":
        confirmation.authorize(a)
    if not a.review_valid:
        invalidate(m, "render_html", None)
    m["bundle"] = dict(path=a.bundle, sha256=bundle_hash, **a.data["inputs"])


def prepare(a):
    params = dict(
        format=a.format, output=a.output, font=a.font_hash, font_index=a.font_index
    )
    if a.format != "html":
        from .burn import font_path

        a.font = font_path(a)
        params.update(
            start=a.start,
            end=a.end,
            layers=a.layers,
            crf=a.crf,
            version=installed("Pillow"),
            font=sha(a.font) if a.font else None,
        )
    return a.review["review_digest"], params


def build(a, tmp):
    path = tmp / a.output
    path.parent.mkdir(parents=True, exist_ok=True)
    if a.format == "html":
        from .html import compile_html

        compile_html(a, path)
        warnings = []
    else:
        from .burn import encode_video

        warnings = encode_video(a, tmp, path)
    return [a.output], warnings
