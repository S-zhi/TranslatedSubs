"""ASS 样式化双语字幕生成单测。"""

from __future__ import annotations

import logging
import re

from src.core.ass_utils import ASS_STYLES, DEFAULT_ASS_STYLE, build_ass
from src.core.srt_utils import Subtitle


def _style_font_size(ass_text: str, style_name: str) -> int:
    match = re.search(rf"^Style:\s*{re.escape(style_name)},[^,]+,(\d+),", ass_text, re.MULTILINE)
    assert match is not None, f"missing Style line for {style_name}"
    return int(match.group(1))


def test_build_ass_escapes_special_characters_and_mixed_cjk_latin():
    subs = [
        Subtitle(
            index=1,
            start=0.5,
            end=2.75,
            text="Hello {world} C:\\new\\path\n中文与 English {标签} 混排\\测试",
        )
    ]
    ass = build_ass(subs)
    assert "[Script Info]" in ass
    assert "[V4+ Styles]" in ass
    assert "[Events]" in ass
    assert "PlayResX: 1280" in ass
    assert "PlayResY: 720" in ass

    dialogues = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 2
    assert dialogues[0].startswith("Dialogue: 0,0:00:00.50,0:00:02.75,Secondary,")
    assert "Hello \\{world\\} C:\\\\new\\\\path" in dialogues[0]
    assert dialogues[1].startswith("Dialogue: 1,0:00:00.50,0:00:02.75,Primary,")
    assert "中文与 English \\{标签\\} 混排\\\\测试" in dialogues[1]


def test_build_ass_separates_bilingual_margins_and_handles_mono_or_multiline():
    bilingual = build_ass([Subtitle(1, 0.0, 1.0, "Original line\n译文主行")])
    bilingual_dialogues = [ln for ln in bilingual.splitlines() if ln.startswith("Dialogue:")]
    assert len(bilingual_dialogues) == 2
    assert ",Secondary," in bilingual_dialogues[0]
    assert ",Primary," in bilingual_dialogues[1]
    # Primary line gets explicit vertical offset above Secondary line
    primary_margin_v = int(bilingual_dialogues[1].split(",")[7])
    assert primary_margin_v > 0
    assert _style_font_size(bilingual, "Primary") > _style_font_size(bilingual, "Secondary")

    mono = build_ass([Subtitle(1, 0.0, 1.0, "单语字幕")])
    mono_dialogues = [ln for ln in mono.splitlines() if ln.startswith("Dialogue:")]
    assert len(mono_dialogues) == 1
    assert ",Primary," in mono_dialogues[0]
    assert mono_dialogues[0].endswith(",单语字幕")

    three_lines = build_ass([Subtitle(1, 0.0, 1.0, "Line 1\nLine 2\nLine 3")])
    three_dialogues = [ln for ln in three_lines.splitlines() if ln.startswith("Dialogue:")]
    assert len(three_dialogues) == 1
    assert ",Primary," in three_dialogues[0]
    assert "Line 1\\NLine 2\\NLine 3" in three_dialogues[0]


def test_build_ass_adapts_play_res_and_font_sizes_and_falls_back_on_invalid():
    ass_720 = build_ass([Subtitle(1, 0.0, 1.0, "hi\n你好")], play_res_x=1280, play_res_y=720)
    ass_1080 = build_ass([Subtitle(1, 0.0, 1.0, "hi\n你好")], play_res_x=1920, play_res_y=1080)
    ass_fallback = build_ass([Subtitle(1, 0.0, 1.0, "hi\n你好")], play_res_x=0, play_res_y=0)

    assert "PlayResX: 1920" in ass_1080
    assert "PlayResY: 1080" in ass_1080
    assert _style_font_size(ass_1080, "Primary") > _style_font_size(ass_720, "Primary")
    assert "PlayResX: 1280" in ass_fallback
    assert "PlayResY: 720" in ass_fallback


def test_build_ass_presets_and_unknown_style_fallback(caplog):
    assert {"classic_bilingual", "dark_box", "mobile_large"} <= set(ASS_STYLES)

    dark_box = build_ass([Subtitle(1, 0.0, 1.0, "a\nb")], style="dark_box")
    assert ",3," in dark_box  # BorderStyle=3 opaque box

    mobile = build_ass([Subtitle(1, 0.0, 1.0, "a\nb")], style="mobile_large")
    classic = build_ass([Subtitle(1, 0.0, 1.0, "a\nb")], style=DEFAULT_ASS_STYLE)
    assert _style_font_size(mobile, "Primary") > _style_font_size(classic, "Primary")

    with caplog.at_level(logging.WARNING):
        unknown = build_ass([Subtitle(1, 0.0, 1.0, "a\nb")], style="nonexistent_preset")
    assert unknown == classic
    assert any("nonexistent_preset" in rec.message for rec in caplog.records)


def test_build_ass_preserves_multiline_order_for_mono_mode():
    import pytest

    cue = Subtitle(1, 1.0, 3.5, "First sentence half.\nSecond sentence half.")

    for kwargs in ({"mode": "mono"}, {"bilingual": False}):
        ass = build_ass([cue], **kwargs)
        dialogues = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
        assert len(dialogues) == 1
        assert dialogues[0].startswith("Dialogue: 1,0:00:01.00,0:00:03.50,Primary,,0,0,0,,")
        assert dialogues[0].endswith(",First sentence half.\\NSecond sentence half.")
        assert ",Secondary," not in ass

    for kwargs in ({"mode": "bilingual"}, {"bilingual": True}):
        ass = build_ass([cue], **kwargs)
        dialogues = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
        assert len(dialogues) == 2
        assert ",Secondary," in dialogues[0]
        assert dialogues[0].endswith(",First sentence half.")
        assert ",Primary," in dialogues[1]
        assert dialogues[1].endswith(",Second sentence half.")

    with pytest.raises(ValueError, match="冲突"):
        build_ass([cue], bilingual=False, mode="bilingual")


def test_write_and_remove_ass_artifact_handles_regular_and_symlink_targets(tmp_path):
    from src.core.ass_utils import remove_ass_artifact, write_ass_artifact

    written = write_ass_artifact(tmp_path, "[Script Info]\n; fresh\n")
    assert written == (tmp_path / "subtitles.ass").resolve()
    assert written.read_text(encoding="utf-8") == "[Script Info]\n; fresh\n"
    assert not list(tmp_path.glob(".subtitles-*.tmp"))

    assert remove_ass_artifact(tmp_path) is True
    assert not (tmp_path / "subtitles.ass").exists()
    assert remove_ass_artifact(tmp_path) is False

    # Symlink target must be ignored by both write and remove
    outside = tmp_path / "target.txt"
    outside.write_text("keep-me", encoding="utf-8")
    (tmp_path / "subtitles.ass").symlink_to(outside)
    assert write_ass_artifact(tmp_path, "overwrite") is None
    assert remove_ass_artifact(tmp_path) is False
    assert outside.read_text(encoding="utf-8") == "keep-me"
