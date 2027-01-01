import bisect
import re
from collections import Counter
from math import ceil

from ..errors import require
from ..fetch import run
from ..fingerprints import sha
from . import motion


def timeline(a):
    raw = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "V:0",
            "-show_entries",
            "frame=best_effort_timestamp_time",
            "-of",
            "csv=p=0",
            a.source,
        ]
    )
    times = sorted(
        float(m) * 1000 - a.media["start_ms"]
        for m in re.findall(rb"(?m)^(-?\d+\.\d+)", raw)
    )
    require(times, 6, "frame_extract_failed")
    return [max(0, t) for t in times if round(t) < a.media["duration_ms"]]


def cuts(a):
    raw = run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            a.source,
            "-an",
            "-vf",
            f"scale=640:-2,scdet=threshold={a.scene_threshold}:sc_pass=1,metadata=mode=print:file=-",
            "-f",
            "null",
            "-",
        ]
    )
    peaks = []
    for block in raw.split(b"frame:")[1:]:
        score = re.search(rb"scd.score=([\d.]+)", block)
        pts = re.search(rb"pts_time:([\d.]+)", block)
        if not score or not pts:
            continue
        t = round(float(pts[1]) * 1000)
        if not 0 < t < a.media["duration_ms"]:
            continue
        strength = float(score[1])
        if peaks and t - peaks[-1][0] < 200:
            if strength > peaks[-1][1]:
                peaks[-1] = (t, strength)
        else:
            peaks.append((t, strength))
    return dict.fromkeys((t for t, _ in peaks), "cut")


def boundaries(a, samples):
    points = cuts(a)
    # Dissolves can stay below scdet on every individual source frame.
    # Split at the strongest low-rate change in each burst.
    burst = []
    for t, mask, *_ in [*samples, (0, set())]:
        if len(mask) >= 0.82 * 576:
            burst.append((len(mask), t))
        elif burst:
            peak = max(burst)[1]
            if peak and all(abs(peak - p) >= 500 for p in points):
                points[peak] = "fade"
            burst = []
    n = ceil(a.stable_ms * a.analysis_fps / 1000)
    for j, (t, mask, _, _) in enumerate(samples):
        if len(mask) < 12 or j == 0 or j + n >= len(samples):
            continue
        if any(abs(p - t) < max(200, a.stable_ms) for p in points):
            continue
        settled = mask.difference(*(s[1] for s in samples[j + 1 : j + n + 1]))
        if len(settled) >= max(12, 0.75 * len(mask)) and len(samples[j - 1][1]) < 40:
            points[t] = "layout_change"
        elif (
            len(mask) >= 317
            and len(samples[j - 1][1]) >= 317
            and len(samples[j + 1][1]) < 60
        ):
            points[t] = "fade"
    return sorted({0: "start", **points, a.media["duration_ms"]: "end"}.items())


def choose(a, scene, samples, regions, pts):
    start, end = scene["start_ms"], scene["end_ms"]
    guard = a.cut_guard_ms
    lo = start + (guard if start else 0)
    hi = end - (guard if end < a.media["duration_ms"] else 0)
    count = ceil(a.stable_ms * a.analysis_fps / 1000)
    best = max((s[2] for s in samples), default=1) or 1
    options = []
    for j in range(len(samples) - count):
        window = samples[j : j + count + 1]
        if window[0][0] < lo or window[-1][0] >= hi:
            continue
        masks = [s[1] for s in window[1:]]
        if any(len(m) >= 0.80 * 576 for m in masks):
            continue
        heat = Counter(t for mask in masks for t in mask)
        stable = 1 - sum(v > 0.2 * count for v in heat.values()) / 576
        t, _, sharp, _ = window[count // 2]
        if any(
            r["kind"] == "counter"
            and r["start_ms"] <= t < r["end_ms"]
            and r["bbox"][2] >= 6
            and r["end_ms"] < end - 200
            for r in regions
        ):
            continue
        score = (0.5 * stable + 0.3 * sharp / best) / 0.8
        options.append((score, min(t - start, end - t), -t))
    if not options:
        interior = [s for s in samples if lo <= s[0] < hi]
        t = (
            max(
                interior or samples,
                key=lambda s: (-len(s[1]), s[2], -abs(s[0] - (start + end) / 2)),
            )[0]
            if samples
            else (start + end) // 2
        )
        yield min(pts, key=lambda p: abs(p - t)), "review", 0.0
        return
    previous = None
    for edge in range(start, end, a.max_gap_ms):
        chunk = [o for o in options if edge <= -o[2] < edge + a.max_gap_ms]
        if not chunk:
            continue
        score, _, neg = max(chunk)
        if previous is not None and not any(
            s[1] for s in samples if previous < s[0] <= -neg
        ):
            continue
        p = min(pts, key=lambda p: abs(p + neg))
        if previous is None or p - previous >= a.stable_ms:
            yield p, "stable" if previous is None else "coverage", round(score, 5)
            previous = p


def extract(a, tmp, name, pts):
    path = tmp / name
    path.parent.mkdir(exist_ok=True)
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-ss",
            f"{max(0, pts - 0.05) / 1000:.6f}",
            "-i",
            a.source,
            "-frames:v",
            "1",
            "-q:v",
            str(a.frame_quality),
            path,
        ],
        "frame_extract_failed",
    )
    require(path.is_file() and path.stat().st_size, 6, "frame_extract_failed")
    return sha(path)


def sample(a, tmp, d):
    pts = timeline(a)
    samples = motion.analyze(a)
    points = boundaries(a, samples)
    for (start, kind), (end, _) in zip(points, points[1:]):
        times = pts[
            bisect.bisect_left(pts, start - 0.499) : bisect.bisect_left(
                pts, end - 0.499
            )
        ]
        if not times:
            continue
        scene = dict(
            id=f"scene_{len(d['scenes']) + 1:06}",
            start_ms=start,
            end_ms=end,
            boundary=kind,
            frame_ids=[],
        )
        d["scenes"].append(scene)
        local = [s for s in samples if start <= s[0] < end]
        regions = motion.regions(local, scene, round(1000 / a.analysis_fps))
        for r in regions:
            r["id"] = f"d{len(d['dynamic_regions']) + 1:06}"
            d["dynamic_regions"].append(r)
        for p, selection, score in choose(a, scene, local, regions, times):
            key = f"f{len(d['frames']) + 1:06}"
            name = "frames/" + key + ".jpg"
            t = round(p)
            dynamic = []
            for r in regions:
                if r["start_ms"] <= t < r["end_ms"]:
                    r["frame_ids"].append(key)
                    dynamic.append(r["id"])
            if selection == "review":
                d["warnings"].append("motion_uncertain")
            scene["frame_ids"].append(key)
            d["frames"].append(
                dict(
                    id=key,
                    scene_id=scene["id"],
                    time_ms=t,
                    path=name,
                    sha256=extract(a, tmp, name, p),
                    width=a.media["width"],
                    height=a.media["height"],
                    selection=selection,
                    stability_score=score,
                    dynamic_region_ids=dynamic,
                )
            )
    return samples
