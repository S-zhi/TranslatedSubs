"""Layout for modified v1 templates. Legacy presets stay in ass_utils."""
from __future__ import annotations

import logging
import unicodedata

import regex

from src.core.ass_utils import _escape_ass, _split_bilingual_lines, _style_line, format_ass_timestamp
from src.core.subtitle_style import FONT_FAMILIES

logger = logging.getLogger(__name__)


def ass_color(color):
    rgb = color["rgb"]
    alpha = ((100 - color["opacity"]) * 255 + 50) // 100
    return f"&H{alpha:02X}{rgb[5:7]}{rgb[3:5]}{rgb[1:3]}"


def _wrap(text, capacity):
    """Pre-break by word, then grapheme. Use conservative em advances."""
    lines = []
    for paragraph in text.splitlines():
        line, used = "", 0
        for token in regex.findall(r"[\p{Latin}\d']+|\X", paragraph):
            units = [(g, 1 if unicodedata.east_asian_width(g[0]) in "WF" or g in "MW"
                      else 0.35 if g.isspace() else 0.62) for g in regex.findall(r"\X", token)]
            if line and used + sum(w for _, w in units) > capacity:
                lines.append(line.rstrip())
                line, used = "", 0
            for glyph, width in units:
                if line and used + width > capacity:
                    lines.append(line.rstrip())
                    line, used = "", 0
                if line or not glyph.isspace():
                    line += glyph
                    used += width
        if line:
            lines.append(line.rstrip())
    return lines


def render(header, subtitles, snapshot, font_id, width, height, bilingual, coverage):
    style = snapshot["selection"]["style"]
    base, initial = snapshot["metrics"], snapshot["template"]
    scale = min(width, height) / 720
    margin = round(height * style["bottomPercent"] / 100)
    side = round(width * base["margin_h_ratio"])
    gap = round(height * base["line_gap_ratio"])
    boxed = style["box"]["enabled"]
    padding = max(1, round(4 * scale)) if boxed else 0
    styles, sizes = [], {}
    for name in ("Primary", "Secondary"):
        key = name.lower()
        role = style[key]
        spec = dict(base[key], family=FONT_FAMILIES[font_id or style["fontId"]], minimum=1,
                    primary_colour=ass_color(role["text"]), border_style=1,
                    outline_colour=ass_color(role["outline"]), outline=role["outline"]["width720"])
        if role["size720"] != initial[key]["size720"]:
            spec["font_ratio"] = role["size720"] / 720
        params = dict(base_dim=min(width, height), scale=scale, margin_h=side, margin_v=margin)
        line, sizes[name] = _style_line(name, spec, **params)
        styles.append(line)
        if boxed:
            box = dict(spec, border_style=3, primary_colour="&HFF000000",
                       outline_colour=ass_color(style["box"]), outline=padding / scale, shadow=0)
            styles.append(_style_line(name + "Box", box, **params)[0])
    header[header.index("WrapStyle: 0")] = "WrapStyle: 2"
    first = header.index("[V4+ Styles]") + 2
    header[first:first+2] = styles

    events = []
    active = []
    for sub in sorted(subtitles, key=lambda s: s.start):
        primary, secondary = _split_bilingual_lines(sub.text, bilingual=bilingual)
        if not primary:
            continue
        roles = [("Primary", primary)]
        if secondary:
            roles.insert(0, ("Secondary", secondary))
            if style["order"] == "original_top":
                roles.reverse()
        elif bilingual:
            logger.warning("双语字幕无法拆为两行，保留原顺序")
        start = max(0, round(sub.start * 100))
        end = max(start + 1, round(sub.end * 100))
        active = [(until, size) for until, size in active if until > start]
        # When a lower cue ends the remaining stack drops, just like the DOM.
        boundaries = sorted({start, end, *(until for until, _ in active if until < end)})
        offset = 0
        stack = sum(size for _, size in active)
        for name, text in roles:
            size = sizes[name]
            lines = _wrap(text, (width - 2 * (side + padding)) / size)
            if margin + stack + offset + size * len(lines) + padding > height:
                raise ValueError("字幕超出画面，请减小字号或底部边距")
            content = _escape_ass("\n".join(lines))
            if coverage:
                from src.core.subtitle_fonts import apply_fallback
                content = apply_fallback(lines, coverage, _escape_ass)
            for left, right in zip(boundaries, boundaries[1:]):
                bottom = margin + offset + sum(h for until, h in active if until > left)
                times = f"{format_ass_timestamp(left / 100)},{format_ass_timestamp(right / 100)}"
                for layer, suffix in ([(0, "Box"), (1, "")] if boxed else [(1, "")]):
                    events.append(f"Dialogue: {layer},{times},{name}{suffix},,0,0,{bottom},,{content}")
            offset += size * len(lines) + max(gap, padding * 2)
        active.append((end, offset))
    return "\n".join([*header, *events]) + "\n"
