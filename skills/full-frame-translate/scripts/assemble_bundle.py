"""Capture inputs before review, then validate and atomically publish that review."""

import argparse
from pathlib import Path

from check_coverage import PRODUCER, check_coverage, observed, run_cli
from src.media_cli import contracts
from src.media_cli.errors import require
from src.media_cli.fingerprints import digest
from src.media_cli.workspace import begin_bundle, publish_bundle, safe

FIELDS = set(
    "key type candidate_ids segment_ids frame_ids source translation disposition reason bbox dynamic_kind background_color placement positions start_ms end_ms timing_evidence".split()
)
REVIEW_FIELDS = set(
    "titles visual_checked face_checked elements excluded_candidates protected_regions notes".split()
)


def inputs(work, expected):
    require(
        expected["vision"] and expected["transcribe"], 3, "run_vision_and_transcribe"
    )
    media = contracts.read(safe(work, "media.json"))
    require(media["has_video"], 3, "no_video_stream")
    video = {
        k: media[k]
        for k in ("media_sha256", "path", "width", "height", "duration_ms", "has_audio")
    }
    vision = contracts.validate(
        "vision_candidates", contracts.read(safe(work, "vision_candidates.json"))
    )
    speech = contracts.validate(
        "transcript", contracts.read(safe(work, "transcript.json"))
    )
    return video, vision, speech


def make_element(item, media_hash, frames, cues, candidates, notes):
    require(
        isinstance(item, dict) and item.keys() <= FIELDS, 8, "unknown_element_field"
    )
    ids = item.get("candidate_ids", [])
    segments = item.get("segment_ids", [])
    require(isinstance(ids, list) and isinstance(segments, list))
    kind = item.get("dynamic_kind", "none")
    placement = item.get("placement", "overlay")
    if item["disposition"] == "needs_review":
        placement = "panel_only"
    if segments:
        require(len(segments) == 1 and not ids and not item.get("frame_ids"))
        cue = cues[segments[0]]
        origin, scene, raw = "asr", None, cue["text"]
        start, end = cue["start_ms"], cue["end_ms"]
        refs = [k for k, f in frames.items() if contracts.contains(cue, f["time_ms"])]
        identity = segments
        box = item.get("bbox", [10, 78, 80, 16])
    else:
        refs = item["frame_ids"]
        require(isinstance(refs, list) and refs)
        seen = [frames[k] for k in refs]
        scene = seen[0]["scene_id"]
        box = item["bbox"]
        key = item.get("key")
        if key is not None:
            contracts.structural(contracts.schema("common")["$defs"]["id"], key)
        identity = [sorted(ids), key]
        if ids:
            origin = "ocr"
            evidence = [candidates[k] for k in ids]
            raw = "\n".join(c["raw_text"] for c in evidence)
            start = item.get("start_ms", max(c["start_ms"] for c in evidence))
            end = item.get("end_ms", min(c["end_ms"] for c in evidence))
            if placement == "panel_only" and "start_ms" not in item:
                start, end = observed(seen)
        else:
            require(key, 8, "visual_key_required")
            origin, raw = "visual", None
            proof = item.get("timing_evidence")
            if (
                isinstance(proof, str)
                and proof.strip()
                and placement == "overlay"
                and not any(f["selection"] == "review" for f in seen)
                and "start_ms" in item
                and "end_ms" in item
            ):
                start, end = item["start_ms"], item["end_ms"]
            else:
                placement = "panel_only"
                start, end = observed(seen)
    eid = "e_" + digest([media_hash, scene, origin, identity])[:20]
    if origin == "visual":
        if placement == "overlay":
            notes.append(f"time:{eid}:{start}-{end}:{proof}")
        else:
            notes.append(f"{eid} 仅按观测帧展示，未授权稳定时间覆盖")
    return dict(
        id=eid,
        type=item["type"],
        origin=origin,
        candidate_ids=ids,
        segment_ids=segments,
        frame_ids=refs,
        scene_id=scene,
        raw_text=raw,
        source=item["source"],
        translation=item["translation"],
        disposition=item["disposition"],
        reason=item.get("reason"),
        start_ms=start,
        end_ms=end,
        bbox=box,
        dynamic=kind != "none",
        dynamic_kind=kind,
        background_color=item.get("background_color"),
        placement=placement,
        positions=item.get("positions", []),
    )


def assemble(expected, video, vision, speech, review, target="zh-CN", title="画面核对"):
    require(
        isinstance(review, dict) and review.keys() == REVIEW_FIELDS,
        8,
        "invalid_review_fields",
    )
    require(review["visual_checked"] is True, 8, "visual_review_required")
    notes = review["notes"]
    require(
        isinstance(notes, list)
        and all(
            isinstance(n, str) and not n.startswith(("time:", "excluded:"))
            for n in notes
        )
    )
    notes = notes.copy()
    for key, reason in sorted(review["excluded_candidates"].items()):
        require(isinstance(reason, str) and reason.strip())
        notes.append(f"excluded:{key}:{reason}")
    frames = contracts.index(
        sorted(vision["frames"], key=lambda f: (f["time_ms"], f["id"]))
    )
    require(
        frames.keys() == review["titles"].keys()
        and all(t.strip() for t in review["titles"].values()),
        8,
        "check_all_frames",
    )
    cues = contracts.index(speech["segments"])
    candidates = contracts.index(vision["candidates"])
    elements = [
        make_element(item, expected["media"], frames, cues, candidates, notes)
        for item in review["elements"]
    ]
    output = []
    for key, frame in frames.items():
        fields = {k: frame[k] for k in ("id", "scene_id", "time_ms", "path", "sha256")}
        output.append(
            dict(
                **fields,
                title=review["titles"][key],
                element_ids=[e["id"] for e in elements if key in e["frame_ids"]],
            )
        )
    data = dict(
        schema_version="1.0",
        producer=PRODUCER,
        source_language=speech["language"],
        target_language=target,
        video=dict(video, title=title),
        inputs=dict(
            transcript_sha256=expected["transcribe"],
            vision_candidates_sha256=expected["vision"],
        ),
        frames=output,
        elements=elements,
        protected_regions=vision["protected_regions"] + review["protected_regions"],
        review=dict(
            visual_checked=True, face_checked=review["face_checked"], notes=notes
        ),
    )
    check_coverage(data, vision, speech, target)
    return data


def publish(work, expected, review, target="zh-CN", title="画面核对"):
    require(expected == begin_bundle(work), 3, "upstream_stale")
    data = assemble(expected, *inputs(work, expected), review, target, title)
    publish_bundle(work, expected, data)
    return dict(bundle="bundle.json", elements=len(data["elements"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-w", "--workspace", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--begin", action="store_true")
    mode.add_argument("--snapshot", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--target", default="zh-CN")
    parser.add_argument("--title", default="画面核对")
    args = parser.parse_args()
    if args.begin:
        run_cli(lambda: begin_bundle(args.workspace))
    elif args.review:
        run_cli(
            lambda: publish(
                args.workspace,
                contracts.read(args.snapshot),
                contracts.read(args.review),
                args.target,
                args.title,
            )
        )
    else:
        parser.error("Supply --review with --snapshot")
