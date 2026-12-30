"""⑤ 烧录字幕 单测。

命令构造 / 错误处理用 mock；另含真实 ffmpeg 集成用例（硬烧录需 libass）。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from src.core import subtitle_burner as sb
from src.core.srt_utils import Subtitle, write_srt
from src.core.subtitle_burner import BurnError, burn_subtitles


def _ensure(out_dir: Path):
    def fake(task_id):
        out_dir.mkdir(parents=True, exist_ok=True)
        return out_dir

    return fake


@pytest.fixture
def inputs(tmp_path):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"fakevideo")
    srt = tmp_path / "translated.srt"
    write_srt([Subtitle(1, 0, 1, "hi")], srt)
    return video, srt


# ---------- 前置校验 ----------

def test_missing_video(tmp_path):
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
    with pytest.raises(BurnError, match="视频不存在"):
        burn_subtitles(tmp_path / "nope.mp4", srt, "task1")


def test_missing_srt(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    with pytest.raises(BurnError, match="字幕不存在"):
        burn_subtitles(video, tmp_path / "nope.srt", "task1")


def test_unknown_mode(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 1.0)
    with pytest.raises(BurnError, match="未知烧录模式"):
        burn_subtitles(video, srt, "task1", mode="weird")


# ---------- 命令构造 ----------

def test_hard_cmd_uses_subtitles_filter(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    captured = {}

    def fake_run(cmd, on_tick=None, **kw):
        captured["cmd"] = cmd
        captured["cwd"] = kw.get("cwd")
        Path(cmd[-1]).write_bytes(b"out")

    out_dir = tmp_path / "out"
    monkeypatch.setattr(sb, "has_subtitles_filter", lambda b: True)  # 假装有 libass
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1920, 1080))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    res = burn_subtitles(video, srt, "task1", mode="hard", style="dark_box")
    assert res.mode == "hard"
    assert res.output_path.exists()
    cmd = captured["cmd"]
    # 滤镜引用 safe basename tmp_burn.ass，配合 out_dir cwd 规避路径转义
    assert any("subtitles=tmp_burn.ass" in str(c) for c in cmd)
    assert "-c:v" in cmd
    assert "-c:a" in cmd and "copy" in cmd
    assert captured["cwd"] == str(out_dir.resolve())
    ass_export = out_dir / "subtitles.ass"
    assert ass_export.is_file()
    ass_content = ass_export.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in ass_content
    assert "PlayResY: 1080" in ass_content
    assert ",3," in ass_content


@pytest.mark.parametrize("filename", [
    "translated's v2.srt",
    "translated.草稿.srt",
    "my translated subs (v2) [final].srt",
    "sub:title=v1.srt",
    "path_with_backslash\\test.srt",
])
def test_hard_burn_with_special_chars_in_filename(inputs, tmp_path, monkeypatch, filename):
    video, _ = inputs
    special_srt = tmp_path / filename
    write_srt([Subtitle(1, 0, 1, "hi")], special_srt)

    captured = {}

    def fake_run(cmd, on_tick=None, **kw):
        captured["cmd"] = cmd
        captured["cwd"] = kw.get("cwd")
        # Ensure tmp_burn.ass was generated into out_dir during run_ffmpeg
        tmp_burn = Path(kw["cwd"]) / "tmp_burn.ass"
        assert tmp_burn.exists()
        assert "[Script Info]" in tmp_burn.read_text(encoding="utf-8")
        Path(cmd[-1]).write_bytes(b"out")

    out_dir = tmp_path / "out_task"
    monkeypatch.setattr(sb, "has_subtitles_filter", lambda b: True)
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: None)
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    res = burn_subtitles(video, special_srt, "task_special", mode="hard")
    assert res.mode == "hard"
    assert res.output_path.exists()
    cmd = captured["cmd"]

    # Filter argument should use safe ASCII filename "tmp_burn.ass"
    assert any("subtitles=tmp_burn.ass" in str(c) for c in cmd)
    assert captured["cwd"] == str(out_dir.resolve())
    # Temporary file should be cleaned up after burn finishes
    assert not (out_dir / "tmp_burn.ass").exists()
    assert "PlayResX: 1280" in (out_dir / "subtitles.ass").read_text(encoding="utf-8")


def test_hard_mode_requires_libass(inputs, tmp_path, monkeypatch):
    """ffmpeg 缺 libass 时，硬烧录应给出清晰报错。"""
    video, srt = inputs
    monkeypatch.setattr(sb, "has_subtitles_filter", lambda b: False)
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    with pytest.raises(BurnError, match="libass"):
        burn_subtitles(video, srt, "task1", mode="hard")


def test_soft_cmd_uses_mov_text(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    captured = {}

    def fake_run(cmd, on_tick=None, **kw):
        captured["cmd"] = cmd
        Path(cmd[-1]).write_bytes(b"out")

    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    res = burn_subtitles(video, srt, "task1", mode="soft")
    assert res.mode == "soft"
    cmd = captured["cmd"]
    assert "-c:s" in cmd and "mov_text" in cmd
    assert "-map" in cmd


# ---------- 错误处理 ----------

def test_ffmpeg_failure_propagates(inputs, tmp_path, monkeypatch):
    video, srt = inputs

    def fake_run(cmd, on_tick=None, **kw):
        raise BurnError("boom")

    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 1.0)
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    with pytest.raises(BurnError, match="boom"):
        burn_subtitles(video, srt, "task1", mode="soft")


def test_missing_output_after_run(inputs, tmp_path, monkeypatch):
    video, srt = inputs

    def fake_run(cmd, on_tick=None, **kw):
        pass  # 不生成输出文件

    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 1.0)
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    with pytest.raises(BurnError, match="未生成有效输出"):
        burn_subtitles(video, srt, "task1", mode="soft")


def test_custom_output_path_keeps_default_output_untouched(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    previous = output_dir / "output_soft.mp4"
    previous.write_bytes(b"old-finished-video")
    temporary = output_dir / (".reburn-" + "a" * 32 + ".mp4")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(output_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda *args: 1.0)

    def run(cmd, *args, **kwargs):
        Path(cmd[-1]).write_bytes(b"rendered")

    monkeypatch.setattr(sb, "run_ffmpeg", run)
    result = burn_subtitles(video, srt, "task1", mode="soft", output_path=temporary)
    assert result.output_path == temporary
    assert temporary.read_bytes() == b"rendered"
    assert previous.read_bytes() == b"old-finished-video"


@pytest.mark.parametrize("target", ["outside", "input", "symlink", "hardlink", "not_mp4"])
def test_custom_output_rejects_unsafe_or_overlapping_paths(inputs, tmp_path, monkeypatch, target):
    video, srt = inputs
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path))
    monkeypatch.setattr(sb, "run_ffmpeg", lambda *args, **kwargs: pytest.fail("invalid path reached FFmpeg"))
    output = tmp_path / "new.mp4"
    if target == "outside":
        output = tmp_path.parent / "outside.mp4"
    elif target == "input":
        output = video
    elif target == "symlink":
        output.symlink_to(video)
    elif target == "hardlink":
        output.hardlink_to(video)
    else:
        output = tmp_path / "new.txt"
    before = video.read_bytes()
    with pytest.raises(BurnError, match="输出路径"):
        burn_subtitles(video, srt, "task1", mode="soft", output_path=output)
    assert video.read_bytes() == before


# ---------- 真实 ffmpeg 集成 ----------

_FFMPEG_OK = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _has_subtitles_filter() -> bool:
    if not _FFMPEG_OK:
        return False
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=15
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return " subtitles " in out.stdout


def _make_video(tmp_path: Path) -> Path:
    src = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10",
            "-shortest", str(src),
        ],
        check=True, capture_output=True,
    )
    return src


def _make_srt(tmp_path: Path) -> Path:
    p = tmp_path / "subs.srt"
    write_srt([Subtitle(1, 0.0, 1.0, "hello world")], p)
    return p


@pytest.mark.skipif(not _FFMPEG_OK, reason="需要 ffmpeg / ffprobe")
def test_burn_soft_real(tmp_path, monkeypatch):
    video = _make_video(tmp_path)
    srt = _make_srt(tmp_path)
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))

    res = burn_subtitles(video, srt, "task1", mode="soft")
    assert res.output_path.exists() and res.filesize > 0

    # 输出应含字幕流
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s",
         "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(res.output_path)],
        capture_output=True, text=True,
    )
    assert out.stdout.strip()


@pytest.mark.skipif(not _has_subtitles_filter(), reason="ffmpeg 缺少 subtitles 滤镜（libass）")
def test_burn_hard_real(tmp_path, monkeypatch):
    video = _make_video(tmp_path)
    srt = _make_srt(tmp_path)
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))

    progress = []
    res = burn_subtitles(video, srt, "task1", mode="hard", on_progress=progress.append)
    assert res.output_path.exists() and res.filesize > 0
    # 硬烧录会重编码出视频流
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v",
         "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(res.output_path)],
        capture_output=True, text=True,
    )
    assert out.stdout.strip()


def test_resolve_burn_encoder_platform_policies(monkeypatch):
    monkeypatch.setattr(sb, "has_encoder", lambda _bin, name: name in {"h264_videotoolbox", "h264_nvenc"})
    monkeypatch.setattr(sb, "cuda_driver_available", lambda: True)
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="darwin") == "h264_videotoolbox"
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="linux") == "h264_nvenc"
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="win32") == "h264_nvenc"
    assert sb.resolve_burn_encoder("ffmpeg", "cpu", platform="darwin") == "libx264"
    assert sb.resolve_burn_encoder("ffmpeg", "h264_nvenc", platform="darwin") == "h264_nvenc"

    monkeypatch.setattr(sb, "has_encoder", lambda _bin, _name: False)
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="darwin") == "libx264"
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="linux") == "libx264"


def test_auto_burn_encoder_falls_back_to_libx264_without_cuda_driver(monkeypatch):
    monkeypatch.setattr(sb, "has_encoder", lambda _bin, name: name == "h264_nvenc")
    monkeypatch.setattr(sb, "cuda_driver_available", lambda: False)
    assert sb.detect_hardware_burn_encoders("ffmpeg", platform="linux") == []
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="linux") == "libx264"
    assert sb.resolve_burn_encoder("ffmpeg", "auto", platform="win32") == "libx264"


def test_hard_burn_falls_back_to_libx264_when_hw_encoder_fails(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    out_dir = tmp_path / "out"
    calls = []

    def fake_run(cmd, on_tick=None, **kw):
        encoder = cmd[cmd.index("-c:v") + 1]
        calls.append(encoder)
        if encoder == "h264_videotoolbox":
            Path(cmd[-1]).write_bytes(b"corrupt")
            raise BurnError("hw encoder init failed")
        Path(cmd[-1]).write_bytes(b"good-mp4")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "h264_videotoolbox")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1280, 720))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    res = burn_subtitles(video, srt, "task_hw_fallback", mode="hard")
    assert calls == ["h264_videotoolbox", "libx264"]
    assert res.output_path.read_bytes() == b"good-mp4"
    assert not (out_dir / "tmp_burn.ass").exists()


def test_hard_burn_does_not_retry_when_libx264_fails(inputs, tmp_path, monkeypatch):
    video, srt = inputs
    calls = []

    def fake_run(cmd, on_tick=None, **kw):
        calls.append(cmd[cmd.index("-c:v") + 1])
        raise BurnError("libx264 failed")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "libx264")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1280, 720))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    with pytest.raises(BurnError, match="libx264 failed"):
        burn_subtitles(video, srt, "task_sw_fail", mode="hard")
    assert calls == ["libx264"]


def test_hard_burn_does_not_retry_libx264_when_cancelled_signal_is_set(inputs, tmp_path, monkeypatch):
    from src.service.orchestrator import set_cancelled_signal, unregister_cancellation_signal

    video, srt = inputs
    out_dir = tmp_path / "out"
    task_id = "task_hw_cancel_signal"
    calls = []

    def fake_run(cmd, on_tick=None, **kw):
        encoder = cmd[cmd.index("-c:v") + 1]
        calls.append(encoder)
        # Simulate runner.cancel_pipeline() setting the cancel signal and killing ffmpeg.
        set_cancelled_signal(task_id)
        raise BurnError("ffmpeg 执行失败（退出码 -15）: ")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "h264_videotoolbox")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1280, 720))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    try:
        with pytest.raises(BurnError, match="退出码 -15"):
            burn_subtitles(video, srt, task_id, mode="hard")
    finally:
        unregister_cancellation_signal(task_id)

    assert calls == ["h264_videotoolbox"]
    assert not (out_dir / "tmp_burn.ass").exists()


def test_hard_burn_does_not_retry_libx264_when_cancel_check_raises(inputs, tmp_path, monkeypatch):
    from src.plugin_system import PluginCancelled

    video, srt = inputs
    out_dir = tmp_path / "out"
    calls = []
    state = {"cancelled": False}

    def cancel_check() -> None:
        if state["cancelled"]:
            raise PluginCancelled("burn cancelled")

    def fake_run(cmd, on_tick=None, **kw):
        calls.append(cmd[cmd.index("-c:v") + 1])
        state["cancelled"] = True
        raise BurnError("ffmpeg 执行失败（退出码 -15）: ")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "h264_nvenc")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1280, 720))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    with pytest.raises(PluginCancelled):
        burn_subtitles(video, srt, "task_hw_cancel_cb", mode="hard", cancel_check=cancel_check)

    assert calls == ["h264_nvenc"]
    assert not (out_dir / "tmp_burn.ass").exists()


@pytest.mark.skipif(not _has_subtitles_filter(), reason="ffmpeg 缺少 subtitles 滤镜（libass）")
def test_burn_hard_bilingual_ass_real(tmp_path, monkeypatch):
    video = _make_video(tmp_path)
    srt = tmp_path / "bilingual.srt"
    write_srt([Subtitle(1, 0.0, 1.0, "Hello {ASS} \\ test\n你好世界")], srt)
    out_dir = tmp_path / "out"
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))

    res = burn_subtitles(video, srt, "task_ass", mode="hard", style="dark_box")
    assert res.output_path.exists() and res.filesize > 0
    ass_file = out_dir / "subtitles.ass"
    assert ass_file.is_file()
    ass_text = ass_file.read_text(encoding="utf-8")
    assert "PlayResX: 160" in ass_text
    assert "PlayResY: 120" in ass_text
    assert "Hello \\{ASS\\} \\\\ test" in ass_text
    assert "你好世界" in ass_text


def test_hard_burn_mono_mode_preserves_two_line_cue_order(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"fakevideo")
    srt = tmp_path / "translated.srt"
    write_srt([Subtitle(1, 0.0, 2.0, "Top line first\nBottom line second")], srt)
    out_dir = tmp_path / "out"
    seen_tmp_ass = []

    def fake_run(cmd, on_tick=None, **kw):
        seen_tmp_ass.append((out_dir / "tmp_burn.ass").read_text(encoding="utf-8"))
        Path(cmd[-1]).write_bytes(b"out")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "libx264")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1280, 720))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    burn_subtitles(video, srt, "task_mono", mode="hard", bilingual=False)
    assert len(seen_tmp_ass) == 1
    for content in (seen_tmp_ass[0], (out_dir / "subtitles.ass").read_text(encoding="utf-8")):
        dialogues = [ln for ln in content.splitlines() if ln.startswith("Dialogue:")]
        assert len(dialogues) == 1
        assert ",Primary,,0,0,0,,Top line first\\NBottom line second" in dialogues[0]
        assert ",Secondary," not in content


def test_hard_burn_persists_ass_for_canonical_output_and_protects_temporary_reburn(
    inputs, tmp_path, monkeypatch
):
    video, srt = inputs
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    def fake_run(cmd, on_tick=None, **kw):
        Path(cmd[-1]).write_bytes(b"out")

    monkeypatch.setattr(sb, "has_subtitles_filter", lambda _b: True)
    monkeypatch.setattr(sb, "resolve_burn_encoder", lambda _b: "libx264")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(out_dir))
    monkeypatch.setattr(sb, "probe_duration", lambda p, b: 10.0)
    monkeypatch.setattr(sb, "probe_resolution", lambda p, b: (1920, 1080))
    monkeypatch.setattr(sb, "run_ffmpeg", fake_run)

    # Normal pipeline passes explicit canonical output_path -> persists subtitles.ass
    canonical = out_dir / "output_hard.mp4"
    burn_subtitles(video, srt, "task_persist", mode="hard", output_path=canonical, style="dark_box")
    ass_path = out_dir / "subtitles.ass"
    assert ass_path.is_file()
    initial_ass = ass_path.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in initial_ass

    # Temporary reburn output_path must not touch persisted subtitles.ass
    ass_path.write_text("; previous published ass\n", encoding="utf-8")
    temporary = out_dir / (".reburn-" + "b" * 32 + ".mp4")
    burn_subtitles(video, srt, "task_persist", mode="hard", output_path=temporary, style="mobile_large")
    assert ass_path.read_text(encoding="utf-8") == "; previous published ass\n"

    # Explicit persist_ass=False also skips overwriting persisted subtitles.ass
    burn_subtitles(
        video,
        srt,
        "task_persist",
        mode="hard",
        output_path=canonical,
        persist_ass=False,
    )
    assert ass_path.read_text(encoding="utf-8") == "; previous published ass\n"


@pytest.mark.skipif(not _has_subtitles_filter(), reason="requires libass")
@pytest.mark.parametrize("width,height", [(1280, 720), (720, 1280)])
def test_custom_box_and_outline_real_frames(tmp_path, monkeypatch, width, height):
    from src.core.subtitle_fonts import available_fonts
    from src.core.subtitle_style import freeze, template

    fonts = available_fonts()
    if not fonts:
        pytest.skip("No verified CJK face")
    video = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-f", "lavfi", "-i", f"color=white:s={width}x{height}:d=1:r=2",
                    "-y", str(video)], capture_output=True, check=True)
    srt = tmp_path / "translated.srt"
    write_srt([Subtitle(1, 0, 1, "English\n中文字幕")], srt)
    style = template("classic_bilingual")
    style.update(fontId=next(iter(fonts)), order="original_top", bottomPercent=10)
    style["box"].update(enabled=True, opacity=100, rgb="#0000FF")
    style["primary"]["text"]["rgb"] = "#FF0000"
    style["primary"]["outline"].update(width720=3, rgb="#00FF00")
    monkeypatch.setattr(sb, "ensure_task_dir", _ensure(tmp_path / "out"))
    result = burn_subtitles(video, srt, "task_custom", bilingual=True, verify_output=True,
                            style_snapshot=freeze({"kind": "custom", "style": style}))
    raw = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", str(result.output_path),
                                   "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    # Colored cores, border and box must all survive encoding near the 10% baseline.
    rows = raw[int(height * 0.9 - 35)*width*3:int(height * 0.9)*width*3]
    pixels = list(zip(rows[::3], rows[1::3], rows[2::3]))
    for channel in range(3):
        assert sum(p[channel] > 160 and sum(p) - p[channel] < 180 for p in pixels) > 30
