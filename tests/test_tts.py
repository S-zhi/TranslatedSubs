import dataclasses
import wave
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from src.core import tts
from src.service.orchestrator import (
    PipelineCancelledError,
    PipelineHandler,
    PipelineParams,
    SubtitleBurningHandler,
)
from src.config import settings, storage
from src.core import audio_extractor, subtitle_burner, vocal_separator
from src.plugin_system.manager import PluginManager
from src.plugin_system.registry import PluginRegistry
from src.plugins.builtin import audio_ffmpeg, subtitle_ffmpeg, tts_kokoro, vocal_demucs
from src.service import orchestrator
from src.service.plugin_plan import parse_plugin_plan, resolve_plugin_plan
from src.core.ffmpeg_utils import run_ffmpeg


def _srt(path: Path, text: str) -> Path:
    path.write_text(f"1\n00:00:00,500 --> 00:00:01,500\n{text}\n", encoding="utf-8")
    return path


def test_bilingual_tts_only_reads_translation_and_places_audio_on_timeline(tmp_path, monkeypatch):
    seen = []

    class FakePipeline:
        def __call__(self, text, **kwargs):
            seen.append(text)
            yield SimpleNamespace(audio=np.full(2400, 0.1, dtype=np.float32))

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    original = _srt(tmp_path / "original.srt", "Hello world")
    translated = _srt(tmp_path / "translated.srt", "Hello world\n你好世界")
    output = tmp_path / "dubbed.wav"

    tts.generate_timeline_audio(
        translated, original, output, target_lang="zh-CN", voice="zf_001",
        bilingual=True, duration=2.0,
    )

    assert seen == ["你好世界"]
    with tts.wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        assert wav.getframerate() == 24000
        assert len(samples) == 2 * 24000
    assert np.max(np.abs(samples[:12000])) == 0
    assert np.max(np.abs(samples[12000:36000])) > 0
    assert np.max(np.abs(samples[36000:])) == 0


def test_bilingual_tts_rejects_unrecognized_single_line_prefix(tmp_path):
    with pytest.raises(tts.TTSError, match="原文前缀"):
        tts._text_for_translation("some unrelated line", "original line", True)


def test_long_unpunctuated_text_is_split_with_a_hard_limit():
    segments = tts._split_sentences("字" * 601, "zh")
    assert len(segments) > 1
    assert all(0 < len(segment) <= 120 for segment in segments)


def test_tts_cancellation_is_not_wrapped_as_generation_failure(tmp_path, monkeypatch):
    class FakePipeline:
        def __call__(self, text, **kwargs):
            yield SimpleNamespace(audio=np.ones(100, dtype=np.float32))

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    source = _srt(tmp_path / "original.srt", "source")
    target = _srt(tmp_path / "translated.srt", "First sentence. Second sentence.")

    calls = 0

    def cancel():
        nonlocal calls
        calls += 1
        if calls == 3:  # cancel on the second generated sentence
            raise PipelineCancelledError("cancel")

    with pytest.raises(PipelineCancelledError):
        tts.generate_timeline_audio(
            target, source, tmp_path / "cancel.wav", target_lang="en", voice="af_maple",
            cancel_check=cancel,
        )


class _SeedSubtitleInputs(PipelineHandler):
    """Seed completed upstream artifacts before exercising the render handler."""

    def __init__(self, task_dir: Path):
        super().__init__()
        self._task_dir = task_dir

    def process(self, context):
        context.resources.video_path = self._task_dir / "source.mp4"
        context.resources.original_srt_path = self._task_dir / "original.srt"
        context.resources.translated_srt_path = self._task_dir / "translated.srt"


