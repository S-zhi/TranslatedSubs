"""Audit a reviewed bundle against #609, optionally compiling its offline preview."""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from src.media_cli import contracts, manifest
from src.media_cli.errors import MediaError, require
from src.media_cli.fingerprints import sha
from src.media_cli.workspace import locked, safe

PRODUCER = "full-frame-translate"
SIZE_LIMIT = 50 * 1024 * 1024
PRIVATE = re.compile(
    r"review-v1-|(?:cookie|authorization|api[_-]?key|access_token|password|signature)\s*[:=]"
    r"|bearer\s+\S+|https?://[^/\s]+@|file://",
    re.I,
)
PRIVATE_PATH = re.compile(
    r"(?:^|[\s\"'=:(])(?:[A-Za-z]:[\\/]|/(?:home|Users|tmp|private|workspace|var|root)/)",
    re.I,
)
# OCR, ASR and translated screen content can quote terminal commands verbatim.
MEDIA_TEXT = {"raw_text", "source", "translation", "text", "value_text"}


def public_text(value, field=None):
    if isinstance(value, str):
        require(not PRIVATE.search(value), 8, "private_content")
        if field not in MEDIA_TEXT:
            require(not PRIVATE_PATH.search(value), 8, "private_content")
    elif isinstance(value, dict):
        for key, item in value.items():
            public_text(item, key)
    elif isinstance(value, list):
        for item in value:
            public_text(item)


def observed(frames):
    times = [f["time_ms"] for f in frames]
    return min(times), max(times) + 1


def check_coverage(data, vision, transcript, target):
    contracts.validate("bundle", data, visual=vision, speech=transcript)
    public_text(data)
    require(data["producer"] == PRODUCER and data["target_language"] == target)
    require(all(data["inputs"].values()) and vision["frames"], 8, "missing_inputs")
    require(data["review"]["visual_checked"], 8, "visual_review_required")
    frames = contracts.index(vision["frames"])
    order = sorted(frames, key=lambda k: (frames[k]["time_ms"], k))
    require([f["id"] for f in data["frames"]] == order, 8, "frame_coverage")
    for region in vision["protected_regions"]:
        require(region in data["protected_regions"], 8, "missing_protection")
    candidates = contracts.index(vision["candidates"])
    cues = contracts.index(transcript["segments"])
    used, segments, excluded = set(), [], set()
    notes = data["review"]["notes"]
    for note in notes:
        if note.startswith("excluded:"):
            _, key, reason = note.split(":", 2)
            require(reason.strip() and key not in excluded, 8, "invalid_exclusion")
            excluded.add(key)
    warnings = []
    if not data["review"]["face_checked"]:
        warnings.append("face_review_required")
    counts = Counter()
    for e in data["elements"]:
        counts[e["disposition"]] += 1
        counts["dynamic"] += e["dynamic"]
        counts["panel_only"] += e["placement"] == "panel_only"
        bounds = e["start_ms"], e["end_ms"]
        ids = e["candidate_ids"]
        refs = [frames[k] for k in e["frame_ids"]]
        require(bool(ids) == (e["origin"] == "ocr"))
        require(bool(e["segment_ids"]) == (e["origin"] == "asr"))
        if e["origin"] == "asr":
            counts["speech"] += 1
            (cue,) = (cues[k] for k in e["segment_ids"])
            require(bounds == (cue["start_ms"], cue["end_ms"]))
            require(e["raw_text"] == cue["text"] and not e["dynamic"])
            require(
                e["frame_ids"]
                == [k for k in order if contracts.contains(e, frames[k]["time_ms"])]
            )
            segments.append(cue["id"])
        elif e["origin"] == "ocr":
            used.update(ids)
            evidence = [candidates[k] for k in ids]
            require(e["raw_text"] == "\n".join(c["raw_text"] for c in evidence))
            require(all(set(c["frame_ids"]) & set(e["frame_ids"]) for c in evidence))
            require(e["dynamic"] or not any(c["dynamic"] for c in evidence))
            if e["placement"] == "overlay":
                require(
                    all(
                        c["start_ms"] <= bounds[0] and bounds[1] <= c["end_ms"]
                        for c in evidence
                    )
                )
        else:
            require(e["raw_text"] is None)
            if any(f["selection"] == "review" for f in refs) or not contracts.evidence(
                e, notes
            ):
                require(
                    e["placement"] == "panel_only" and bounds == observed(refs),
                    8,
                    "unverified_time",
                )
        if e["disposition"] == "translated":
            numbers = [
                re.findall(r"[-+]?\d[\d,.]*%?", e[k]) for k in ("source", "translation")
            ]
            if numbers[0] != numbers[1]:
                warnings.append("numeric_check:" + e["id"])
    require(
        not used & excluded and used | excluded == candidates.keys(),
        8,
        "candidate_coverage",
    )
    require(sorted(segments) == sorted(cues), 8, "speech_coverage")
    if data["elements"] and not counts["translated"]:
        warnings.append("no_translations_check_reasons")
    return dict(
        frames=len(order),
        visual=len(data["elements"]) - counts["speech"],
        speech=counts["speech"],
        excluded=len(excluded),
        warnings=warnings,
        **{
            k: counts[k]
            for k in (
                "translated",
                "preserved",
                "needs_review",
                "panel_only",
                "dynamic",
            )
        },
    )


def audit(work, target, render=False, limit=SIZE_LIMIT):
    with locked(work) as root:
        m = manifest.load(root)
        path = safe(root, "bundle.json")
        data = contracts.read(path)
        bundle_hash = sha(path)
        vision = manifest.verify_bundle(root, m, data)
        report = check_coverage(
            data, vision, manifest.current(root, m, "transcribe"), target
        )
        estimate = sum(
            4 * ((safe(root, f["path"]).stat().st_size + 2) // 3)
            for f in data["frames"]
        )
        report["image_base64_bytes"] = estimate
    if render:
        cmd = [
            sys.executable,
            "-m",
            "src.media_cli",
            "render",
            "-w",
            str(root),
            "--bundle",
            "bundle.json",
            "--format",
            "html",
            "--offline",
            "--json",
        ]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode:
            sys.stderr.buffer.write(result.stderr)
            raise SystemExit(result.returncode)
        response = contracts.loads(result.stdout)
        require(
            response["ok"]
            and response["status"] == "succeeded"
            and response["bundle_sha256"] == bundle_hash
            and response["review_digest"]
            and response["confirmation_token"]
            and response["artifacts"] == ["index.html"],
            9,
            "preview_changed",
        )
        report["render"] = response
        report["html_bytes"] = safe(root, "index.html").stat().st_size
    if report.get("html_bytes", estimate) > limit:
        report["warnings"].append("large_html_all_frames_embedded")
    return report


def run_cli(action):
    try:
        print(json.dumps(action(), ensure_ascii=False, allow_nan=False))
    except MediaError as exc:
        sys.exit(f"{exc.code}: {exc.message}")
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError):
        sys.exit("Invalid input or inaccessible file. Check the review and workspace.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-w", "--workspace", required=True, type=Path)
    parser.add_argument("--target", default="zh-CN")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--warn-bytes", type=int, default=SIZE_LIMIT)
    args = parser.parse_args()
    run_cli(lambda: audit(args.workspace, args.target, args.render, args.warn_bytes))
