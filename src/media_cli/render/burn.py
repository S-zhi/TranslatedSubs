"""Compile one opaque raster per stable event. FFmpeg evaluates half-open times."""

import re
import shutil
from pathlib import Path

from ..errors import MediaError, require
from ..fetch import probe, run
from .layout import plan


def font_path(a):
    if a.font_file:
        return Path(a.font_file).resolve()
    if not any(not p["reason"] for p in plan(a)):
        return None
    if shutil.which("fc-match"):
        path = Path(
            run(
                ["fc-match", "-f", "%{file}", "Noto Sans CJK SC"], "font_missing", 4
            ).decode()
        )
        require(path.is_file(), 4, "font_missing")
        return path
    for path in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(path).is_file():
            return Path(path)
    raise MediaError(4, "font_missing", "Supply --font-file")


def fit(draw, font, text, width, height):
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in re.findall(r"[A-Za-z0-9]+|.", paragraph):
            if line and draw.textlength(line + word, font=font) > width:
                lines.append(line.rstrip())
                line = ""
            line += word
        lines.append(line.rstrip())
    content = "\n".join(lines)
    x, y, r, b = draw.multiline_textbbox((0, 0), content, font=font, align="center")
    if r - x <= width and b - y <= height:
        return content, ((width - r - x) / 2, (height - b - y) / 2)


def raster(a, item, path):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise MediaError(4, "pillow_missing", "Install media-render") from None
    e = item["element"]
    x, y, w, h = [
        round(n * v / 100)
        for n, v in zip(item["area"], [a.media["width"], a.media["height"]] * 2)
    ]
    if min(w, h) < 10:
        return None
    image = Image.new("RGB", (w, h), item["color"])
    draw = ImageDraw.Draw(image)
    text = e["translation"]
    if e["type"] == "speech":
        text = e["source"] + "\n" + text
    best = None
    low, high = 10, h
    while low <= high:
        size = (low + high) // 2
        try:
            font = ImageFont.truetype(str(a.font), size, index=a.font_index)
        except (ValueError, OSError):
            raise MediaError(4, "font_missing") from None
        result = fit(draw, font, text, w - 2, h - 2)
        if result:
            best = font, result
            low = size + 1
        else:
            high = size - 1
    if not best:
        return None
    font, (content, (left, top)) = best
    r, g, b = image.getpixel((0, 0))
    fill = "black" if 0.299 * r + 0.587 * g + 0.114 * b > 145 else "white"
    draw.multiline_text((left + 1, top + 1), content, fill, font, align="center")
    image.save(path)
    return x, y


def encode_video(a, tmp, path):
    start, end = a.start or 0, a.end or a.media["duration_ms"]
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-filter_complex_threads",
        "1",
        "-i",
        a.source,
    ]
    graph = [
        f"[0:V:0]trim=start={start / 1000}:end={end / 1000},setpts=PTS-{start / 1000}/TB,pad=ceil(iw/2)*2:ceil(ih/2)*2[v0]"
    ]
    warnings = []
    count = 0
    for item in plan(a):
        e = item["element"]
        lo, hi = max(start, e["start_ms"]) - start, min(end, e["end_ms"]) - start
        if lo >= hi:
            continue
        if item["reason"]:
            if e["disposition"] == "translated":
                warnings.append("overlay_skipped_" + e["id"])
            continue
        image = tmp / f"layer{count}.png"
        position = raster(a, item, image)
        if position is None:
            warnings.append("insufficient_space_" + e["id"])
            continue
        x, y = position
        cmd.extend(["-i", image])
        graph.append(
            f"[v{count}][{count + 1}:v]overlay={x}:{y}:format=auto:enable='gte(t,{lo / 1000})*lt(t,{hi / 1000})'[v{count + 1}]"
        )
        count += 1
    maps = ["-map", f"[v{count}]"]
    if a.media["has_audio"]:
        graph.append(
            f"[0:a:0]atrim=start={start / 1000}:end={end / 1000},asetpts=PTS-{start / 1000}/TB[a]"
        )
        maps.extend(["-map", "[a]", "-c:a", "aac"])
    cmd.extend(
        [
            "-filter_complex",
            ";".join(graph),
            *maps,
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(a.crf),
            "-movflags",
            "+faststart",
            path,
        ]
    )
    run(cmd, "encode_failed", 10)
    try:
        info = probe(path)
        require(
            info["has_video"]
            and info["has_audio"] == a.media["has_audio"]
            and abs(info["duration_ms"] - (end - start)) <= 100,
            10,
            "output_validation_failed",
        )
        run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", path, "-f", "null", "-"],
            "output_validation_failed",
            10,
        )
    except MediaError:
        raise MediaError(10, "output_validation_failed") from None
    return warnings
