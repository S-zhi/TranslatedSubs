"""Offline CLI workspaces with synthetic probe, decoder and ASR responses."""

import json
from types import SimpleNamespace

import pytest
from media_support import call

from src.media_cli import fetch, transcribe
from src.media_cli.vision import sampling


@pytest.fixture
def pipeline(tmp_path, monkeypatch, capsys):
    source = tmp_path / "input.mp4"
    source.write_bytes(b"synthetic media")
    model = tmp_path / "model"
    model.mkdir()
    root = tmp_path / "work"

    def extract(cmd, *_):
        cmd[-1].write_bytes(b"\xff\xd8" + cmd[-1].name.encode() + b"\xff\xd9")

    times = list(range(0, 2000, 100))
    monkeypatch.setattr(sampling, "timeline", lambda a: times)
    monkeypatch.setattr(
        sampling.motion, "analyze", lambda a: [(t, set(), 1, {}) for t in times]
    )
    monkeypatch.setattr(sampling, "run", extract)
    monkeypatch.setattr(transcribe, "extract_audio", lambda a, tmp: tmp / "audio.wav")

    def prepare(*, video=True, audio=False, cuts=(), speech=()):
        streams = []
        if video:
            streams.append(dict(codec_type="video", width=320, height=180))
        if audio:
            streams.append(dict(codec_type="audio"))
        probe = dict(format=dict(format_name="mov", duration="2"), streams=streams)
        monkeypatch.setattr(fetch, "run", lambda cmd: json.dumps(probe))
        monkeypatch.setattr(sampling, "cuts", lambda a: dict.fromkeys(cuts, "cut"))
        segments = []
        for start, end, text in speech:
            word = SimpleNamespace(word=text, start=start, end=end)
            segments.append(
                SimpleNamespace(text=text, start=start, end=end, words=[word])
            )
        monkeypatch.setattr(
            transcribe, "infer", lambda *_: (segments, SimpleNamespace(language="en"))
        )
        call(capsys, root, "fetch", source)
        call(capsys, root, "transcribe", *(["--model", model] if audio else []))
        call(capsys, root, "vision", "--ocr", "none")
        return root

    return prepare


@pytest.fixture
def offline_work(pipeline):
    return pipeline()
