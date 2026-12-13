from pathlib import Path

import pytest

from src.plugin_system import (
    DubMuxRequest,
    FakeContext,
    PluginCancelled,
    PluginError,
    SubtitleRenderRequest,
    SubtitleRenderResult,
    DubMuxResult,
)
from src.plugins.builtin import subtitle_ffmpeg


def _video_request(task_dir: Path, video: Path, srt: Path, mode="soft"):
    from src.config import output_video_filename

    return SubtitleRenderRequest(
        stage="render", operation="subtitle", purpose="render.subtitle",
        source_video=video, translated_srt=srt,
        output_video=task_dir / output_video_filename(mode), mode=mode,
    )


def _mux_request(task_dir, base, source, speech, background, vocal, mode):
    return DubMuxRequest(
        stage="render", operation="dub_mux", purpose="render.dub_mux",
        base_video=base, source_audio=source, speech_audio=speech,
        background_audio=background, vocal_audio=vocal,
        mixed_audio=task_dir / "dubbed_mix.wav",
        output_video=task_dir / "output_dubbed.mp4",
        original_voice_mode=mode,
    )


def test_subtitle_request_uses_frozen_core_output_and_cancellation(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("subtitle", encoding="utf-8")
    context = FakeContext(task_dir=tmp_path, purpose="render.subtitle")
    session = subtitle_ffmpeg.factory.create_session({"mode": "soft"}, context)
    fake_output = tmp_path / "output_soft.mp4"

    class BurnResult:
        output_path = fake_output

    def fake_burn(*args, **kwargs):
        fake_output.write_bytes(b"rendered")
        return BurnResult()

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "burn_subtitles", fake_burn)
    result = session.run(_video_request(tmp_path, video, srt))
    assert result == SubtitleRenderResult(video_path=fake_output)

    mismatched = subtitle_ffmpeg.factory.create_session({"mode": "hard"}, context)
    with pytest.raises(PluginError) as config_error:
        mismatched.validate(_video_request(tmp_path, video, srt, mode="soft"))
    assert config_error.value.code == "invalid_input"

    cancelled_context = FakeContext(
        task_dir=tmp_path, purpose="render.subtitle", cancelled=True
    )
    cancelled = subtitle_ffmpeg.factory.create_session(
        {"mode": "soft"}, cancelled_context
    )
    with pytest.raises(PluginCancelled):
        cancelled.run(_video_request(tmp_path, video, srt))


def test_subtitle_render_accepts_host_temporary_output_and_passes_it_to_core(tmp_path, monkeypatch):
    from dataclasses import replace

    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("subtitle")
    output = tmp_path / (".reburn-" + "c" * 32 + ".mp4")
    context = FakeContext(task_dir=tmp_path, purpose="render.subtitle")
    session = subtitle_ffmpeg.factory.create_session({"mode": "soft"}, context)
    request = replace(_video_request(tmp_path, video, srt), output_video=output)

    def burn(*args, output_path=None, **kwargs):
        assert output_path == output
        output_path.write_bytes(b"rendered")
        return subtitle_ffmpeg.subtitle_burner.BurnResult(output_path, "soft", 8)

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "burn_subtitles", burn)
    assert session.run(request) == SubtitleRenderResult(output)


@pytest.mark.parametrize("target", ["outside", "source", "symlink", "arbitrary", "nested"])
def test_subtitle_output_remains_confined_and_cannot_overwrite_input(tmp_path, target):
    from dataclasses import replace

    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("subtitle")
    temporary_name = ".reburn-" + "d" * 32 + ".mp4"
    output = tmp_path / temporary_name
    if target == "outside":
        output = tmp_path.parent / temporary_name
    elif target == "source":
        output.hardlink_to(video)
    elif target == "symlink":
        output.symlink_to(video)
    elif target == "arbitrary":
        output = tmp_path / "arbitrary.mp4"
    else:
        output = tmp_path / "nested" / temporary_name
    session = subtitle_ffmpeg.factory.create_session(
        {"mode": "soft"}, FakeContext(task_dir=tmp_path, purpose="render.subtitle")
    )
    with pytest.raises(PluginError) as caught:
        session.validate(replace(_video_request(tmp_path, video, srt), output_video=output))
    assert caught.value.code == "invalid_input"


