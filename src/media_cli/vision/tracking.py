import re
import unicodedata
from difflib import SequenceMatcher

from ..contracts import contains
from ..fetch import run
from ..fingerprints import digest
from . import colors, layout, motion, ocr


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def match(a, b):
    if a["scene_id"] != b["scene_id"] or a["dynamic_kind"] != b["dynamic_kind"]:
        return 0
    if a["end_ms"] < b["start_ms"]:
        return 0
    x, y, w, h = a["bbox"]
    X, Y, W, H = b["bbox"]
    if abs(W / w - 1) > 0.2 or abs(H / h - 1) > 0.2:
        return 0
    overlap = layout.iou(a["bbox"], b["bbox"])
    if (
        overlap < 0.65
        and max(abs(x + w / 2 - X - W / 2), abs(y + h / 2 - Y - H / 2)) > 1
    ):
        return 0
    left, right = normalize(a["raw_text"]), normalize(b["raw_text"])
    if min(len(left), len(right)) <= 4 and left != right:
        return 0
    if re.findall(r"[\d.,%$€£]+", left) != re.findall(r"[\d.,%$€£]+", right):
        return 0
    ratio = SequenceMatcher(None, left, right).ratio()
    return ratio + overlap if ratio >= 0.9 else 0


def span(scene, t, box, samples, step):
    cells = motion.cells(box)
    start, end = scene["start_ms"], scene["end_ms"]
    for stamp, mask, *_ in samples:
        if not start < stamp < end or len(mask & cells) < 0.2 * len(cells):
            continue
        if stamp <= t:
            start = stamp
        else:
            end = max(t + 1, stamp - step)
            break
    return start, end


def candidate(d, frame, scene, rows, kind, table, samples, step):
    text = " ".join(r["raw_text"].strip() for r in rows)
    ids = [r["id"] for r in rows]
    weights = [max(1, len("".join(r["raw_text"].split()))) for r in rows]
    confidence = sum(r["confidence"] * n for r, n in zip(rows, weights)) / sum(weights)
    bbox = layout.union(r["bbox"] for r in rows)
    time = frame["time_ms"]
    start, end = span(scene, time, bbox, samples, step)
    dynamic = next((r["kind"] for r in rows if r.get("kind")), "none")
    color = [r["color"] for r in rows if r["color"]]
    flags = []
    if any(r["low_confidence"] for r in rows):
        flags.append("low_confidence")
    if re.search(r"\d|[%$€£]|\b[A-Z]{2,5}\b", text):
        flags.append("numeric_check")
    if table and not table["value_text"]:
        flags.append("missing_value")
    if not color:
        flags.append("background_uncertain")
    if frame["selection"] == "review" or end - start < step * 2:
        flags.append("motion_uncertain")
    if kind == "single" and len(text) <= 5:
        flags.append("possible_missing_text")
    key = digest(
        [
            d["media_sha256"],
            scene["start_ms"],
            start,
            [round(v, 3) for v in bbox],
            normalize(text),
        ]
    )
    obs = dict(
        frame_id=frame["id"],
        bbox=bbox,
        raw_box_ids=ids,
        raw_text=text,
        confidence=confidence,
    )
    return dict(
        id="c_" + key[:20],
        scene_id=scene["id"],
        frame_ids=[frame["id"]],
        raw_box_ids=ids.copy(),
        raw_text=text,
        confidence=confidence,
        min_confidence=min(r["confidence"] for r in rows),
        bbox=bbox,
        start_ms=start,
        end_ms=end,
        layout=kind,
        dynamic=dynamic != "none",
        dynamic_kind=dynamic,
        background_color="#%02X%02X%02X" % colors.typical(color) if color else None,
        background_confidence=min(r["color_score"] for r in rows),
        observations=[obs],
        table=table,
        review_flags=flags,
    )


