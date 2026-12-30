"""Golden contract, historical rendering and custom subtitle layout."""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.ass_utils import ASS_STYLES, build_ass
from src.core.custom_ass import ass_color
from src.core.srt_utils import Subtitle
from src.core.subtitle_style import SubtitleStyleV1, effective, freeze, preset, template
from src.store.task_store import TaskStore


GOLDEN = json.loads((Path(__file__).parent / "fixtures/subtitle-styles-v1.json").read_text())
CUES = [Subtitle(1, 0, 1, "Hello\n你好")]


def test_golden_templates_and_legacy_bytes():
    assert GOLDEN[:3] == [template(name) for name in ASS_STYLES]
    for value in GOLDEN:
        assert SubtitleStyleV1.model_validate(value).model_dump() == value
    for value in GOLDEN[:3]:
        name = value["basePreset"]
        for selection in (preset(name), {"kind": "custom", "style": value}):
            for width, height in [(1280, 720), (1080, 1920), (320, 240)]:
                dims = dict(play_res_x=width, play_res_y=height)
                assert build_ass(CUES, style_snapshot=freeze(selection), **dims) == build_ass(
                    CUES, style=name, **dims
                )


@pytest.mark.parametrize("path,value", [
    ("primary.size720", 15), ("secondary.size720", 97), ("primary.size720", True),
    ("primary.size720", "40"), ("secondary.text.opacity", 101),
    ("primary.text.rgb", "#abcdef\n"), ("box.rgb", "{\\an8}"), ("box.enabled", 1),
    ("secondary.outline.width720", 12.1), ("primary.outline.width720", float("inf")),
    ("bottomPercent", float("nan")), ("bottomPercent", -1), ("bottomPercent", 30.1),
    ("bottomPercent", 0.01), ("bottomPercent", False), ("fontId", "Sans,\\N"),
    ("order", "swap"), ("version", True), ("version", 2), ("force_style", "FontSize=99"),
])
def test_strict_style(path, value):
    style = template("classic_bilingual")
    target = style
    for key in path.split(".")[:-1]:
        target = target[key]
    target[path.split(".")[-1]] = value
    with pytest.raises(ValueError):
        freeze({"kind": "custom", "style": style})


