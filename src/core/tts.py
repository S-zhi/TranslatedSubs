"""Optional CPU Kokoro TTS and subtitle-timeline mixing."""

from __future__ import annotations

import logging
import re
import threading
import wave
from pathlib import Path
from src.core.ffmpeg_utils import run_ffmpeg

logger = logging.getLogger(__name__)
_MODEL_LOCK = threading.Lock()
_PIPELINES = {}
SAMPLE_RATE = 24000
MODEL_ID = "hexgrad/Kokoro-82M-v1.1-zh"
# Upper bound for the unified per-subtitle compression ratio. Heavier needs
# used to stack unbounded atempo=2.0 chains and degrade pitch fidelity; the
# elastic window absorbs most overflow, and 3.0 covers the residual cases
# (e.g. a single caption whose speech is ~2.7x its window) in one pass.
MAX_TEMPO = 3.0


class TTSError(RuntimeError):
    code = "tts_error"


def _blocks(path: Path) -> list[tuple[float, float, str]]:
    content = path.read_text(encoding="utf-8-sig")
    result = []
    for block in re.split(r"\n\s*\n", content.strip()):
        lines = block.splitlines()
        timing = next((line for line in lines if "-->" in line), None)
        if timing is None:
            continue
        start, end = timing.split("-->", 1)
        def seconds(value: str) -> float:
            value = value.strip().split()[0].replace(",", ".")
            hours, minutes, sec = value.split(":")
            return int(hours) * 3600 + int(minutes) * 60 + float(sec)
        index = lines.index(timing)
        text = "\n".join(lines[index + 1:]).strip()
        result.append((seconds(start), seconds(end), text))
    return result


def _text_for_translation(translated: str, original: str | None, bilingual: bool) -> str:
    text = translated.strip()
    if bilingual:
        normalized = text.replace("\r\n", "\n")
        source = original.strip().replace("\r\n", "\n") if original else ""
        if source and normalized.startswith(source):
            text = normalized[len(source):].lstrip("\r\n")
        elif "\n" in normalized:
            # Bilingual output is source + newline + translation. If the
            # source prefix drifted, never fall back to speaking both.
            nonempty_lines = [line for line in normalized.splitlines() if line.strip()]
            text = nonempty_lines[-1] if nonempty_lines else ""
        else:
            raise TTSError("双语字幕原文前缀无法安全识别，已跳过配音")
    return re.sub(r"\s*\n+\s*", " ", text).strip()


def _pipeline(language: str, model_id: str | None = None):
    selected_model = model_id or MODEL_ID
    if selected_model not in {MODEL_ID, "kokoro-v1"}:
        raise TTSError(f"不支持的 Kokoro 模型: {selected_model}")
    with _MODEL_LOCK:
        if language in _PIPELINES:
            return _PIPELINES[language]
        try:
            from kokoro import KModel, KPipeline
            model = KModel(repo_id=MODEL_ID).to("cpu").eval()
            pipe = KPipeline(
                lang_code="z" if language == "zh" else "a",
                repo_id=MODEL_ID,
                model=model,
            )
        except Exception as exc:
            raise TTSError(f"Kokoro 加载失败：{exc}") from exc
        _PIPELINES[language] = pipe
        return pipe


def _split_sentences(text: str, language: str, max_chars: int = 240) -> list[str]:
    """Split long subtitle text at punctuation/whitespace with a hard bound."""
    pieces = re.split(r"(?<=[。！？.!?])\s*", text)
    result = []
    limit = 120 if language == "zh" else max_chars
    for piece in pieces:
        piece = piece.strip()
        while len(piece) > limit:
            cut = max(piece.rfind(mark, 1, limit + 1) for mark in "，,、；; \t")
            if cut <= 0:
                cut = limit
            result.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            result.append(piece)
    return result


