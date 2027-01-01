import shutil

from ..contracts import read, validate
from ..errors import require
from ..fingerprints import digest, encode, sha
from ..workspace import safe
from . import ocr, sampling


def prepare(a):
    a.backend, version, a.engine = ocr.select(a)
    params = {
        k: vars(a)[k]
        for k in (
            "ocr",
            "ocr_language",
            "analysis_fps",
            "scene_threshold",
            "stable_ms",
            "cut_guard_ms",
            "max_gap_ms",
            "min_confidence",
            "frame_quality",
        )
    }
    params.update(backend=a.backend, version=version)
    if a.backend == "rapidocr":
        from importlib.util import find_spec
        from pathlib import Path

        spec = find_spec("rapidocr_onnxruntime")
        if spec and spec.origin:
            models = Path(spec.origin).parent / "models"
            params["model"] = digest(
                [(p.name, sha(p)) for p in sorted(models.glob("*.onnx"))]
            )
    elif a.backend == "macos":
        import platform

        params["model"] = platform.mac_ver()[0]
    return a.media["media_sha256"], params


def build(a, tmp):
    out = tmp / "vision_candidates.json"
    if a.repair:
        d = read(a.root / out.name)
        times = sampling.timeline(a)
        for f in d["frames"]:
            name = f["path"]
            original = safe(a.root, name)
            (tmp / "frames").mkdir(exist_ok=True)
            if original.is_file() and sha(original) == f["sha256"]:
                shutil.copyfile(original, tmp / name)
            else:
                p = min(times, key=lambda p: abs(p - f["time_ms"]))
                require(
                    sampling.extract(a, tmp, name, p) == f["sha256"],
                    3,
                    "upstream_stale",
                    "Rerun vision --force",
                )
    else:
        d = dict(
            schema_version="1.0",
            duration_ms=a.media["duration_ms"],
            media_sha256=a.media["media_sha256"],
            status="ok",
            reason=None,
            ocr_backend=a.backend,
            ocr_version=a.params["version"],
            frames=[],
            scenes=[],
            raw_boxes=[],
            candidates=[],
            dynamic_regions=[],
            protected_regions=[],
            warnings=[],
        )
        if not a.media["has_video"]:
            d.update(status="empty", reason="no_video_stream")
        else:
            samples = sampling.sample(a, tmp, d)
            if not a.engine:
                d.update(
                    status="frames_only",
                    reason="ocr_disabled" if a.ocr == "none" else "ocr_unavailable",
                )
                d["warnings"].append(d["reason"])
            else:
                from .tracking import process

                if a.ocr_language != "auto":
                    d["warnings"].append("ocr_language_hint_unsupported")
                process(a, tmp, d, samples)
    out.write_bytes(encode(validate("vision_candidates", d)))
    return [out.name] + [f["path"] for f in d["frames"]], d["warnings"]
