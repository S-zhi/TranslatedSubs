from collections import Counter
from functools import lru_cache
from math import dist
from statistics import median


@lru_cache(8192)
def lab(rgb):
    r, g, b = [
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        for v in (c / 255 for c in rgb)
    ]
    xyz = [
        (0.412456 * r + 0.357576 * g + 0.180438 * b) / 0.95047,
        0.212673 * r + 0.715152 * g + 0.072175 * b,
        (0.019334 * r + 0.119192 * g + 0.950304 * b) / 1.08883,
    ]
    x, y, z = [v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in xyz]
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def distance(a, b):
    return dist(lab(a), lab(b))


def typical(colors):
    return tuple(round(median(c)) for c in zip(*colors))


def estimate(rgb, width, height, box):
    x, y, w, h = [
        round(v * s / 100) for v, s in zip(box, (width, height, width, height))
    ]
    pad = min(12, max(2, round(h * 0.12)))
    inside, outer = [], []
    step = max(1, round((w * h / 1600) ** 0.5))
    for j in range(max(0, y - pad), min(height - 1, y + h + pad), step):
        for i in range(max(0, x - pad), min(width - 1, x + w + pad), step):
            p = (j * width + i) * 3
            color = tuple(rgb[p : p + 3])
            if any(dist(color, rgb[q : q + 3]) > 42 for q in (p + 3, p + width * 3)):
                continue
            (inside if x <= i < x + w and y <= j < y + h else outer).append(color)
    if len(inside) < 6:
        return None, 0.0
    buckets = Counter(tuple(v // 16 for v in c) for c in inside)
    centers = [tuple(v * 16 + 8 for v in key) for key, _ in buckets.most_common(5)]
    cluster = max(
        ([c for c in inside if distance(c, center) <= 18] for center in centers),
        key=len,
    )
    if not cluster:
        return None, 0.0
    center = typical(cluster)
    compatible = [c for c in outer if distance(c, center) <= 20]
    confidence = (2 * len(cluster) + len(compatible)) / (
        2 * len(inside) + len(compatible)
    )
    return (typical(cluster * 2 + compatible) if confidence >= 0.6 else None), round(
        confidence, 4
    )
