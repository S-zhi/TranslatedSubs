from types import SimpleNamespace as NS

import pytest
from media_support import FIX, call, generate, read
from src.media_cli._shared.srt_utils import parse_srt

from src.media_cli import transcribe

pytest_plugins = ["media_fixtures"]


@pytest.fixture
def audio(tmp_path, capsys):
    root = tmp_path / "work"
    model = tmp_path / "model"
    model.mkdir()
    call(capsys, root, "fetch", generate(tmp_path / "in.mp4", audio=True))
    return root, ["--model", model]


def test_words_and_srt_share_timeline(audio, capsys, monkeypatch):
    root, args = audio
    tokens = read(FIX / "transcripts/words.json")
    words = [NS(word=w, start=i / 10, end=(i + 1) / 10) for i, w in enumerate(tokens)]
    s = NS(words=words, text="".join(tokens), start=0, end=len(tokens) / 10)
    monkeypatch.setattr(
        transcribe,
        "infer",
        lambda *_: ([s], NS(language="en", language_probability=0.9)),
    )
    call(capsys, root, "transcribe", *args)
    data = read(root / "transcript.json")
    (sub,) = parse_srt(root / "original.srt")
    (cue,) = data["segments"]
    assert sub.text == cue["text"] == s.text.strip()
    assert (sub.start * 1000, sub.end * 1000) == (cue["start_ms"], cue["end_ms"])
    assert [w["text"] for w in data["words"]] == tokens
    words[0].end = 0
    call(capsys, root, "transcribe", *args, "--force", code=7)


def test_no_audio_stream_is_empty_success(work):
    assert read(work / "transcript.json")["reason"] == "no_audio_stream"
    assert not (work / "original.srt").read_bytes()


def test_no_speech_is_empty_success(audio, capsys, monkeypatch):
    root, args = audio
    monkeypatch.setattr(
        transcribe,
        "infer",
        lambda *_: (read(FIX / "transcripts/empty.json"), NS(language="en")),
    )
    call(capsys, root, "transcribe", *args)
    assert read(root / "transcript.json")["reason"] == "no_speech"


def test_model_failure_is_not_empty(audio, capsys, monkeypatch):
    root, args = audio

    def fail(*_):
        raise RuntimeError

    monkeypatch.setattr(transcribe, "infer", fail)
    call(capsys, root, "transcribe", code=4)
    call(capsys, root, "transcribe", *args, code=7)
    assert not (root / "transcript.json").exists()