def test_dub_mux_validates_stems_and_returns_exact_requested_paths(tmp_path, monkeypatch):
    base, source, speech, bg, vocal = [tmp_path / name for name in (
        "base.mp4", "source.wav", "speech.wav", "background.wav", "vocal.wav"
    )]
    for path in (base, source, speech, bg, vocal):
        path.write_bytes(b"input")
    context = FakeContext(task_dir=tmp_path, purpose="render.dub_mux")
    session = subtitle_ffmpeg.factory.create_session({"original_voice_mode": "lower"}, context)

    def fake_run_ffmpeg(cmd, on_tick=None, **kwargs):
        if "-filter_complex" in cmd:
            Path(cmd[-1]).write_bytes(b"mixed")
        else:
            Path(cmd[-1]).write_bytes(b"video")
        if on_tick:
            on_tick(0.5)

    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", fake_run_ffmpeg)
    result = session.run(_mux_request(tmp_path, base, source, speech, bg, vocal, "lower"))
    assert result == DubMuxResult(tmp_path / "dubbed_mix.wav", tmp_path / "output_dubbed.mp4")
    assert len(context.progress) >= 1

    invalid = _mux_request(tmp_path, base, source, speech, None, vocal, "replace")
    replace_session = subtitle_ffmpeg.factory.create_session(
        {"original_voice_mode": "replace"}, context
    )
    with pytest.raises(PluginError) as exc_info:
        replace_session.validate(invalid)
    assert exc_info.value.code == "invalid_input"


def test_render_errors_preserve_cause_and_cancelled_ffmpeg_is_not_wrapped(tmp_path, monkeypatch):
    base, source, speech = [tmp_path / name for name in ("base.mp4", "source.wav", "speech.wav")]
    for path in (base, source, speech):
        path.write_bytes(b"input")
    request = _mux_request(tmp_path, base, source, speech, None, None, "keep")
    cause = RuntimeError("ffmpeg execution failure")
    context = FakeContext(task_dir=tmp_path, purpose="render.dub_mux")
    session = subtitle_ffmpeg.factory.create_session({"original_voice_mode": "keep"}, context)

    def fail(*args, **kwargs):
        raise cause

    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", fail)
    with pytest.raises(PluginError) as exc_info:
        session.run(request)
    assert exc_info.value.cause is cause
    assert exc_info.value.code == "execution_error"

    def cancel(*args, **kwargs):
        kwargs["on_tick"](0.5)

    cancelled_context = FakeContext(
        task_dir=tmp_path, purpose="render.dub_mux", cancelled=True
    )
    cancelled = subtitle_ffmpeg.factory.create_session(
        {"original_voice_mode": "keep"}, cancelled_context
    )
    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", cancel)
    with pytest.raises(PluginCancelled):
        cancelled.run(request)


def test_render_dependency_cause_is_actionable_and_existing_core_code_wins(tmp_path, monkeypatch):
    base, source, speech = [tmp_path / name for name in ("base.mp4", "source.wav", "speech.wav")]
    for path in (base, source, speech):
        path.write_bytes(b"input")
    request = _mux_request(tmp_path, base, source, speech, None, None, "keep")
    context = FakeContext(task_dir=tmp_path, purpose="render.dub_mux")
    session = subtitle_ffmpeg.factory.create_session({"original_voice_mode": "keep"}, context)

    missing_binary = FileNotFoundError("/private/path/to/ffmpeg")
    wrapped = RuntimeError("failed to spawn process")
    wrapped.__cause__ = missing_binary

    def fail_missing(*args, **kwargs):
        raise wrapped

    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", fail_missing)
    with pytest.raises(PluginError) as missing:
        session.run(request)
    assert missing.value.code == "dependency_missing"
    assert "FFmpeg" in missing.value.message
    assert "/private/path" not in missing.value.message
    assert missing.value.cause is wrapped

    core_error = RuntimeError("core reported a stable code")
    core_error.code = "codec_not_supported"
    core_error.__cause__ = ImportError("private import detail")

    def fail_core(*args, **kwargs):
        raise core_error

    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", fail_core)
    with pytest.raises(PluginError) as preserved:
        session.run(request)
    assert preserved.value.code == "codec_not_supported"
    assert preserved.value.cause is core_error