@pytest.mark.parametrize("width,height,size,bottom", [
    (1280, 720, 40, 72), (720, 1280, 40, 128), (1080, 1920, 60, 192),
])
def test_custom_box_roles_and_scaling(width, height, size, bottom):
    style = dict(GOLDEN[-1], bottomPercent=10)
    snapshot = freeze({"kind": "custom", "style": style})
    ass = build_ass(CUES, style_snapshot=snapshot, play_res_x=width, play_res_y=height)
    assert f"Primary,Noto Serif CJK SC,{size},&H800000FF" in ass
    assert ass_color({"rgb": "#FF0000", "opacity": 0}) == "&HFF0000FF"
    events = [line.split(",", 9) for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert [e[3] for e in events] == ["PrimaryBox", "Primary", "SecondaryBox", "Secondary"]
    assert [e[9] for e in events] == ["你好", "你好", "Hello", "Hello"]
    assert int(events[1][7]) == bottom < int(events[3][7])
    assert events[0][7] == events[1][7] and events[2][7] == events[3][7]
    assert CUES[0].text == "Hello\n你好"
    mono = build_ass(CUES, style_snapshot=snapshot, bilingual=False)
    assert "Hello\\N你好" in mono and ",Secondary," not in mono


def test_legacy_and_corrupt_snapshots():
    rec = SimpleNamespace(subtitle_style="dark_box")
    assert effective(rec, {"style": "mobile_large"}) == freeze(preset("dark_box"))
    rec.subtitle_style = None
    assert effective(rec, {"style": "mobile_large"}) == freeze(preset("mobile_large"))
    assert effective(rec, {"style": "obsolete"}) == freeze(preset())
    rec.subtitle_style_json = "{}"
    with pytest.raises(ValueError):
        effective(rec)


def test_migrate_v3_without_changing_saved_preset(tmp_path):
    db = tmp_path / "tasks.db"
    store = TaskStore(db)
    old = store.create(url="https://example.org", source_lang="en", target_lang="zh-CN",
                       mode="mono", model="tiny", engine="e", burn="hard", subtitle_style="dark_box")
    with sqlite3.connect(db) as conn:
        for column in ("subtitle_style_json", "subtitle_style_revision", "rendered_style_revision"):
            conn.execute(f"ALTER TABLE tasks DROP COLUMN {column}")
        conn.execute("PRAGMA user_version=3")
    rec = TaskStore(db).get(old.id)
    assert rec.subtitle_style_revision == 0 and rec.rendered_style_revision is None
    assert effective(rec) == freeze(preset("dark_box"))


def test_rotation_and_sar(monkeypatch):
    from src.core import ffmpeg_utils
    for rotation in (90, -90, 270):
        stream = {"width": 720, "height": 576, "sample_aspect_ratio": "16:15",
                  "side_data_list": [{"rotation": rotation}]}
        monkeypatch.setattr(ffmpeg_utils.subprocess, "run", lambda *a, **k: SimpleNamespace(
            stdout=json.dumps({"streams": [stream]}), returncode=0))
        assert ffmpeg_utils.probe_resolution("clip.mp4") == (576, 768)


def test_overlapping_custom_cues_drop_when_lower_cue_ends():
    snapshot = freeze({"kind": "custom", "style": GOLDEN[-1]})
    cues = [Subtitle(1, 0, 2, "first"), Subtitle(2, 1, 3, "second")]
    ass = build_ass(cues, style_snapshot=snapshot, bilingual=False)
    events = [line.split(",", 9) for line in ass.splitlines() if line.startswith("Dialogue: 1,")]
    assert [e[9] for e in events] == ["first", "second", "second"]
    assert events[1][2] == events[2][1] == "0:00:02.00"
    assert int(events[1][7]) > int(events[2][7]) == int(events[0][7])


def test_template_metrics_do_not_share_mutable_state():
    snapshot = freeze(preset())
    snapshot["metrics"]["primary"]["font_ratio"] = 123
    assert freeze(preset())["metrics"]["primary"]["font_ratio"] != 123
    with pytest.raises(ValueError):
        build_ass(CUES, style_snapshot=snapshot)


def test_desktop_variable_font_needs_both_weights():
    from src.core.subtitle_fonts import _supports_weight

    axis = SimpleNamespace(axisTag="wght", minValue=100, maxValue=900)
    face = {"fvar": SimpleNamespace(axes=[axis])}
    assert all(_supports_weight(face, weight) for weight in (400, 700))
    axis.maxValue = 500
    assert not _supports_weight(face, 700)
    regular = {"OS/2": SimpleNamespace(usWeightClass=400)}
    assert _supports_weight(regular, 400) and not _supports_weight(regular, 700)


def test_unverified_faces_excluded_and_missing_glyph_rejected(monkeypatch):
    from src.core import subtitle_fonts as fonts

    monkeypatch.setattr(fonts, "_cache", {})
    monkeypatch.setattr(fonts.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stderr=b"", stdout=b"\xff" * (640 * 360)))
    assert fonts.available_fonts("python3") == {}
    with pytest.raises(ValueError, match="U\\+4E2D"):
        fonts.check_glyphs([Subtitle(1, 0, 1, "中")], {"Latin": set(range(128))})
    coverage = {"Latin": set(range(128)), "CJK": {ord("中")}}
    assert fonts.apply_fallback(["a中b"], coverage, str) == r"a{\fnCJK}中{\fnLatin}b"


def test_retry_uses_saved_selection_without_mutating_plan(monkeypatch):
    from src.service import subtitle_style as service

    current = freeze({"kind": "custom", "style": GOLDEN[-1]})
    rec = SimpleNamespace(subtitle_style_json=json.dumps(current), subtitle_style=None)
    config = {"mode": "hard", "style": "dark_box", "styleSnapshot": freeze(preset("dark_box"))}
    slot = {"plugin_id": "builtin.ffmpeg_render", "config": config}
    monkeypatch.setattr(service, "available_fonts", lambda binary: {"noto-sans-cjk-sc": "verified"})
    assert service.render_slot(rec, slot, "hard")["config"]["styleSnapshot"] == current
    assert service.render_slot(rec, slot, "soft")["config"] == {"mode": "soft"}
    assert slot["config"]["styleSnapshot"] == freeze(preset("dark_box"))
    assert slot["config"]["style"] == "dark_box"


@pytest.mark.parametrize("size,margin", [(16, 0), (96, 30)])
def test_valid_extremes_zero_outline_and_inert_text(size, margin):
    style = template("classic_bilingual")
    style["primary"]["size720"] = size
    style["primary"]["outline"]["width720"] = 0
    style["bottomPercent"] = margin
    snapshot = freeze({"kind": "custom", "style": style})
    text = build_ass([Subtitle(1, 0, 1, r"{\an8}test")], style_snapshot=snapshot, bilingual=False)
    assert r"\{\\an8\}test" in text
    assert ",1,0.00," in text
