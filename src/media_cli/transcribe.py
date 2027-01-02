import os
from numbers import Real
from pathlib import Path

from ._shared import srt_utils
from ._shared import subtitle_segmenter as rules
from .contracts import read, validate
from .errors import MediaError, require
from .fetch import run
from .fingerprints import digest, encode, installed, sha
from .workspace import atomic, safe


def prepare(a):
    params = {
        key: vars(a)[key]
        for key in ("language", "device", "compute_type", "beam_size", "segment")
    }
    params["version"] = installed("faster-whisper")
    model = None
    if a.media["has_audio"]:
        require(
            a.model and Path(a.model).is_dir(),
            4,
            "model_not_ready",
            "Supply --model with a local Whisper directory",
        )
        folder = Path(a.model).resolve()
        model = digest(
            [
                (str(p.relative_to(folder)), sha(p))
                for p in sorted(folder.rglob("*"))
                if p.is_file()
            ]
        )
    params["model"] = model
    return digest([a.media["media_sha256"], model]), params


def infer(a, wav):
    # faster-whisper otherwise falls back to Tokenizer.from_pretrained.
    require(
        (Path(a.model) / "tokenizer.json").is_file(),
        4,
        "model_not_ready",
        "Supply a local model including tokenizer.json",
    )
    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(Path(a.model).resolve()),
        device=a.device,
        compute_type=a.compute_type,
        local_files_only=True,
    )
    return model.transcribe(
        str(wav),
        language=None if a.language == "auto" else a.language,
        beam_size=a.beam_size,
        word_timestamps=True,
        vad_filter=True,
    )


def convert(a, segments, info):
    m = a.media
    words = []
    cues = []
    warnings = []

    def seconds(t):
        require(
            isinstance(t, Real) and not isinstance(t, bool),
            7,
            "invalid_word_timestamps",
        )
        return float(t)

    def ms(t):
        require(
            type(t) in (int, float) and 0 <= t <= m["duration_ms"] / 1000,
            7,
            "invalid_word_timestamps",
        )
        return round(1000 * t)

    for num, s in enumerate(segments, 1):
        if not s.text.strip() and not s.words:
            continue
        require(s.text.strip() and s.words, 7, "invalid_word_timestamps")
        parsed = rules.parse_words(
            [
                dict(word=w.word, start=seconds(w.start), end=seconds(w.end))
                for w in s.words
            ]
        )
        original = rules.Segment(
            s.text.strip(), seconds(s.start), seconds(s.end), parsed
        )
        groups, reasons = (
            rules.segment_by_rules([original], info.language)
            if a.segment == "rules"
            else ([original], {})
        )
        if reasons:
            warnings.append("segmentation_fallback")
        for group in groups:
            ids = []
            for w in group.words:
                key = f"w{len(words) + 1:06}"
                ids.append(key)
                words.append(
                    dict(
                        id=key,
                        text=w.text,
                        start_ms=ms(w.start),
                        end_ms=ms(w.end),
                        source_segment=num,
                    )
                )
            cues.append(
                dict(
                    id=f"s{len(cues) + 1:06}",
                    text=group.text,
                    start_ms=ms(group.start),
                    end_ms=ms(group.end),
                    word_ids=ids,
                    source_segment=num,
                    fallback_reason=reasons.get(1),
                )
            )
    data = dict(
        schema_version="1.0",
        media_sha256=m["media_sha256"],
        duration_ms=m["duration_ms"],
        engine="faster-whisper",
        model_id=a.params["model"],
        segmentation=a.segment,
        words=words,
        segments=cues,
        warnings=warnings,
        language=getattr(info, "language", None),
        language_probability=seconds(info.language_probability)
        if getattr(info, "language_probability", None) is not None
        else None,
        status="ok" if cues else "empty",
        reason=None if cues else ("no_speech" if m["has_audio"] else "no_audio_stream"),
    )
    try:
        return validate("transcript", data)
    except MediaError:
        raise MediaError(7, "invalid_word_timestamps") from None


def extract_audio(a, tmp):
    """Cache decoded PCM independently of recognition and segmentation options."""
    cached = safe(a.root, "audio/audio.wav")
    checkpoint = ".state/checkpoints/audio.json"
    marker = safe(a.root, checkpoint)
    key = digest([a.media["media_sha256"], a.params["runtime"], "mono-16k-v1"])
    if not a.force and marker.is_file() and cached.is_file():
        try:
            if read(marker) == dict(input_hash=key, sha256=sha(cached)):
                return cached
        except MediaError:
            pass
    wav = tmp / "audio.wav"
    offset = a.media["audio_offset_ms"]
    af = f"adelay={offset}:all=1" if offset >= 0 else f"atrim=start={-offset / 1000}"
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            a.source,
            "-vn",
            "-af",
            af,
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            wav,
        ],
        "audio_decode_failed",
    )
    require(wav.stat().st_size > 44, 6, "audio_decode_failed")
    cached.parent.mkdir(exist_ok=True)
    marker.parent.mkdir(exist_ok=True)
    os.replace(wav, cached)
    atomic(a.root, checkpoint, dict(input_hash=key, sha256=sha(cached)))
    return cached


def build(a, tmp):
    out = tmp / "transcript.json"
    if a.repair:
        data = read(a.root / "transcript.json")
    elif not a.media["has_audio"]:
        data = convert(a, [], None)
    else:
        wav = extract_audio(a, tmp)
        try:
            data = convert(a, *infer(a, wav))
        except MediaError:
            raise
        except ImportError:
            raise MediaError(4, "model_not_ready") from None
        except Exception:
            raise MediaError(7, "asr_failed") from None
    out.write_bytes(encode(data))
    subs = [
        srt_utils.Subtitle(n, c["start_ms"] / 1000, c["end_ms"] / 1000, c["text"])
        for n, c in enumerate(data["segments"], 1)
    ]
    srt = tmp / "original.srt"
    srt_utils.write_srt(subs, srt, encoding="utf-8")
    require(srt_utils.parse_srt(srt) == subs)
    return [out.name, srt.name], data["warnings"]
