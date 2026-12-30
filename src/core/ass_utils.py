"""SRT -> ASS 样式化双语字幕生成工具。

为硬字幕烧录提供分辨率自适应（PlayResX/PlayResY）与多套主/副双语样式预设。
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.core.srt_utils import Subtitle

logger = logging.getLogger(__name__)

ASS_FILENAME = "subtitles.ass"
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


def _is_bilingual_mode(
    *,
    bilingual: bool | None = None,
    mode: str | None = None,
) -> bool:
    """解析字幕语言模式：显式单语模式禁止拆分双行，未指定时默认兼容双语渲染。"""
    if mode is not None:
        normalized = str(mode).strip().lower()
        if normalized == "mono":
            mode_flag = False
        elif normalized == "bilingual":
            mode_flag = True
        else:
            logger.warning("未知字幕语言模式 %r，按单语模式处理", mode)
            mode_flag = False
        if bilingual is not None and bool(bilingual) != mode_flag:
            raise ValueError(f"bilingual={bilingual!r} 与 mode={mode!r} 冲突")
        return mode_flag
    if bilingual is not None:
        return bool(bilingual)
    return True


def _split_bilingual_lines(text: str, *, bilingual: bool = True) -> tuple[str, str | None]:
    """拆分「原文\\n译文」双语文本为 (主行译文, 副行原文)。

    当 `bilingual=False`（单语模式）或非双行文本时，保持原有自上而下的换行顺序，
    全部按单一 Primary 事件渲染，避免反转单语多行句子的阅读顺序。
    """
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return "", None
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if bilingual and len(lines) == 2:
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
    font_size = max(spec.get("minimum", 14), round(base_dim * float(spec["font_ratio"])))
    family = spec.get("family", _ASS_FONT_NAME)
    outline = round(float(spec["outline"]) * scale, 2)
    shadow = round(float(spec["shadow"]) * scale, 2)
    line = (
        f"Style: {name},{family},{font_size},"
        f"{spec['primary_colour']},&H000000FF,{spec['outline_colour']},{spec['back_colour']},"
        f"{spec['bold']},0,0,0,100,100,0,0,{spec['border_style']},"
        f"{outline:.2f},{shadow:.2f},2,{margin_h},{margin_h},{margin_v},1"
    )
    return line, font_size


def build_ass(
    subtitles: Sequence[Subtitle],
    *,
    style: str | None = None,
    style_snapshot: dict | None = None,
    font_id: str | None = None,
    coverage: dict | None = None,
    play_res_x: int = DEFAULT_PLAY_RES_X,
    play_res_y: int = DEFAULT_PLAY_RES_Y,
    margin: int | None = None,
    bilingual: bool | None = None,
    mode: str | None = None,
) -> str:
    """将字幕列表生成为完整的 ASS 文本。"""
    is_bilingual = _is_bilingual_mode(bilingual=bilingual, mode=mode)
    res_x = int(play_res_x) if play_res_x and int(play_res_x) > 0 else DEFAULT_PLAY_RES_X
    res_y = int(play_res_y) if play_res_y and int(play_res_y) > 0 else DEFAULT_PLAY_RES_Y
    base_dim = min(res_x, res_y)
    scale = max(0.5, base_dim / float(DEFAULT_PLAY_RES_Y))

    custom = None
    if style_snapshot is not None:
        from src.core.subtitle_style import validate_snapshot
        snapshot = validate_snapshot(style_snapshot)
        chosen = snapshot["selection"]
        preset = snapshot["metrics"]
        if chosen.get("style", snapshot["template"]) != snapshot["template"]:
            custom = chosen["style"]
    else:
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

    if custom:
        from src.core.custom_ass import render
        return render(header, subtitles, snapshot, font_id, res_x, res_y, is_bilingual, coverage)

    events: list[str] = []
    for sub in subtitles:
        start_s = max(0.0, float(sub.start))
        end_s = max(start_s + 0.01, float(sub.end))
        start_ts = format_ass_timestamp(start_s)
        end_ts = format_ass_timestamp(end_s)
        primary_text, secondary_text = _split_bilingual_lines(
            sub.text,
            bilingual=is_bilingual,
        )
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


def write_ass_artifact(directory: Path, ass_text: str) -> Path | None:
    """将 ASS 导出文件原子写入任务目录的 subtitles.ass，拒绝符号链接或目录目标。"""
    root = Path(directory).resolve()
    ass_path = root / ASS_FILENAME
    if ass_path.is_symlink() or (ass_path.exists() and not ass_path.is_file()):
        return None
    fd, tmp_name = tempfile.mkstemp(prefix=".subtitles-", suffix=".ass.tmp", dir=root)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(ass_text)
            stream.flush()
            os.fsync(stream.fileno())
        if ass_path.is_symlink() or (ass_path.exists() and not ass_path.is_file()):
            return None
        os.replace(tmp_path, ass_path)
        return ass_path
    finally:
        tmp_path.unlink(missing_ok=True)


def remove_ass_artifact(directory: Path) -> bool:
    """安全删除任务目录下已失效的 subtitles.ass（忽略符号链接与非普通文件）。"""
    root = Path(directory).resolve()
    ass_path = root / ASS_FILENAME
    if ass_path.is_symlink() or not ass_path.is_file():
        return False
    try:
        if ass_path.resolve().parent != root:
            return False
        ass_path.unlink(missing_ok=True)
        return True
    except OSError:
        return False
