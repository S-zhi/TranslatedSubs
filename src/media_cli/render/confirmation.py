from ..contracts import read
from ..errors import MediaError, require
from ..fingerprints import digest, sha
from ..workspace import safe

LAYOUT_VERSION = "layout-1"


def metadata(a, bundle_hash, template):
    frames = [frame["sha256"] for frame in a.data["frames"]]
    value = digest(
        [
            bundle_hash,
            a.media["media_sha256"],
            frames,
            LAYOUT_VERSION,
            template,
            a.font_hash,
            a.font_index,
        ]
    )
    return dict(
        bundle_sha256=bundle_hash,
        review_digest=value,
        confirmation_token="review-v1-" + value,
    )


def valid(a, m):
    stage = m["stages"]["render_html"]
    if stage["status"] != "succeeded" or len(stage["artifacts"]) != 1:
        return False
    item = stage["artifacts"][0]
    try:
        state = read(safe(a.root, ".state/review.json"))
        path = safe(a.root, item["path"])
        return (
            state == dict(**a.review, html_sha256=item["sha256"], path=item["path"])
            and path.is_file()
            and path.stat().st_size == item["size_bytes"]
            and sha(path) == item["sha256"]
        )
    except (MediaError, OSError):
        return False


def authorize(a):
    require(
        a.review_valid and a.confirm == a.review["confirmation_token"],
        9,
        "confirmation_stale",
        "Regenerate HTML and confirm the current version",
    )
    checks = a.data["review"]
    require(
        checks["face_checked"] and (a.layers == "speech" or checks["visual_checked"]),
        9,
        "review_incomplete",
    )
