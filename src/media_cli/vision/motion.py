"""Local motion masks on a 32 × 18 grid. No OCR or array dependency."""

import subprocess
from collections import Counter
from math import ceil
from statistics import median

from ..errors import require


def changes(previous, current, width, height):
    try:
        import numpy as np
    except ImportError:
        mask = set()
        for tile in range(576):
            x, y = tile % 32 * width // 32, tile // 32 * height // 18
            values = [
                abs(previous[j * width + i] - current[j * width + i])
                for j in range(y, (tile // 32 + 1) * height // 18, 2)
                for i in range(x, x + width // 32, 2)
            ]
            if sum(values) >= 8 * len(values) or sum(
                v >= 18 for v in values
            ) >= 0.12 * len(values):
                mask.add(tile)
        return mask
    diff = np.abs(
        np.frombuffer(current, "u1").astype("i2") - np.frombuffer(previous, "u1")
    )
    tiles = diff.reshape(18, height // 18, 32, width // 32)
    return set(
        map(
            int,
            np.flatnonzero(
                (tiles.mean((1, 3)) >= 8) | ((tiles >= 18).mean((1, 3)) >= 0.12)
            ),
        )
    )


def direction(prev, frame, width, height, row):
    y = (row * 2 + 1) * height // 36
    a = prev[y * width : (y + 1) * width]
    b = frame[y * width : (y + 1) * width]

    def score(dx):
        return sum(abs(a[x] - b[x + dx]) for x in range(40, width - 40, 5))

    dx = min(range(-38, 39), key=score)
    return (1 if dx > 0 else -1) if dx and score(dx) < 0.8 * score(0) else 0


def analyze(a):
    width = 640
    height = max(18, round(width * a.media["height"] / a.media["width"] / 18) * 18)
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        a.source,
        "-an",
        "-vf",
        f"fps={a.analysis_fps}:start_time=0,scale={width}:{height},format=gray",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    samples = []
    previous = None
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        try:
            while True:
                frame = proc.stdout.read(width * height)
                if not frame:
                    break
                require(len(frame) == width * height, 6, "frame_extract_failed")
                mask = changes(previous, frame, width, height) if previous else set()
                shifts = {}
                if 0 < len(mask) < 0.82 * 576:
                    for row, n in Counter(t // 32 for t in mask).items():
                        if n >= 13 and (row >= 14 or n >= 20):
                            shifts[row] = direction(previous, frame, width, height, row)
                    if sum(v != 0 for v in shifts.values()) > 9:
                        shifts.clear()
                sharpness = sum(
                    abs(frame[j] - frame[j - 1]) for j in range(1, len(frame), 97)
                )
                samples.append(
                    (
                        round(len(samples) * 1000 / a.analysis_fps),
                        mask,
                        sharpness,
                        shifts,
                    )
                )
                previous = frame
            require(proc.wait() == 0, 6, "frame_extract_failed")
        finally:
            if proc.poll() is None:
                proc.kill()
    return samples


def cells(bbox):
    x, y, w, h = bbox
    return {
        j * 32 + i
        for j in range(int(y * 0.18), min(18, ceil((y + h) * 0.18)))
        for i in range(int(x * 0.32), min(32, ceil((x + w) * 0.32)))
    }


def components(mask):
    pending = set(mask)
    while pending:
        group = {pending.pop()}
        stack = list(group)
        while stack:
            t = stack.pop()
            for n in (t - 32, t + 32, t - 1, t + 1):
                if n in pending and abs(t % 32 - n % 32) <= 1:
                    pending.remove(n)
                    stack.append(n)
                    group.add(n)
        yield group


def bounds(group):
    xs = [t % 32 for t in group]
    ys = [t // 32 for t in group]
    return [
        min(xs) * 100 / 32,
        min(ys) * 100 / 18,
        (max(xs) + 1 - min(xs)) * 100 / 32,
        (max(ys) + 1 - min(ys)) * 100 / 18,
    ]


def regions(samples, scene, step):
    tracks = []
    for j in range(3, len(samples)):
        window = samples[j - 2 : j + 1]
        if any(len(s[1]) >= 0.82 * 576 for s in window):
            continue
        active = set.intersection(*(s[1] for s in window))
        # Join separated scrolling glyphs only when their row translates consistently.
        bands = []
        for row, direction_sign in window[0][3].items():
            if direction_sign and all(s[3].get(row) == direction_sign for s in window):
                moving = [t for t in active if t // 32 == row]
                if len(moving) >= 13:
                    bands.append(set(range(min(moving), max(moving) + 1)))
                    active.difference_update(moving)
        for group in [*bands, *components(active)]:
            x, y, w, h = bounds(group)
            shift = [s[3].get(t // 32, 0) for s in window for t in group]
            ticker = w >= 40 and h <= 23 and abs(sum(shift)) >= len(shift) * 0.4
            # A compact patch with repeat changes and a stationary surround.
            counter = (
                w <= 40
                and h <= 23
                and y < 90
                and len(group) >= 2
                and (
                    median(len(s[1]) for s in window) < 80
                    or (y > 65 and h > 6 and w >= 9)
                )
            )
            kind = "ticker" if ticker else "counter" if counter else "animation"
            end = min(scene["end_ms"], samples[j][0] + step)
            old = next(
                (
                    r
                    for r in reversed(tracks)
                    if r["kind"] == kind
                    and r["end_ms"] >= samples[j][0] - 1
                    and r["mask"] & group
                ),
                None,
            )
            if old:
                old["mask"] |= group
                old["end_ms"] = end
            else:
                tracks.append(
                    dict(
                        kind=kind,
                        mask=group,
                        start_ms=samples[j - 3][0],
                        end_ms=end,
                        scene_id=scene["id"],
                        confidence=0.8,
                        frame_ids=[],
                    )
                )
    regions = []
    for r in tracks:
        mask = r.pop("mask")
        x, y, w, h = bounds(mask)
        if (
            r["kind"] == "animation"
            and w * h > 1000
            and len(mask) < 0.85 * w * h * 576 / 10000
        ):
            # Preserve holes around stationary title bars inside irregular motion.
            for row in sorted({t // 32 for t in mask}):
                for run in components({t for t in mask if t // 32 == row}):
                    regions.append(dict(r, bbox=bounds(run), frame_ids=[]))
        else:
            regions.append(dict(r, bbox=[x, y, w, h]))
    return regions
