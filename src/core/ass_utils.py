"""SRT -> ASS 样式化双语字幕生成工具。

为硬字幕烧录提供分辨率自适应（PlayResX/PlayResY）与多套主/副双语样式预设。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Sequence

from src.core.srt_utils import Subtitle

logger = logging.getLogger(__name__)

DEFAULT_ASS_STYLE = "classic_bilingual"
DEFAULT_PLAY_RES_X = 1280
DEFAULT_PLAY_RES_Y = 720
_ASS_FONT_NAME = "Sans"

ASS_STYLES: dict[str, dict[str, Any]] = {
    "classic_bilingual": {
        "label": "经典影院双语",
        "primary": {
            "primary_colour": "&H00FFFFFF",
            "outline_colour": "&H00000000",
            "back_colour": "&H64000000",
            "bold": -1,
            "border_style": 1,
            "outline": 2.4,
            "shadow": 1.2,
            "font_ratio": 0.052,
        },
        "secondary": {
            "primary_colour": "&H00B8E4FF",
            "outline_colour": "&H00000000",
            "back_colour": "&H64000000",
            "bold": 0,
            "border_style": 1,
            "outline": 1.8,
            "shadow": 1.0,
            "font_ratio": 0.036,
        },
        "margin_v_ratio": 0.042,
        "margin_h_ratio": 0.04,
        "line_gap_ratio": 0.008,
    },
    "dark_box": {
        "label": "黑底沉浸框",
        "primary": {
            "primary_colour": "&H00FFFFFF",
            "outline_colour": "&H80000000",
            "back_colour": "&H80000000",
            "bold": -1,
            "border_style": 3,
            "outline": 6.0,
            "shadow": 0.0,
            "font_ratio": 0.050,
        },
        "secondary": {
            "primary_colour": "&H00D8E0E8",
            "outline_colour": "&H80000000",
            "back_colour": "&H80000000",
            "bold": 0,
            "border_style": 3,
            "outline": 4.5,
            "shadow": 0.0,
            "font_ratio": 0.035,
        },
        "margin_v_ratio": 0.042,
        "margin_h_ratio": 0.04,
        "line_gap_ratio": 0.012,
    },
    "mobile_large": {
        "label": "移动端大字",
        "primary": {
            "primary_colour": "&H00FFFFFF",
            "outline_colour": "&H00101010",
            "back_colour": "&H78000000",
            "bold": -1,
            "border_style": 1,
            "outline": 3.2,
            "shadow": 1.5,
            "font_ratio": 0.068,
        },
        "secondary": {
            "primary_colour": "&H00AEE8FF",
            "outline_colour": "&H00101010",
            "back_colour": "&H78000000",
            "bold": 0,
            "border_style": 1,
            "outline": 2.4,
            "shadow": 1.2,
            "font_ratio": 0.046,
        },
        "margin_v_ratio": 0.055,
        "margin_h_ratio": 0.05,
        "line_gap_ratio": 0.010,
    },
}


def resolve_ass_style(style: str | None) -> tuple[str, Mapping[str, Any]]:
    """解析字幕样式预设；未指定或未知预设时回退到默认预设并记录告警。"""
    if style is None:
        return DEFAULT_ASS_STYLE, ASS_STYLES[DEFAULT_ASS_STYLE]
    normalized = str(style).strip().lower()
    if not normalized:
        return DEFAULT_ASS_STYLE, ASS_STYLES[DEFAULT_ASS_STYLE]
    if normalized in ASS_STYLES:
        return normalized, ASS_STYLES[normalized]
    logger.warning("未知 ASS 字幕样式预设 %r，回退至默认预设 %s", style, DEFAULT_ASS_STYLE)
    return DEFAULT_ASS_STYLE, ASS_STYLES[DEFAULT_ASS_STYLE]


def format_ass_timestamp(seconds: float) -> str:
    """秒 -> ASS 时间戳 H:MM:SS.cc（厘秒精度）。"""
    total_cs = max(0, int(round(seconds * 100)))
    hours, total_cs = divmod(total_cs, 360_000)
    minutes, total_cs = divmod(total_cs, 6_000)
    secs, centis = divmod(total_cs, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _escape_ass(text: str) -> str:
    """转义 ASS 控制符号（反斜杠、花括号）并将换行转换为 \\N。"""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    escaped = normalized.replace("\\", "\\\\")
    escaped = escaped.replace("{", "\\{").replace("}", "\\}")
    return escaped.replace("\n", "\\N")


def _split_bilingual_lines(text: str) -> tuple[str, str | None]:
    """拆分「原文\\n译文」双语文本为 (主行译文, 副行原文)。

    当只有 1 行或 3 行及以上非空文本时，全部按主行渲染以容忍人工编辑后的多行字幕。
    """
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return "", None
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if len(lines) == 2:
        original_line, translated_line = lines
        return translated_line, original_line
    return "\n".join(lines), None


def _style_line(
    name: str,
    spec: Mapping[str, Any],
    *,
    base_dim: int,
    scale: float,
    margin_h: int,
    margin_v: int,
) -> tuple[str, int]:
    font_size = max(14, round(base_dim * float(spec["font_ratio"])))
    outline = round(float(spec["outline"]) * scale, 2)
    shadow = round(float(spec["shadow"]) * scale, 2)
    line = (
        f"Style: {name},{_ASS_FONT_NAME},{font_size},"
        f"{spec['primary_colour']},&H000000FF,{spec['outline_colour']},{spec['back_colour']},"
        f"{spec['bold']},0,0,0,100,100,0,0,{spec['border_style']},"
        f"{outline:.2f},{shadow:.2f},2,{margin_h},{margin_h},{margin_v},1"
    )
    return line, font_size


def build_ass(
    subtitles: Sequence[Subtitle],
    *,
    style: str | None = None,
    play_res_x: int = DEFAULT_PLAY_RES_X,
    play_res_y: int = DEFAULT_PLAY_RES_Y,
    margin: int | None = None,
) -> str:
    """将字幕列表生成为完整的 ASS 文本。"""
    res_x = int(play_res_x) if play_res_x and int(play_res_x) > 0 else DEFAULT_PLAY_RES_X
    res_y = int(play_res_y) if play_res_y and int(play_res_y) > 0 else DEFAULT_PLAY_RES_Y
    base_dim = min(res_x, res_y)
    scale = max(0.5, base_dim / float(DEFAULT_PLAY_RES_Y))

    _, preset = resolve_ass_style(style)
    base_margin_v = (
        max(0, int(margin))
        if margin is not None
        else max(12, round(res_y * float(preset["margin_v_ratio"])))
    )
    margin_h = max(16, round(res_x * float(preset["margin_h_ratio"])))

    primary_style_line, _ = _style_line(
        "Primary",
        preset["primary"],
        base_dim=base_dim,
        scale=scale,
        margin_h=margin_h,
        margin_v=base_margin_v,
    )
    secondary_style_line, secondary_font_size = _style_line(
        "Secondary",
        preset["secondary"],
        base_dim=base_dim,
        scale=scale,
        margin_h=margin_h,
        margin_v=base_margin_v,
    )
    line_gap = max(4, round(res_y * float(preset["line_gap_ratio"])))
    bilingual_primary_margin_v = base_margin_v + secondary_font_size + line_gap

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        primary_style_line,
        secondary_style_line,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events: list[str] = []
    for sub in subtitles:
        start_s = max(0.0, float(sub.start))
        end_s = max(start_s + 0.01, float(sub.end))
        start_ts = format_ass_timestamp(start_s)
        end_ts = format_ass_timestamp(end_s)
        primary_text, secondary_text = _split_bilingual_lines(sub.text)
        if not primary_text:
            continue
        if secondary_text is not None:
            events.append(
                f"Dialogue: 0,{start_ts},{end_ts},Secondary,,0,0,0,,{_escape_ass(secondary_text)}"
            )
            events.append(
                f"Dialogue: 1,{start_ts},{end_ts},Primary,,0,0,{bilingual_primary_margin_v},,{_escape_ass(primary_text)}"
            )
        else:
            events.append(
                f"Dialogue: 1,{start_ts},{end_ts},Primary,,0,0,0,,{_escape_ass(primary_text)}"
            )

    return "\n".join([*header, *events]) + "\n"