def test_subtitle_hard_burn_cancellation_prevents_libx264_fallback(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
    context = FakeContext(task_dir=tmp_path, purpose="render.subtitle")
    session = subtitle_ffmpeg.factory.create_session({"mode": "hard"}, context)
    calls = []

    def fake_run_ffmpeg(cmd, on_tick=None, **kwargs):
        calls.append(cmd[cmd.index("-c:v") + 1])
        context.cancelled = True
        raise subtitle_ffmpeg.subtitle_burner.BurnError("ffmpeg 执行失败（退出码 -15）: ")

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "has_subtitles_filter", lambda _bin: True)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "resolve_burn_encoder", lambda _bin: "h264_videotoolbox")
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "ensure_task_dir", lambda _tid: tmp_path)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_duration", lambda *_args: 10.0)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_resolution", lambda *_args: (1280, 720))
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "run_ffmpeg", fake_run_ffmpeg)

    with pytest.raises(PluginCancelled):
        session.run(_video_request(tmp_path, video, srt, mode="hard"))
    assert calls == ["h264_videotoolbox"]
    assert not (tmp_path / "tmp_burn.ass").exists()
    assert not (tmp_path / "subtitles.ass").exists()


def test_ffmpeg_render_session_persists_ass_for_normal_hard_render_and_respects_bilingual(
    tmp_path, monkeypatch
):
    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nFirst line\nSecond line\n", encoding="utf-8")

    context = FakeContext(task_id="task_pipeline_hard", task_dir=tmp_path, purpose="render.subtitle")
    session = subtitle_ffmpeg.factory.create_session(
        {"mode": "hard", "style": "dark_box"},
        context,
    )

    def fake_run_ffmpeg(cmd, on_tick=None, **kwargs):
        Path(cmd[-1]).write_bytes(b"\x00\x00\x00\x18ftypisom")

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "has_subtitles_filter", lambda _bin: True)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "resolve_burn_encoder", lambda _bin: "libx264")
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "ensure_task_dir", lambda _tid: tmp_path)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_duration", lambda *_args: 10.0)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_resolution", lambda *_args: (1920, 1080))
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "run_ffmpeg", fake_run_ffmpeg)

    request = SubtitleRenderRequest(
        stage="render",
        operation="subtitle",
        purpose="render.subtitle",
        source_video=video,
        translated_srt=srt,
        output_video=tmp_path / "output_hard.mp4",
        mode="hard",
        style="dark_box",
        bilingual=False,
    )
    result = session.run(request)
    assert result == SubtitleRenderResult(video_path=(tmp_path / "output_hard.mp4").resolve())

    ass_file = tmp_path / "subtitles.ass"
    assert ass_file.is_file()
    ass_text = ass_file.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in ass_text
    assert ",3," in ass_text
    dialogues = [ln for ln in ass_text.splitlines() if ln.startswith("Dialogue:")]
    assert len(dialogues) == 1
    assert ",Primary,,0,0,0,,First line\\NSecond line" in dialogues[0]


def test_ffmpeg_render_session_temporary_reburn_preserves_existing_ass(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    srt = tmp_path / "translated.srt"
    video.write_bytes(b"video")
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n你好\n", encoding="utf-8")
    ass_file = tmp_path / "subtitles.ass"
    ass_file.write_text("; existing persisted ass\n", encoding="utf-8")

    context = FakeContext(task_id="task_reburn_tmp", task_dir=tmp_path, purpose="render.subtitle")
    session = subtitle_ffmpeg.factory.create_session({"mode": "hard"}, context)
    temp_out = tmp_path / (".reburn-" + "e" * 32 + ".mp4")

    def fake_run_ffmpeg(cmd, on_tick=None, **kwargs):
        Path(cmd[-1]).write_bytes(b"\x00\x00\x00\x18ftypisom")

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "has_subtitles_filter", lambda _bin: True)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "resolve_burn_encoder", lambda _bin: "libx264")
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "ensure_task_dir", lambda _tid: tmp_path)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_duration", lambda *_args: 10.0)
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "probe_resolution", lambda *_args: (1280, 720))
    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "run_ffmpeg", fake_run_ffmpeg)

    request = SubtitleRenderRequest(
        stage="render",
        operation="subtitle",
        purpose="render.subtitle",
        source_video=video,
        translated_srt=srt,
        output_video=temp_out,
        mode="hard",
        bilingual=True,
    )
    result = session.run(request)
    assert result == SubtitleRenderResult(video_path=temp_out.resolve())
    assert ass_file.read_text(encoding="utf-8") == "; existing persisted ass\n"