def retry(a, tmp, frame, raw, bbox, missing):
    width, height = frame["width"], frame["height"]
    x, y, w, h = [
        round(v * s / 100) for v, s in zip(bbox, (width, height, width, height))
    ]
    left, top = max(0, int(x - w * 0.15)), max(0, int(y - h * 0.15))
    w = min(width - left, int(w * 1.3)) // 2 * 2
    h = min(height - top, int(h * 1.3)) // 2 * 2
    if min(w, h) < 2:
        return []
    for extra in ("", ",eq=contrast=1.4"):
        crop = tmp / "retry.png"
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                tmp / frame["path"],
                "-vf",
                f"crop={w}:{h}:{left}:{top},scale=iw*2:ih*2" + extra,
                crop,
            ],
            "frame_extract_failed",
        )
        before = len(raw)
        ocr.recognize(a, crop, frame, raw, (left, top, w, h, 2))
        found = [
            r
            for r in raw[before:]
            if not missing or re.fullmatch(r"\d+%", r["raw_text"])
        ]
        if found:
            return found
    return []


def process(a, tmp, d, samples):
    raw = d["raw_boxes"]
    tracks = d["candidates"]
    swatches = {}
    scenes = {s["id"]: s for s in d["scenes"]}
    for f in d["frames"]:
        start = len(raw)
        path = tmp / f["path"]
        ocr.primary(a, path, f, raw)
        rgb = run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                path,
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        w, h = f["width"], f["height"]
        palette = {}
        scores = {}
        kinds = {}
        active = sorted(
            [r for r in d["dynamic_regions"] if contains(r, f["time_ms"])],
            key=lambda r: r["kind"] == "animation",
        )
        for r in raw[start:]:
            key = r["id"]
            palette[key], scores[key] = colors.estimate(rgb, w, h, r["bbox"])
            cells = motion.cells(r["bbox"])
            for region in active:
                if len(cells & motion.cells(region["bbox"])) >= len(cells) * 0.5:
                    kinds[key] = region["kind"]
                    break
        matched = set()
        for rows, kind, table in layout.group(raw[start:], w, h, palette, kinds, rgb):
            for r in rows:
                r["color_score"] = scores[r["id"]]
            missing = table and not table["value_text"]
            conflict = False
            if missing or (
                kind == "single"
                and (rows[0]["low_confidence"] or len(rows[0]["raw_text"]) <= 4)
            ):
                box = table["value_bbox"] if missing else rows[0]["bbox"]
                more = retry(a, tmp, f, raw, box, missing)
                if (
                    missing
                    and len(more) == 1
                    and layout.iou(more[0]["bbox"], box) > 0.15
                    and abs(
                        more[0]["bbox"][1]
                        + more[0]["bbox"][3] / 2
                        - box[1]
                        - box[3] / 2
                    )
                    <= 0.45 * box[3]
                ):
                    v = more[0]
                    table.update(
                        value_box_ids=[v["id"]],
                        value_text=v["raw_text"],
                        value_bbox=v["bbox"],
                    )
                    rows.append(dict(v, color=None, color_score=0))
                else:
                    conflict = any(v["raw_text"] != rows[0]["raw_text"] for v in more)
            item = candidate(
                d,
                f,
                scenes[f["scene_id"]],
                rows,
                kind,
                table,
                samples,
                round(1000 / a.analysis_fps),
            )
            if conflict:
                item["review_flags"].append("ambiguous_merge")
            options = [
                (match(t, item), j) for j, t in enumerate(tracks) if j not in matched
            ]
            score, j = max(options, default=(0, 0))
            if score:
                track = tracks[j]
                track["end_ms"] = max(track["end_ms"], item["end_ms"])
                for k in ("observations", "frame_ids", "raw_box_ids"):
                    track[k].extend(item[k])
                track["review_flags"] = sorted(
                    set(track["review_flags"] + item["review_flags"])
                )
            else:
                j = len(tracks)
                tracks.append(item)
            matched.add(j)
            if item["background_color"]:
                swatches.setdefault(j, []).append(
                    bytes.fromhex(item["background_color"][1:])
                )
                tracks[j]["background_color"] = "#%02X%02X%02X" % colors.typical(
                    swatches[j]
                )
