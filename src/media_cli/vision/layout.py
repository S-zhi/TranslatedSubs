"""Constrained block grouping in display pixels, with table-first assignment."""

import math
import re
from statistics import median

from .colors import distance


def union(boxes):
    x, y, w, h = zip(*boxes)
    return [
        min(x),
        min(y),
        max(a + b for a, b in zip(x, w)) - min(x),
        max(a + b for a, b in zip(y, h)) - min(y),
    ]


def iou(a, b):
    x, y, w, h = a
    X, Y, W, H = b
    area = max(0, min(x + w, X + W) - max(x, X)) * max(0, min(y + h, Y + H) - max(y, Y))
    return area / (w * h + W * H - area)


def tables(items):
    labels = [r for r in items if re.fullmatch(r"[A-Za-z]{3}\s*\d{1,2}", r["raw_text"])]
    cols = []
    for label in sorted(labels, key=lambda r: r["rect"][0]):
        x, y, w, h = label["rect"]
        if not cols or x - cols[-1][0]["rect"][0] > 0.75 * h:
            cols.append([])
        cols[-1].append(label)
    cols = [c for c in cols if len(c) >= 3]
    for col, rows in enumerate(cols):
        left = rows[0]["rect"][0]
        right = cols[col + 1][0]["rect"][0] if col + 1 < len(cols) else math.inf
        pool = [r for r in items if left <= r["rect"][0] < right]
        values = [r for r in pool if re.fullmatch(r"\d+(?:\.\d+)?\s*%", r["raw_text"])]
        if len(values) < 2:
            continue
        edge = median(x + w for x, y, w, h in (r["rect"] for r in values))
        template = median(r["rect"][2] for r in values)
        for num, label in enumerate(sorted(rows, key=lambda r: r["rect"][1])):
            x, y, w, h = label["rect"]
            line = [
                r
                for r in pool
                if r["rect"][0] > x
                and abs(r["rect"][1] + r["rect"][3] / 2 - y - h / 2) <= 0.45 * h
            ]
            matches = [
                r
                for r in line
                if r in values and abs(sum(r["rect"][::2]) - edge) <= 0.75 * h
            ]
            value = matches if len(matches) == 1 else []
            texts = sorted(
                [r for r in line if r not in values], key=lambda r: r["rect"][0]
            )
            for r in value + texts:
                pool.remove(r)
            table = dict(
                table_id="table_1",
                column_index=col,
                row_index=num,
                label_box_ids=[label["id"]],
                text_box_ids=[r["id"] for r in texts],
                value_box_ids=[r["id"] for r in value],
                value_text=value[0]["raw_text"] if value else None,
                value_bbox=value[0]["bbox"]
                if value
                else [
                    100 * (edge - template) / label["width"],
                    label["bbox"][1],
                    100 * template / label["width"],
                    label["bbox"][3],
                ],
            )
            yield [label, *texts, *value], "table_row", table


def compatible(a, b, vertical):
    x, y, w, h = a["rect"]
    X, Y, W, H = b["rect"]
    scale = (h + H) / 2
    known = a["color"] and b["color"]
    if known and distance(a["color"], b["color"]) > 18:
        return False
    # A moving placard can straddle the edge of a motion tile. Keep the
    # entire sign dynamic, but never combine a ticker or counter with static text.
    motion_pair = {a["kind"], b["kind"]}
    if len(motion_pair) > 1 and (not vertical or motion_pair != {None, "animation"}):
        return False
    if max(h, H) > 1.6 * min(h, H):
        return False
    if abs(a["angle"] - b["angle"]) > (12 if vertical else 10):
        return False
    if vertical:
        # A wide explanatory line and a small nearby label are distinct blocks.
        if max(w, W) > 9 * scale and max(w, W) > 1.8 * min(w, W):
            return False
        if min(h, H) < 0.8 * max(h, H) and max(w, W) > 9 * scale:
            return False
        overlap = (min(x + w, X + W) - max(x, X)) / min(w, W)
        return (
            -0.3 * scale <= Y - y - h <= (0.8 if known else 0.35) * scale
            and (overlap >= 0.5 or abs(x + w / 2 - X - W / 2) <= 0.75 * scale)
            and (
                abs(x + w / 2 - X - W / 2) <= 1.5 * scale
                or max(w, W) < 1.25 * min(w, W)
            )
        )
    return (min(y + h, Y + H) - max(y, Y)) >= 0.6 * min(
        h, H
    ) and -0.15 * scale <= X - x - w <= (1.5 if known else 0.5) * scale