def _run_formal_dub_pipeline(tmp_path, monkeypatch, mode, *, fail_tts=False):
    from src.plugins.builtin import factories as builtin_factories

    task_id = f"plugin-dub-{mode}-{'error' if fail_tts else 'ok'}"
    data_root = tmp_path / "data"
    task_dir = data_root / task_id
    task_dir.mkdir(parents=True)
    runtime_settings = dataclasses.replace(settings, _data_dir=data_root)
    monkeypatch.setattr(storage, "settings", runtime_settings)

    (task_dir / "source.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2")
    _srt(task_dir / "original.srt", "original text")
    _srt(task_dir / "translated.srt", "translated text")
    # The custom handler seeds completed upstream outputs; provide provenance
    # records so the normal plugin input fingerprint path remains enforced.
    (task_dir / "transcribe.plugin-meta.json").write_text("{}", encoding="utf-8")
    (task_dir / "translate.plugin-meta.json").write_text("{}", encoding="utf-8")

    def fake_extract(video_path, output_task_id, *, sample_rate, channels, output_path, **kwargs):
        with wave.open(str(output_path), "wb") as output:
            output.setnchannels(channels)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(b"\x01\x00" * channels * sample_rate)
        return audio_extractor.AudioResult(
            audio_path=output_path, sample_rate=sample_rate, channels=channels,
            duration=1.0, filesize=output_path.stat().st_size,
        )

    monkeypatch.setattr(audio_ffmpeg.audio_extractor, "extract_audio", fake_extract)

    def fake_burn(video_path, srt_path, burn_task_id, *, mode, **kwargs):
        output_path = task_dir / f"output_{mode}.mp4"
        output_path.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2")
        return subtitle_burner.BurnResult(
            output_path=output_path, mode=mode, filesize=output_path.stat().st_size,
        )

    monkeypatch.setattr(subtitle_ffmpeg.subtitle_burner, "burn_subtitles", fake_burn)

    def fake_tts(translated, original, output_path, **kwargs):
        if fail_tts:
            raise tts.TTSError("weights unavailable")
        with wave.open(str(output_path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(b"\x02\x00" * 24000)
        return output_path

    monkeypatch.setattr(tts_kokoro.tts_core, "generate_timeline_audio", fake_tts)

    def fake_separate(audio_path, separation_task_id, *, purpose, vocal_path,
                      background_path, **kwargs):
        for path in (vocal_path, background_path):
            if path is None:
                continue
            with wave.open(str(path), "wb") as output:
                output.setnchannels(2)
                output.setsampwidth(2)
                output.setframerate(48000)
                output.writeframes(b"\x03\x00" * 2 * 48000)
        return vocal_separator.SeparationOutputs(
            vocal_path=vocal_path, background_path=background_path,
        )

    monkeypatch.setattr(vocal_demucs.vocal_separator, "separate_stems", fake_separate)

    commands = []

    def fake_ffmpeg(command, on_progress=None, *, task_id=None, **kwargs):
        commands.append(command)
        output_path = Path(command[-1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.suffix == ".wav":
            with wave.open(str(output_path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(48000)
                output.writeframes(b"\x01\x00" * 48000)
        else:
            output_path.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2")

    monkeypatch.setattr(subtitle_ffmpeg.ffmpeg_utils, "run_ffmpeg", fake_ffmpeg)

    plan_settings = SimpleNamespace(
        vocal_separation_enabled=True,
        vocal_separation_backend="demucs", vocal_separation_model="htdemucs",
        vocal_separation_threads=1, vocal_separation_command="python -m demucs.separate",
        vocal_separation_timeout=30,
    )
    engine = SimpleNamespace(
        id="fixture-engine", api_type="openai_compatible",
        base_url="https://translate.example.test/v1", model="fixture-model", api_key=None,
    )
    params = PipelineParams(
        task_id=task_id, url="", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="soft", model="local:tiny", engine="fixture-engine",
        source_type="upload", need_subtitle=True, tts_enabled=True,
        tts_voice="auto", original_voice_mode=mode,
    )
    plan = parse_plugin_plan(resolve_plugin_plan(
        source_type="upload", source_lang="en", target_lang="zh-CN", mode="mono",
        burn="soft", model="local:tiny", engine="fixture-engine", need_subtitle=True,
        quality=None, tts_enabled=True, tts_voice="auto", original_voice_mode=mode,
        settings=plan_settings, engines=SimpleNamespace(get=lambda _engine_id: engine),
        plugin_defaults={},
    ))
    registry = PluginRegistry()
    for factory in builtin_factories():
        registry.register(factory.manifest, factory)
    manager = PluginManager(registry)
    events = []
    handler_chain = _SeedSubtitleInputs(task_dir)
    handler_chain.set_next(SubtitleBurningHandler())
    result = orchestrator.run_pipeline(
        params, events.append, plugin_manager=manager, plugin_plan=plan,
        credential_resolver=lambda _ref: "fixture-secret", legacy_cache=False,
        handler_chain=handler_chain,
    )
    if result.status != "SUCCESS":
        raise AssertionError([(event.current_step, event.error) for event in events])
    return result, events, commands, task_dir


def test_tts_generation_failure_keeps_regular_video_success_path(tmp_path, monkeypatch):
    result, events, _, task_dir = _run_formal_dub_pipeline(
        tmp_path, monkeypatch, "keep", fail_tts=True,
    )

    assert result.status == "SUCCESS"
    assert result.outputs["video"] == str(task_dir / "output_soft.mp4")
    assert result.outputs["subtitle"] == str(task_dir / "translated.srt")
    assert "dubbedVideo" not in result.outputs
    failure = next(event for event in events if event.tts_status == "FAILED")
    assert failure.tts_error
    assert "weights unavailable" not in failure.tts_error


@pytest.mark.parametrize(
    ("mode", "expected_input_names", "expected_filters", "expected_amix"),
    [
        ("keep", ["tts_source.wav", "dubbed.wav"], [], "amix=inputs=2"),
        ("lower", ["background.wav", "vocal_stem.wav", "dubbed.wav"],
         ["[1:a]volume=0.25[vocal]"], "amix=inputs=3"),
        ("replace", ["background.wav", "dubbed.wav"], [], "amix=inputs=2"),
    ],
)
def test_dubbed_mix_uses_expected_original_voice_stems(
    tmp_path, monkeypatch, mode, expected_input_names, expected_filters, expected_amix,
):
    result, events, commands, task_dir = _run_formal_dub_pipeline(
        tmp_path, monkeypatch, mode,
    )
    mix_command = next(command for command in commands if "-filter_complex" in command)
    input_names = [Path(mix_command[index + 1]).name for index, token in enumerate(mix_command[:-1]) if token == "-i"]
    filter_graph = mix_command[mix_command.index("-filter_complex") + 1]
    assert input_names == expected_input_names
    assert expected_amix in filter_graph
    for expected in expected_filters:
        assert expected in filter_graph
    if mode == "replace":
        assert "[1:a]volume=0.25[vocal]" not in filter_graph
    assert result.status == "SUCCESS"
    assert result.outputs["dubbedVideo"] == str(task_dir / "output_dubbed.mp4")
    assert not any(event.tts_status == "FAILED" for event in events)


def test_overlong_fake_kokoro_audio_is_compressed_without_losing_tail(tmp_path, monkeypatch):
    class FakePipeline:
        def __call__(self, text, **kwargs):
            yield SimpleNamespace(audio=np.linspace(-0.5, 0.5, 96000, dtype=np.float32))

    commands = []

    def fake_atempo(command, **kwargs):
        commands.append(command)
        source = Path(command[command.index("-i") + 1])
        target = Path(command[-1])
        with tts.wave.open(str(source), "rb") as wav:
            values = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        # Simulate the single bounded atempo pass (MAX_TEMPO=2.0).
        factor = float(
            command[command.index("-filter:a") + 1].split("atempo=")[1]
        )
        tts._write_wav(target, values[:: int(factor)].astype(np.float32) / 32768)

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    monkeypatch.setattr(tts, "run_ffmpeg", fake_atempo)
    source = _srt(tmp_path / "original.srt", "source")
    target = _srt(tmp_path / "translated.srt", "A long translated sentence")
    output = tmp_path / "compressed.wav"

    tts.generate_timeline_audio(
        target, source, output, target_lang="en", voice="af_maple",
        duration=2.0,
    )

    # Exactly one FFmpeg subprocess with a single capped atempo factor.
    assert len(commands) == 1
    atempo_filter = commands[0][commands[0].index("-filter:a") + 1]
    assert atempo_filter == f"atempo={96000 / 36000:.4f}"  # unified 2.6667x
    with tts.wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    assert len(samples) == 2 * 24000
    # The elastic window borrows up to the media duration (2 s), so the
    # compressed speech (96000 -> 36000 samples at one 2.6667x pass) fills
    # 0.5 s..2.0 s and its final samples survive — no unbounded atempo
    # chain, no clipped tail. Previously this needed atempo=2.0,atempo=2.0
    # (4x within the 1 s subtitle window) and lost the tail.
    assert np.max(np.abs(samples[:12000])) == 0
    assert np.max(np.abs(samples[12000:])) > 10000
    assert samples[12000 + 35900] > 5000


def test_overlong_audio_borrows_silent_gap_without_atempo(tmp_path, monkeypatch):
    class FakePipeline:
        def __call__(self, text, **kwargs):
            # 2.4 s of speech inside a 1 s subtitle whose gap runs to 3 s.
            yield SimpleNamespace(audio=np.linspace(-0.5, 0.5, 57600, dtype=np.float32))

    commands = []

    def fake_atempo(command, **kwargs):
        commands.append(command)
        source = Path(command[command.index("-i") + 1])
        target = Path(command[-1])
        with tts.wave.open(str(source), "rb") as wav:
            values = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        factor = float(command[command.index("-filter:a") + 1].split("atempo=")[1])
        resampled = values[np.linspace(0, len(values) - 1, int(len(values) / factor), dtype=int)]
        tts._write_wav(target, resampled.astype(np.float32) / 32768)

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    monkeypatch.setattr(tts, "run_ffmpeg", fake_atempo)
    original = _srt(tmp_path / "original.srt", "source")
    translated = tmp_path / "translated.srt"
    translated.write_text(
        "1\n00:00:00,500 --> 00:00:01,500\nfirst line\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\nsecond line\n",
        encoding="utf-8",
    )
    output = tmp_path / "borrowed.wav"

    tts.generate_timeline_audio(
        translated, original, output, target_lang="en", voice="af_maple",
        duration=5.0,
    )

    # The silent gap absorbed the first subtitle's overflow without any
    # compression; the second subtitle's own overflow (2.4 s speech in a
    # 2.0 s window) triggered exactly one unified-ratio pass — the old code
    # would have spent one pass per overlong sentence instead.
    assert len(commands) == 1
    atempo_filter = commands[0][commands[0].index("-filter:a") + 1]
    assert atempo_filter == f"atempo={57600 / 48000:.4f}"  # 1.2x for #2
    with tts.wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    # First subtitle's speech extended into the borrowed gap (2.4 s > 1 s
    # subtitle window) without any compression: the ramp is loud at both
    # ends (|0.5| at the start, |0.5| again near the 3.0 s clip) and crosses
    # zero mid-window — loud samples appear well past the 1 s subtitle
    # window (sample 36000) and stop at the next subtitle's start (72000).
    assert np.max(np.abs(samples[24000:36000])) > 5000
    assert np.max(np.abs(samples[36000:72000])) > 10000
    # Second subtitle's compressed speech (48000 samples from the 1.2x pass)
    # starts at 3.0 s and stays inside the media tail (5.0 s -> sample 120000).
    assert np.max(np.abs(samples[72000:])) > 10000
    assert np.max(np.abs(samples[119900:])) > 10000


def test_multi_sentence_subtitle_triggers_at_most_one_ffmpeg_pass(tmp_path, monkeypatch):
    class FakePipeline:
        def __call__(self, text, **kwargs):
            # Each sentence overflows its share of the 2 s window.
            yield SimpleNamespace(audio=np.full(38400, 0.1, dtype=np.float32))

    commands = []

    def fake_atempo(command, **kwargs):
        commands.append(command)
        source = Path(command[command.index("-i") + 1])
        target = Path(command[-1])
        with tts.wave.open(str(source), "rb") as wav:
            values = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        factor = float(command[command.index("-filter:a") + 1].split("atempo=")[1])
        resampled = values[np.linspace(0, len(values) - 1, int(len(values) / factor), dtype=int)]
        tts._write_wav(target, resampled.astype(np.float32) / 32768)

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    monkeypatch.setattr(tts, "run_ffmpeg", fake_atempo)
    original = _srt(tmp_path / "original.srt", "source")
    target = _srt(
        tmp_path / "translated.srt",
        "First sentence is quite long. Second sentence is also quite long.",
    )
    output = tmp_path / "single-pass.wav"

    tts.generate_timeline_audio(
        target, original, output, target_lang="en", voice="af_maple",
        duration=2.0,
    )

    # Two overlong sentences used to spawn two FFmpeg passes; now one
    # unified-ratio pass (76800 samples into a 36000-sample window = 2.1333x,
    # within the MAX_TEMPO=3.0 cap).
    assert len(commands) == 1
    atempo_filter = commands[0][commands[0].index("-filter:a") + 1]
    assert atempo_filter == f"atempo={76800 / 36000:.4f}"
    with tts.wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    assert len(samples) == 2 * 24000
    # Compressed speech fits the window and the tail survives compression.
    # Constant 0.1 speech at 0.85 mix gain quantizes to ~2785.
    assert 2500 < np.max(np.abs(samples)) < 3000
    assert np.max(np.abs(samples[47900])) > 0


@pytest.mark.skipif(not shutil.which(settings.ffmpeg_bin), reason="FFmpeg not installed")
def test_ffmpeg_dubbed_mux_keeps_soft_subtitle_stream(tmp_path):
    captions = _srt(tmp_path / "captions.srt", "Sample caption")
    base = tmp_path / "base.mp4"
    dubbed_audio = tmp_path / "dubbed.wav"
    output = tmp_path / "output_dubbed.mp4"
    subprocess.run([
        settings.ffmpeg_bin, "-v", "error", "-y",
        "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=2:r=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-i", str(captions), "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0",
        "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "mov_text", "-t", "2", str(base),
    ], check=True, capture_output=True)
    tts._write_wav(dubbed_audio, np.full(24000 * 2, 0.05, dtype=np.float32))

    run_ffmpeg([
        settings.ffmpeg_bin, "-y", "-i", str(base), "-i", str(dubbed_audio),
        "-map", "0:v:0", "-map", "1:a:0", "-map", "0:s?", "-c:v", "copy",
        "-c:a", "aac", "-c:s", "copy", "-progress", "pipe:1", "-nostats",
        "-loglevel", "error", str(output),
    ])
    probe = subprocess.run([
        settings.ffprobe_bin, "-v", "error", "-show_entries", "stream=codec_type",
        "-of", "csv=p=0", str(output),
    ], check=True, capture_output=True, text=True)
    assert sorted(probe.stdout.splitlines()) == ["audio", "subtitle", "video"]


def test_tts_module_no_longer_defines_private_blocks_parser():
    assert not hasattr(tts, "_blocks")


@pytest.mark.parametrize(
    "encoding",
    ["utf-8", "utf-8-sig", "gbk", "utf-16", "utf-16-le", "utf-16-be"],
)
@pytest.mark.parametrize("bilingual", [False, True])
def test_generate_timeline_audio_supports_multi_encoding_srt(
    tmp_path, monkeypatch, encoding, bilingual,
):
    seen = []

    class FakePipeline:
        def __call__(self, text, **kwargs):
            seen.append(text)
            yield SimpleNamespace(audio=np.full(2400, 0.1, dtype=np.float32))

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    original_content = "1\r\n00:00:00,500 --> 00:00:01,500\r\nHello world\r\n"
    translated_body = "Hello world\r\n你好世界" if bilingual else "你好世界"
    translated_content = f"1\r\n00:00:00,500 --> 00:00:01,500\r\n{translated_body}\r\n"

    original = tmp_path / f"original_{encoding}.srt"
    translated = tmp_path / f"translated_{encoding}.srt"
    original.write_bytes(original_content.encode(encoding))
    translated.write_bytes(translated_content.encode(encoding))
    output = tmp_path / f"dubbed_{encoding}_{bilingual}.wav"

    tts.generate_timeline_audio(
        translated, original, output, target_lang="zh-CN", voice="zf_001",
        bilingual=bilingual, duration=2.0,
    )

    assert seen == ["你好世界"]
    with tts.wave.open(str(output), "rb") as wav:
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        assert wav.getframerate() == 24000
        assert len(samples) == 2 * 24000
    assert np.max(np.abs(samples[12000:36000])) > 0


def test_generate_timeline_audio_supports_trailing_timing_attributes(tmp_path, monkeypatch):
    seen = []

    class FakePipeline:
        def __call__(self, text, **kwargs):
            seen.append(text)
            yield SimpleNamespace(audio=np.full(2400, 0.1, dtype=np.float32))

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    original = tmp_path / "original_styled.srt"
    translated = tmp_path / "translated_styled.srt"
    original.write_text(
        "1\n00:00:00,500 --> 00:00:01,500 X1:100 Y1:200\nHello world\n",
        encoding="utf-8",
    )
    translated.write_text(
        "1\n00:00:00,500 --> 00:00:01,500 X1:100 Y1:200\n你好世界\n",
        encoding="utf-8",
    )
    output = tmp_path / "styled.wav"

    tts.generate_timeline_audio(
        translated, original, output, target_lang="zh-CN", voice="zf_001",
        duration=2.0,
    )

    assert seen == ["你好世界"]
    with tts.wave.open(str(output), "rb") as wav:
        assert wav.getframerate() == 24000
        assert wav.getnframes() == 2 * 24000


def test_generate_timeline_audio_wraps_missing_and_unreadable_srt_as_tts_error(
    tmp_path, monkeypatch,
):
    valid = _srt(tmp_path / "valid.srt", "你好世界")
    missing_path = tmp_path / "does_not_exist.srt"
    directory_path = tmp_path / "not_a_file"
    directory_path.mkdir()

    with pytest.raises(tts.TTSError, match="译文字幕文件不存在"):
        tts.generate_timeline_audio(
            missing_path, valid, tmp_path / "out1.wav",
            target_lang="zh-CN", voice="zf_001",
        )

    with pytest.raises(tts.TTSError, match="原文字幕文件不存在"):
        tts.generate_timeline_audio(
            valid, str(missing_path), tmp_path / "out2.wav",
            target_lang="zh-CN", voice="zf_001",
        )

    with pytest.raises(tts.TTSError, match="译文字幕文件不存在"):
        tts.generate_timeline_audio(
            directory_path, valid, tmp_path / "out3.wav",
            target_lang="zh-CN", voice="zf_001",
        )

    def fake_read_bytes(self):
        raise PermissionError("permission denied")

    monkeypatch.setattr(Path, "read_bytes", fake_read_bytes)
    with pytest.raises(tts.TTSError, match="读取译文字幕失败"):
        tts.generate_timeline_audio(
            valid, valid, tmp_path / "out4.wav",
            target_lang="zh-CN", voice="zf_001",
        )


def test_tts_load_subtitles_skips_blank_zero_and_invalid_timelines(tmp_path, monkeypatch):
    srt_path = tmp_path / "mixed.srt"
    srt_path.write_text(
        "1\n --> \nblank\n\n"
        "2\n00:00:00,500 -->   \nmissing end\n\n"
        "3\n00:00:00,000 --> 00:00:00,000\nzero\n\n"
        "4\nA --> B\ntext arrow\n\n"
        "5\n00:00:01,000 --> 00:00:02,500\nValid line\n",
        encoding="utf-8",
    )
    subs = tts._load_subtitles(srt_path, "译文字幕")
    assert [(sub.start, sub.end, sub.text) for sub in subs] == [(1.0, 2.5, "Valid line")]

    seen = []

    class FakePipeline:
        def __call__(self, text, **kwargs):
            seen.append(text)
            yield SimpleNamespace(audio=np.full(2400, 0.1, dtype=np.float32))

    monkeypatch.setattr(tts, "_pipeline", lambda language: FakePipeline())
    output = tmp_path / "mixed.wav"
    tts.generate_timeline_audio(
        srt_path, srt_path, output, target_lang="en", voice="af_heart", duration=3.0,
    )
    assert seen == ["Valid line"]

    all_invalid = tmp_path / "all_invalid.srt"
    all_invalid.write_text(
        "1\n --> \nblank\n\n"
        "2\n00:00:00,000 --> 00:00:00,000\nzero\n",
        encoding="utf-8",
    )
    with pytest.raises(tts.TTSError, match="译文字幕中没有可配音的文本"):
        tts.generate_timeline_audio(
            all_invalid, all_invalid, tmp_path / "empty.wav",
            target_lang="en", voice="af_heart",
        )
