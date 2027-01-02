import sys

from ..contracts import read
from ..errors import MediaError, require
from ..fingerprints import digest, installed
from ..workspace import atomic, safe
from .macos_backend import VisionBackend
from .rapidocr_backend import RapidBackend


def select(a):
    if not a.media["has_video"] or a.ocr == "none":
        return "none", None, None
    order = ["macos", "rapidocr"] if sys.platform == "darwin" else ["rapidocr"]
    for name in order if a.ocr == "auto" else [a.ocr]:
        try:
            engine = VisionBackend() if name == "macos" else RapidBackend()
            return (
                name,
                installed(
                    "pyobjc-framework-Vision"
                    if name == "macos"
                    else "rapidocr-onnxruntime"
                ),
                engine,
            )
        except Exception:
            continue
    require(
        a.ocr == "auto" and not a.require_ocr,
        4,
        "ocr_unavailable",
        "Install ocr-rapid or ocr-macos",
    )
    return "none", None, None


def normalize(points, width, height):
    quad = [
        [
            round(max(0, min(100, float(x) * 100 / width)), 4),
            round(max(0, min(100, float(y) * 100 / height)), 4),
        ]
        for x, y in points
    ]
    xs, ys = zip(*quad)
    return quad, [
        min(xs),
        min(ys),
        min(100 - min(xs), round(max(xs) - min(xs), 4)),
        min(100 - min(ys), round(max(ys) - min(ys), 4)),
    ]


def primary(a, path, frame, raw):
    """Reuse only a complete primary pass for this exact frame and model."""
    key = digest(["primary-1", frame["sha256"], a.params])
    name = f".state/checkpoints/{key}.json"
    checkpoint = safe(a.root, name)
    if not a.force and checkpoint.is_file():
        try:
            cached = read(checkpoint)
            if isinstance(cached, dict) and cached.get("digest") == digest(
                cached.get("boxes")
            ):
                for box in cached["boxes"]:
                    raw.append(
                        dict(box, id=f"r{len(raw) + 1:07}", frame_id=frame["id"])
                    )
                return
        except MediaError:
            pass
    start = len(raw)
    recognize(a, path, frame, raw)
    boxes = raw[start:]
    checkpoint.parent.mkdir(exist_ok=True)
    atomic(a.root, name, dict(digest=digest(boxes), boxes=boxes))


def recognize(a, path, frame, raw, crop=None):
    width, height = frame["width"], frame["height"]
    x, y, w, h, scale = crop or (0, 0, width, height, 1)
    try:
        result = list(a.engine.recognize(path, w * scale, h * scale))
        for points, text, score in sorted(
            result, key=lambda r: (float(r[0][0][1]), float(r[0][0][0]), r[1])
        ):
            quad, bbox = normalize(
                [(x + u / scale, y + v / scale) for u, v in points], width, height
            )
            if min(bbox[2:]) <= 0 or not text.strip():
                continue
            raw.append(
                dict(
                    id=f"r{len(raw) + 1:07}",
                    frame_id=frame["id"],
                    raw_text=text,
                    confidence=float(score),
                    quad=quad,
                    bbox=bbox,
                    low_confidence=float(score) < a.min_confidence,
                    **{"pass": "region_retry" if crop else "primary"},
                )
            )
    except Exception:
        raise MediaError(7, "ocr_inference_failed") from None