def separate_lines(a, b, items):
    """Avoid joining options, code, or rows of a regularly spaced UI list."""
    if any(
        re.match(r"^(?:-+|\[?--|usage:|options:|[$>])", row["raw_text"], re.I)
        for row in (a, b)
    ):
        return True
    x, y, w, h = a["rect"]
    X, Y, W, H = b["rect"]
    if abs(x - X) > 0.75 * h:
        return False
    return any(
        abs(other["rect"][0] - x) <= 0.75 * h
        and abs(other["rect"][3] - h) < 0.35 * h
        and min(abs(other["rect"][1] - target) for target in (2 * y - Y, 2 * Y - y))
        < 0.35 * h
        for other in items
        if other is not a and other is not b
    )


def divider(a, b, rgb, width, vertical):
    """Look for a continuous edge in the gap, perpendicular to reading order."""
    if not rgb:
        return False
    x, y, w, h = a["rect"]
    X, Y, W, H = b["rect"]
    if vertical:
        lo, hi = int(y + h), int(Y)
        start, stop = int(max(x, X)), int(min(x + w, X + W))
    else:
        lo, hi = int(x + w), int(X)
        start, stop = int(max(y, Y)), int(min(y + h, Y + H))
    if stop - start < 4:
        return False
    stride = width * 3 if vertical else 3
    # Ignore antialiased glyph edges at the rounded OCR bounds.
    margin = max(2, round(min(h, H) * 0.06))
    for line in range(lo + margin, hi - margin):
        points = range(start, stop, max(1, (stop - start) // 20))
        edges = 0
        for point in points:
            i = (line * width + point if vertical else point * width + line) * 3
            if math.dist(rgb[i : i + 3], rgb[i - stride : i - stride + 3]) > 60:
                edges += 1
        if edges >= len(points) * 0.8:
            return True
    return False


def group(raw, width, height, colors=None, kinds=None, rgb=None):
    items = []
    for r in sorted(raw, key=lambda r: (-r["confidence"], r["id"])):
        if any(
            r["raw_text"] == a["raw_text"] and iou(r["bbox"], a["bbox"]) > 0.8
            for a in items
        ):
            continue
        rect = [c * s / 100 for c, s in zip(r["bbox"], (width, height, width, height))]
        (x, y), (u, v) = r["quad"][:2]
        angle = math.degrees(math.atan2((v - y) * height, (u - x) * width))
        items.append(
            dict(
                r,
                rect=rect,
                width=width,
                angle=angle,
                color=(colors or {}).get(r["id"]),
                kind=(kinds or {}).get(r["id"]),
            )
        )
    used = set()
    for rows, layout, table in tables(items):
        used.update(r["id"] for r in rows)
        yield rows, layout, table
    rest = sorted(
        [r for r in items if r["id"] not in used],
        key=lambda r: (r["rect"][1], r["rect"][0]),
    )
    blocks = []
    while rest:
        a = rest.pop(0)
        choices = [
            r
            for r in rest
            if compatible(a, r, True)
            and not separate_lines(a, r, items)
            and not divider(a, r, rgb, width, True)
        ]
        if choices:
            b = min(choices, key=lambda r: r["rect"][1])
            rest.remove(b)
            blocks.append(([a, b], "multiline", None))
        else:
            blocks.append(([a], "single", None))
    singles = [g[0][0] for g in blocks if g[1] == "single"]
    for rows, kind, table in blocks:
        if kind != "multiline":
            continue
        x, y, w, h = union(r["rect"] for r in rows)
        for r in list(singles):
            X, Y, W, H = r["rect"]
            if (
                max(h, H) <= 1.5 * min(h, H)
                and min(y + h, Y + H) - max(y, Y) >= 0.7 * min(h, H)
                and 0 <= x - X - W <= 1.2 * median(b["rect"][3] for b in rows)
                and not divider(r, rows[0], rgb, width, False)
                and len(r["raw_text"]) <= 14
                and r["kind"] == rows[0]["kind"]
                and (
                    not r["color"]
                    or not rows[0]["color"]
                    or distance(r["color"], rows[0]["color"]) <= 18
                )
            ):
                singles.remove(r)
                rows = [r, *rows]
                kind = "banner"
                break
        yield rows, kind, None
    singles.sort(key=lambda r: r["rect"][0])
    while singles:
        rows = [singles.pop(0)]
        for r in list(singles):
            if (
                compatible(rows[-1], r, False)
                and compatible_height(rows[0], r)
                and not divider(rows[-1], r, rgb, width, False)
            ):
                rows.append(r)
                singles.remove(r)
        yield rows, "line" if len(rows) > 1 else "single", None


def compatible_height(a, b):
    y, h = a["rect"][1::2]
    Y, H = b["rect"][1::2]
    return min(y + h, Y + H) - max(y, Y) >= 0.6 * min(h, H)