def generate_timeline_audio(
    translated_srt: Path | str,
    original_srt: Path | str,
    output_path: Path | str,
    *,
    target_lang: str,
    voice: str,
    speed: float = 1.0,
    model_id: str | None = None,
    output_format: str = "wav",
    bilingual: bool = False,
    duration: float | None = None,
    cancel_check=None,
    on_progress=None,
    task_id: str | None = None,
) -> Path:
    """按 SRT 时间轴合成 24 kHz 单声道语音；重叠字幕会自然叠加。"""
    try:
        import numpy as np
    except ImportError as exc:
        raise TTSError("生成 Kokoro 配音需要安装 numpy") from exc
    if output_format.lower() != "wav":
        raise TTSError("当前 Kokoro 配音只支持 wav 输出格式")
    if speed <= 0 or speed > 4:
        raise TTSError("Kokoro 语速必须在 0 到 4 之间")
    lang = "zh" if target_lang.lower().startswith("zh") else "en"
    translated = _blocks(Path(translated_srt))
    originals = _blocks(Path(original_srt))
    if not translated:
        raise TTSError("译文字幕中没有可配音的文本")
    total = max(duration or 0, max(end for _, end, _ in translated))
    # Keep the one-argument hook contract used by existing integrations and
    # tests when no custom model was requested.
    pipeline = _pipeline(lang) if model_id is None else _pipeline(lang, model_id=model_id)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    timeline_path = path.with_suffix(".timeline.f32")
    mixed = np.memmap(
        timeline_path,
        mode="w+",
        dtype=np.float32,
        shape=(max(1, int(total * SAMPLE_RATE)),),
    )
    mixed[:] = 0
    timeline_open = True

    def discard_timeline() -> None:
        nonlocal timeline_open
        if not timeline_open:
            return
        mixed.flush()
        mixed._mmap.close()
        timeline_path.unlink(missing_ok=True)
        timeline_open = False

    def right_bound(i: int) -> float:
        """Elastic window: borrow the silent gap up to the next subtitle."""
        own_end = translated[i][1]
        next_starts = [
            nxt[0] for nxt in translated[i + 1:] if nxt[0] > own_end
        ]
        return max(own_end, min(next_starts) if next_starts else total)

    next_start_bounds = [right_bound(index) for index in range(len(translated))]

    for index, (start, end, raw_text) in enumerate(translated):
        if cancel_check is not None:
            try:
                cancel_check()
            except Exception:
                discard_timeline()
                raise
        try:
            original_text = originals[index][2] if index < len(originals) else None
            text = _text_for_translation(raw_text, original_text, bilingual)
        except Exception:
            discard_timeline()
            raise
        if not text or end <= start:
            continue
        window = next_start_bounds[index]
        budget = max(1, int((window - start) * SAMPLE_RATE))
        borrowed = window > end
        try:
            # Keep each sentence within its own time budget. Kokoro returns
            # result objects with `.audio`; sentence splitting bounds memory
            # and avoids feeding very long paragraphs into the model.
            sentences = _split_sentences(text, lang)
            chunks = []
            for sentence in sentences:
                if cancel_check is not None:
                    try:
                        cancel_check()
                    except Exception:
                        raise
                generated = []
                for result in pipeline(sentence, voice=voice, speed=speed, split_pattern=r"\n+"):
                    audio_piece = getattr(result, "audio", None)
                    if audio_piece is None and isinstance(result, tuple) and len(result) == 3:
                        audio_piece = result[2]
                    if audio_piece is None:
                        raise TTSError("Kokoro 返回了无法识别的音频结果")
                    if hasattr(audio_piece, "detach"):
                        audio_piece = audio_piece.detach().cpu().numpy()
                    generated.append(np.asarray(audio_piece, dtype=np.float32).reshape(-1))
                audio_piece = (
                    np.concatenate(generated)
                    if generated else np.empty(0, dtype=np.float32)
                )
                chunks.append(audio_piece)
            audio = (
                np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)
            )
            if len(audio) > budget:
                # One FFmpeg pass per subtitle instead of one per sentence:
                # compress the whole segment with a unified ratio capped at
                # MAX_TEMPO, then re-split the compressed stream at the
                # sentence boundaries so per-sentence alignment is preserved.
                ratio = len(audio) / budget
                factor = min(MAX_TEMPO, ratio)
                source = path.with_name(f".tts-segment-{index}.in.wav")
                target = path.with_name(f".tts-segment-{index}.out.wav")
                try:
                    _write_wav(source, audio)
                    from src.config import settings
                    run_ffmpeg([
                        settings.ffmpeg_bin, "-v", "error", "-y", "-i", str(source),
                        "-filter:a", f"atempo={factor:.4f}", "-progress", "pipe:1",
                        "-nostats", "-loglevel", "error", str(target),
                    ], task_id=task_id)
                    with wave.open(str(target), "rb") as wav:
                        compressed = np.frombuffer(
                            wav.readframes(wav.getnframes()), dtype="<i2"
                        )
                    compressed_audio = compressed.astype(np.float32) / 32768.0
                    rebuilt = []
                    cursor = 0
                    for piece in chunks:
                        piece_length = max(1, int(round(len(piece) / factor)))
                        segment = compressed_audio[cursor:cursor + piece_length]
                        if len(segment) < piece_length:
                            segment = np.concatenate([
                                segment,
                                np.zeros(piece_length - len(segment), dtype=np.float32),
                            ])
                        rebuilt.append(segment)
                        cursor += piece_length
                    audio = np.concatenate(rebuilt) if rebuilt else audio
                finally:
                    source.unlink(missing_ok=True)
                    target.unlink(missing_ok=True)
        except Exception as exc:
            discard_timeline()
            # Imported lazily to avoid a module cycle during orchestrator setup.
            from src.service.orchestrator import PipelineCancelledError
            if isinstance(exc, PipelineCancelledError):
                raise
            raise TTSError(f"第 {index + 1} 条字幕配音失败：{exc}") from exc
        if not audio.size:
            continue
        # Clip rare cases that remain over budget after borrowing the gap
        # and the bounded single-pass atempo.
        if len(audio) > budget:
            discard_timeline()
            borrow_hint = (
                f"（已借用至下一条字幕前的空隙）" if borrowed else ""
            )
            raise TTSError(
                f"第 {index + 1} 条字幕无法在时间窗内对齐{borrow_hint}"
            )
        offset = max(0, int(start * SAMPLE_RATE))
        stop = min(len(mixed), offset + len(audio))
        if window > end:
            # Never overlap the next subtitle's own window.
            stop = min(stop, int(window * SAMPLE_RATE))
        if stop > offset:
            mixed[offset:stop] += audio[:stop - offset] * 0.85
        if on_progress is not None:
            try:
                on_progress((index + 1) * 100 / len(translated))
            except Exception:
                discard_timeline()
                raise
    mixed.flush()
    chunk_size = SAMPLE_RATE * 30
    peak = max((float(np.max(np.abs(mixed[offset:offset + chunk_size])))
                for offset in range(0, len(mixed), chunk_size)), default=0.0)
    if peak > 0.98:
        for offset in range(0, len(mixed), chunk_size):
            mixed[offset:offset + chunk_size] *= 0.98 / peak
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        for offset in range(0, len(mixed), chunk_size):
            pcm = (np.clip(mixed[offset:offset + chunk_size], -1, 1) * 32767).astype("<i2")
            wav.writeframes(pcm.tobytes())
    del mixed
    timeline_path.unlink(missing_ok=True)
    return path


def _write_wav(path: Path, samples) -> None:
    import numpy as np
    if samples.dtype != np.dtype("<i2"):
        samples = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(samples.tobytes())
