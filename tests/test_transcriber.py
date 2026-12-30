"""本地 Whisper 与通用 HTTP 转写适配器测试。"""
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from src.core import transcriber
from src.core.transcriber import HttpTranscriber, LocalWhisperTranscriber, TranscribeCancelledError, TranscribeError, TranscribeRequest, transcribe, _extract_segments, _parse_srt_segments


@pytest.fixture(autouse=True)
def isolate_task_output(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, "ensure_task_dir", lambda _task_id: tmp_path)

def make_audio(tmp_path):
    path = tmp_path / "test.wav"; path.write_bytes(b"fake audio"); return path

def test_parse_and_extract_srt_formats(monkeypatch):
    standard = "1\n00:00:01,000 --> 00:00:02,500\nHello\n\n2\n00:00:03,000 --> 00:00:04,000\nWorld\n"
    compact = "1\n0:00:00.060 --> 0:00:01.000\nHello\n2\n0:00:01.000 --> 0:00:02.000\nWorld\n"
    assert len(_parse_srt_segments(standard)) == 2
    assert _parse_srt_segments(compact)[1]["text"] == "World"
    assert _extract_segments({"segments": [{"text": "a", "start": 0, "end": 1}]})[0]["text"] == "a"
    monkeypatch.setattr(transcriber.httpx, "get", lambda *_args, **_kwargs: SimpleNamespace(text=compact, raise_for_status=lambda: None))
    assert len(_extract_segments({"srt_file": "https://example.test/a.srt"})) == 2

@pytest.mark.parametrize("output", [{"segments": [{"text": "a"}]}, ["bad"]])
def test_extract_rejects_invalid_shape(output):
    with pytest.raises(TranscribeError, match="结构无法解析") as exc_info: _extract_segments(output)
    assert exc_info.value.code == "invalid_response"

def test_http_transcriber_local_file_and_metadata(monkeypatch, tmp_path):
    audio = make_audio(tmp_path); captured = {}
    class Response:
        def raise_for_status(self): return None
        def json(self): return {"language": "en", "language_probability": 0.98, "duration": 1.2, "segments": [{"text": "hello", "start": 0, "end": 1}]}
    monkeypatch.setattr(transcriber.httpx, "post", lambda url, **kwargs: (captured.update(url=url, kwargs=kwargs) or Response()))
    result = transcribe(audio, "t1", service=HttpTranscriber(url="https://stt.example.test", api_key="secret"), language="en", model_name="tiny")
    assert result.segment_count == 1 and result.language_probability == 0.98
    assert captured["kwargs"]["headers"]["Authorization"] == "Bearer secret"
    assert captured["kwargs"]["data"]["model"] == "tiny"

def test_http_transcriber_remote_url_and_timeout(monkeypatch):
    captured = {}
    class Response:
        def raise_for_status(self): return None
        def json(self): return {"segments": [{"text": "hello", "start": 0, "end": 1}]}
    monkeypatch.setattr(transcriber.httpx, "post", lambda url, **kwargs: (captured.update(url=url, kwargs=kwargs) or Response()))
    service = HttpTranscriber(url="https://stt.example.test")
    assert service.transcribe(TranscribeRequest("https://audio.test/a.wav", "t1")).output["segments"]
    assert captured["kwargs"]["json"]["audio_url"] == "https://audio.test/a.wav"
    monkeypatch.setattr(transcriber.httpx, "post", lambda *_args, **_kwargs: (_ for _ in ()).throw(httpx.ReadTimeout("timed out")))
    with pytest.raises(TranscribeError, match="超时") as exc_info: service.transcribe(TranscribeRequest("https://audio.test/a.wav", "t1"))
    assert exc_info.value.code == "network_error"

@pytest.mark.parametrize("status_code, expected", [(401, "unauthorized"), (429, "rate_limited"), (500, "upstream_error"), (422, "model_error")])
def test_http_transcriber_status_error_codes(monkeypatch, status_code, expected):
    request = httpx.Request("POST", "https://stt.example.test"); response = httpx.Response(status_code, request=request)
    def fail(*_args, **_kwargs): raise httpx.HTTPStatusError("failed", request=request, response=response)
    monkeypatch.setattr(transcriber.httpx, "post", fail)
    with pytest.raises(TranscribeError) as exc_info: HttpTranscriber(url="https://stt.example.test").transcribe(TranscribeRequest("https://audio.test/a.wav", "t1"))
    assert exc_info.value.code == expected

def test_local_faster_whisper_normalizes_segments(monkeypatch, tmp_path):
    audio = make_audio(tmp_path); captured = {}
    class Segment:
        def __init__(self, text, start, end): self.text, self.start, self.end = text, start, end
    class Info: language, language_probability, duration = "en", 0.9, 2.5
    class Model:
        def transcribe(self, path, **kwargs): captured.update(path=path, kwargs=kwargs); return iter([Segment(" hello ", 0, 1.25), Segment("", 1.25, 2)]), Info()
    fake = SimpleNamespace(WhisperModel=lambda model, **kwargs: (captured.update(model=model, init=kwargs) or Model()))
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", fake)
    model_dir = tmp_path / "tiny"; model_dir.mkdir()
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir)); monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: False)
    events = []; result = LocalWhisperTranscriber(model_name="tiny", device="cuda", compute_type="float16", beam_size=2).transcribe(TranscribeRequest(audio, "t1", language="en"), on_progress=events.append)
    assert result.output["segments"] == [{"text": "hello", "start": 0.0, "end": 1.25}]
    assert captured["init"] == {"device": "cuda", "compute_type": "float16", "cpu_threads": 0, "local_files_only": True}
    assert captured["kwargs"] == {"language": "en", "beam_size": 2, "vad_filter": True}; assert any(event.status == "processing" for event in events)

def test_local_huggingface_whisper_contract(monkeypatch, tmp_path):
    audio = make_audio(tmp_path); model_dir = tmp_path / "external"; model_dir.mkdir(); captured = {}
    class Processor:
        tokenizer = object(); feature_extractor = object()
        @classmethod
        def from_pretrained(cls, path, **kwargs): captured["processor"] = kwargs; return cls()
    class Model:
        @classmethod
        def from_pretrained(cls, path, **kwargs): captured["model"] = kwargs; return cls()
    def pipeline(_task, **kwargs):
        captured["pipeline"] = kwargs
        return lambda _path, **request: {"text": "hello", "chunks": [{"text": " hello ", "timestamp": (0.0, 1.0)}]}
    monkeypatch.setitem(__import__("sys").modules, "transformers", SimpleNamespace(WhisperProcessor=Processor, WhisperForConditionalGeneration=Model, pipeline=pipeline))
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir)); monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: True)
    result = LocalWhisperTranscriber(model_name="external").transcribe(TranscribeRequest(audio, "t1", language="en"))
    assert result.output["segments"] == [{"text": "hello", "start": 0.0, "end": 1.0}]; assert captured["pipeline"]["device"] == "cpu"

def test_local_whisper_rejects_remote(tmp_path):
    with pytest.raises(TranscribeError, match="只支持本地") as exc_info: LocalWhisperTranscriber().transcribe(TranscribeRequest("https://example.test/a.wav", "t1"))
    assert exc_info.value.code == "invalid_input"

def test_custom_service_raw_segments_and_cancel(tmp_path):
    audio = make_audio(tmp_path)
    class Service:
        def transcribe(self, request, *, on_progress=None, cancel_check=None): assert request.model_name == "tiny"; return [{"text": "hello", "start": 0, "end": 1}]
    assert transcribe(audio, "t1", service=Service(), model_name="tiny").segment_count == 1
    def cancel(): raise TranscribeCancelledError("cancelled")
    with pytest.raises(TranscribeCancelledError): transcribe(audio, "t2", service=Service(), cancel_check=cancel)

def test_default_backend_and_missing_http_config(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, "settings", SimpleNamespace(transcriber_backend="local_whisper", local_whisper_model="tiny", local_whisper_device="cpu", local_whisper_compute_type="int8", local_whisper_download_root=None, local_whisper_beam_size=5))
    assert isinstance(transcriber._build_transcriber_service(), LocalWhisperTranscriber)
    monkeypatch.setattr(transcriber, "settings", SimpleNamespace(transcriber_backend="http", transcriber_url=None))
    with pytest.raises(TranscribeError, match="未配置") as exc_info: transcribe(make_audio(tmp_path), "t1")
    assert exc_info.value.code == "missing_service_config"


def _setup_fake_faster_whisper(monkeypatch, tmp_path, segments, duration):
    captured = {}

    class Segment:
        def __init__(self, text, start, end):
            self.text, self.start, self.end = text, start, end

    class Info:
        language = "en"
        language_probability = 0.95

    Info.duration = duration

    class Model:
        def transcribe(self, path, **kwargs):
            captured.update(path=path, kwargs=kwargs)
            return iter([Segment(t, s, e) for t, s, e in segments]), Info()

    fake = SimpleNamespace(
        WhisperModel=lambda model, **kwargs: (captured.update(model=model, init=kwargs) or Model())
    )
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", fake)
    model_dir = tmp_path / "tiny"
    model_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir))
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: False)
    return captured


def test_local_whisper_long_audio_progress_scales_by_duration(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    segments = [(f"line {i}", i * 3.0, (i + 1) * 3.0) for i in range(120)]
    _setup_fake_faster_whisper(monkeypatch, tmp_path, segments, duration=3600.0)
    events = []
    LocalWhisperTranscriber(model_name="tiny").transcribe(
        TranscribeRequest(audio, "t_long", language="en"),
        on_progress=events.append,
    )
    percents = [e.percent for e in events if e.status == "processing"]
    assert percents[0] == 5.0
    assert percents == sorted(percents)
    assert percents[-1] == pytest.approx(10.0)
    assert max(percents) < 15.0


def test_local_whisper_short_audio_progress_clamped_and_monotonic_through_transcribe(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    segments = [("a", 0.0, 2.0), ("b", 2.0, 6.0), ("c", 6.0, 9.95)]
    _setup_fake_faster_whisper(monkeypatch, tmp_path, segments, duration=10.0)
    events = []
    service = LocalWhisperTranscriber(model_name="tiny")
    result = transcribe(audio, "t_short", on_progress=events.append, language="en", service=service)
    assert result.segment_count == 3
    percents = [e.percent for e in events]
    assert percents == sorted(percents)
    processing = [e.percent for e in events if e.status == "processing"]
    assert processing == [5.0, pytest.approx(20.0), pytest.approx(60.0), 99.0]
    succeeded = [e.percent for e in events if e.status == "succeeded"]
    assert succeeded == [99.0, 100.0]


@pytest.mark.parametrize("bad_duration", [None, 0, -5.0, float("nan"), float("inf")])
def test_local_whisper_unknown_duration_falls_back_without_zero_division(monkeypatch, tmp_path, bad_duration):
    audio = make_audio(tmp_path)
    segments = [("first", 0.0, 1.0), ("second", 1.0, 2.0)]
    _setup_fake_faster_whisper(monkeypatch, tmp_path, segments, duration=bad_duration)
    events = []
    result = LocalWhisperTranscriber(model_name="tiny").transcribe(
        TranscribeRequest(audio, "t_fallback", language="en"),
        on_progress=events.append,
    )
    percents = [e.percent for e in events if e.status == "processing"]
    assert percents == [5.0, 11.0, 12.0]
    assert result.duration == 2.0


def test_local_whisper_probes_wav_duration_when_info_duration_missing(monkeypatch, tmp_path):
    import wave

    wav_path = tmp_path / "real.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 8000 * 10)  # 10.0 seconds

    segments = [("part1", 0.0, 2.5), ("part2", 2.5, 5.0)]
    _setup_fake_faster_whisper(monkeypatch, tmp_path, segments, duration=None)
    events = []
    result = LocalWhisperTranscriber(model_name="tiny").transcribe(
        TranscribeRequest(wav_path, "t_wav", language="en"),
        on_progress=events.append,
    )
    processing = [e.percent for e in events if e.status == "processing"]
    assert processing == [5.0, pytest.approx(25.0), pytest.approx(50.0)]
    assert result.duration == pytest.approx(10.0)


def test_local_whisper_word_timestamps_passthrough_and_override(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    captured = _setup_fake_faster_whisper(monkeypatch, tmp_path, [("hi", 0.0, 1.0)], duration=2.0)

    LocalWhisperTranscriber(model_name="tiny").transcribe(TranscribeRequest(audio, "t1"))
    assert "word_timestamps" not in captured["kwargs"]

    LocalWhisperTranscriber(model_name="tiny", word_timestamps=True).transcribe(TranscribeRequest(audio, "t2"))
    assert captured["kwargs"]["word_timestamps"] is True

    captured.clear()
    transcribe(audio, "t3", service=LocalWhisperTranscriber(model_name="tiny"), word_timestamps=True)
    assert captured["kwargs"]["word_timestamps"] is True

    captured.clear()
    LocalWhisperTranscriber(model_name="tiny", word_timestamps=True).transcribe(
        TranscribeRequest(audio, "t4", word_timestamps=False)
    )
    assert "word_timestamps" not in captured["kwargs"]


def test_local_whisper_cpu_threads_passthrough_and_cache_isolation(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    captured = _setup_fake_faster_whisper(monkeypatch, tmp_path, [("hi", 0.0, 1.0)], duration=2.0)

    LocalWhisperTranscriber(model_name="tiny").transcribe(TranscribeRequest(audio, "t_default"))
    assert captured["init"]["cpu_threads"] == 0

    captured.clear()
    LocalWhisperTranscriber(model_name="tiny", cpu_threads=8).transcribe(TranscribeRequest(audio, "t_threads"))
    assert captured["init"]["cpu_threads"] == 8

    assert LocalWhisperTranscriber(model_name="tiny", cpu_threads=-3).cpu_threads == 0
    assert LocalWhisperTranscriber(model_name="tiny", cpu_threads=True).cpu_threads == 0

    # Cache key in _build_transcriber_service isolates distinct local_whisper_cpu_threads values
    monkeypatch.setattr(transcriber, "_LOCAL_WHISPER_SERVICES", {})
    monkeypatch.setattr(
        transcriber,
        "settings",
        SimpleNamespace(
            transcriber_backend="local_whisper",
            local_whisper_model="tiny",
            local_whisper_device="cpu",
            local_whisper_compute_type="int8",
            local_whisper_download_root=None,
            local_whisper_beam_size=5,
            local_whisper_cpu_threads=4,
        ),
    )
    svc_4 = transcriber._build_transcriber_service()
    svc_4_again = transcriber._build_transcriber_service()
    assert svc_4 is svc_4_again
    assert svc_4.cpu_threads == 4

    monkeypatch.setattr(
        transcriber,
        "settings",
        SimpleNamespace(
            transcriber_backend="local_whisper",
            local_whisper_model="tiny",
            local_whisper_device="cpu",
            local_whisper_compute_type="int8",
            local_whisper_download_root=None,
            local_whisper_beam_size=5,
            local_whisper_cpu_threads=8,
        ),
    )
    svc_8 = transcriber._build_transcriber_service()
    assert svc_8 is not svc_4
    assert svc_8.cpu_threads == 8


def test_local_whisper_hf_backend_safely_ignores_cpu_threads(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    model_dir = tmp_path / "hf-whisper"
    model_dir.mkdir()
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir))
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: True)

    fake_transformers = SimpleNamespace(
        WhisperProcessor=SimpleNamespace(
            from_pretrained=lambda *a, **kw: SimpleNamespace(tokenizer=object(), feature_extractor=object())
        ),
        WhisperForConditionalGeneration=SimpleNamespace(from_pretrained=lambda *a, **kw: object()),
        pipeline=lambda *a, **kw: (lambda _audio, **_kw: {"text": "hello", "chunks": [{"text": "hello", "timestamp": [0.0, 1.0]}]}),
    )
    monkeypatch.setitem(__import__("sys").modules, "transformers", fake_transformers)

    res = LocalWhisperTranscriber(model_name="hf-whisper", cpu_threads=6).transcribe(
        TranscribeRequest(audio, "t_hf", language="en")
    )
    assert res.output["segments"] == [{"text": "hello", "start": 0.0, "end": 1.0}]


def test_parse_srt_segments_filters_blank_and_non_positive_timelines():
    standard = (
        "1\n --> \nblank\n\n"
        "2\n00:00:00,000 --> 00:00:00,000\nzero\n\n"
        "3\n00:00:04,000 --> 00:00:02,000\ninverted\n\n"
        "4\n00:00:01,000 --> 00:00:02,500\nValid standard\n"
    )
    compact = (
        "1\n --> \nblank\n"
        "2\n0:00:01.000 --> 0:00:01.000\nzero\n"
        "3\n0:00:02.000 --> 0:00:03.500\nValid compact\n"
    )
    assert _parse_srt_segments(standard) == [{"text": "Valid standard", "start": 1.0, "end": 2.5}]
    assert _parse_srt_segments(compact) == [{"text": "Valid compact", "start": 2.0, "end": 3.5}]


def test_transcribe_all_invalid_srt_raises_empty_response(tmp_path):
    audio = make_audio(tmp_path)

    class Service:
        def transcribe(self, request, *, on_progress=None, cancel_check=None):
            return {
                "srt": (
                    "1\n --> \nblank\n\n"
                    "2\n00:00:00,000 --> 00:00:00,000\nzero\n"
                )
            }

    with pytest.raises(TranscribeError, match="空字幕") as exc_info:
        transcribe(audio, "t_empty", service=Service())
    assert exc_info.value.code == "empty_response"


def test_resolve_whisper_device_auto_and_fallback(monkeypatch):
    import sys

    def fake_torch(cuda_ok: bool, mps_ok: bool):
        return SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: cuda_ok),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: mps_ok)),
        )

    monkeypatch.setitem(sys.modules, "torch", fake_torch(True, True))
    assert transcriber.resolve_whisper_device("auto", is_hf=False) == "cuda"
    assert transcriber.resolve_whisper_device("auto", is_hf=True) == "cuda"
    assert transcriber.detect_available_whisper_devices() == ["cpu", "cuda", "mps"]

    monkeypatch.setitem(sys.modules, "torch", fake_torch(False, True))
    assert transcriber.resolve_whisper_device("auto", is_hf=False) == "cpu"
    assert transcriber.resolve_whisper_device("auto", is_hf=True) == "mps"
    assert transcriber.resolve_whisper_device("mps", is_hf=False) == "cpu"
    assert transcriber.resolve_whisper_device("mps", is_hf=True) == "mps"

    monkeypatch.setitem(sys.modules, "torch", None)
    assert transcriber.resolve_whisper_device("auto", is_hf=True) == "cpu"
    assert transcriber.detect_available_whisper_devices() == ["cpu"]
    assert transcriber.resolve_whisper_device("unknown", is_hf=False) == "cpu"


def test_local_whisper_runtime_load_failure_falls_back_to_cpu_int8(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    calls = []

    class Segment:
        text, start, end = "ok", 0.0, 1.0

    class Info:
        language = "en"
        language_probability = 0.9
        duration = 1.0

    class Model:
        def transcribe(self, _path, **_kwargs):
            return iter([Segment()]), Info()

    def fake_whisper_model(_model_ref, **kwargs):
        calls.append((kwargs["device"], kwargs["compute_type"]))
        if kwargs["device"] == "cuda":
            raise RuntimeError("CUDA driver version is insufficient")
        return Model()

    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", SimpleNamespace(WhisperModel=fake_whisper_model))
    model_dir = tmp_path / "tiny"
    model_dir.mkdir()
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir))
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: False)

    res = LocalWhisperTranscriber(model_name="tiny", device="cuda", compute_type="float16").transcribe(
        TranscribeRequest(audio, "t_fallback_cpu", language="en")
    )
    assert res.output["segments"] == [{"text": "ok", "start": 0.0, "end": 1.0}]
    assert calls == [("cuda", "float16"), ("cpu", "int8")]


def test_local_hf_whisper_passes_mps_and_falls_back_on_error(monkeypatch, tmp_path):
    audio = make_audio(tmp_path)
    model_dir = tmp_path / "hf-mps"
    model_dir.mkdir()
    monkeypatch.setattr(transcriber.model_manager, "resolve_path", lambda _name: str(model_dir))
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _name: True)

    devices = []

    def fake_pipeline(_task, **kwargs):
        devices.append(kwargs["device"])
        if kwargs["device"] == "mps":
            raise RuntimeError("MPS init failed")
        return lambda _audio, **_kw: {"text": "ok", "chunks": [{"text": "ok", "timestamp": [0.0, 1.0]}]}

    fake_transformers = SimpleNamespace(
        WhisperProcessor=SimpleNamespace(
            from_pretrained=lambda *a, **kw: SimpleNamespace(tokenizer=object(), feature_extractor=object())
        ),
        WhisperForConditionalGeneration=SimpleNamespace(from_pretrained=lambda *a, **kw: object()),
        pipeline=fake_pipeline,
    )
    monkeypatch.setitem(__import__("sys").modules, "transformers", fake_transformers)

    res = LocalWhisperTranscriber(model_name="hf-mps", device="mps").transcribe(
        TranscribeRequest(audio, "t_hf_mps", language="en")
    )
    assert res.output["segments"] == [{"text": "ok", "start": 0.0, "end": 1.0}]
    assert devices == ["mps", "cpu"]


def _speech():
    return {"text": "One. Two!", "start": 0, "end": 3, "words": [
        {"word": " One.", "start": 0.1, "end": 1.0},
        {"word": " Two!", "start": 1.2, "end": 2.9},
    ]}


@pytest.mark.parametrize("enabled", [True, False])
def test_auto_segment_local_override_and_srt(monkeypatch, tmp_path, enabled):
    from src.core.srt_utils import parse_srt

    audio = make_audio(tmp_path)
    service = LocalWhisperTranscriber(word_timestamps=False)
    calls = []
    segment = SimpleNamespace(**_speech())
    segment.words = [SimpleNamespace(**w) for w in segment.words]

    def infer(path, **kwargs):
        calls.append(kwargs)
        return [segment], SimpleNamespace(language="en", duration=3)

    monkeypatch.setattr(service, "_get_model", lambda _: SimpleNamespace(transcribe=infer))
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _: False)
    response = service.transcribe(TranscribeRequest(audio, "demo", word_timestamps=True))
    assert response.output["segments"] == [_speech()]
    result = transcribe(audio, "demo", service=service, word_timestamps=False, auto_segment=enabled)
    assert calls[-1].get("word_timestamps", False) is enabled
    assert result.srt_path == tmp_path / "original.srt"
    cues = parse_srt(result.srt_path)
    assert result.segment_count == len(cues)
    assert [(c.index, c.start, c.end, c.text) for c in cues] == (
        [(1, 0.1, 1, "One."), (2, 1.2, 2.9, "Two!")] if enabled else [(1, 0, 3, "One. Two!")]
    )


def test_auto_segment_hf_fallback(monkeypatch, tmp_path, caplog):
    service = LocalWhisperTranscriber()
    monkeypatch.setattr(transcriber.model_manager, "is_hf", lambda _: True)

    def infer(path, **kwargs):
        assert "word_timestamps" not in kwargs
        return {"text": "One. Two!", "chunks": [{"text": "One. Two!", "timestamp": (0, 3)}]}

    monkeypatch.setattr(service, "_get_model", lambda _: infer)
    caplog.set_level("INFO")
    result = transcribe(make_audio(tmp_path), "hf", service=service, auto_segment=True)
    assert result.segment_count == 1 and "One. Two!" in result.srt_path.read_text()
    assert "Hugging Face" in caplog.text and "fallback=1" in caplog.text


@pytest.mark.parametrize("body", [
    {"segments": [{"text": "One. Two!", "start": 0, "end": 3}]},
    {"srt": "1\n00:00:00,000 --> 00:00:03,000\nOne. Two!\n"},
])
def test_http_legacy_auto_segment(monkeypatch, tmp_path, body):
    def post(url, **kwargs):
        assert "word_timestamps" not in kwargs["data"]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(httpx, "post", post)
    result = transcribe(make_audio(tmp_path), "old", service=HttpTranscriber(url="https://asr.test"),
                        auto_segment=True)
    assert result.segment_count == 1
    assert "00:00:00,000 --> 00:00:03,000\nOne. Two!" in result.srt_path.read_text()


@pytest.mark.parametrize("remote", [True, False])
@pytest.mark.parametrize("request_words", [True, False])
def test_http_words_mixed_validity(monkeypatch, tmp_path, caplog, remote, request_words):
    def post(url, **kwargs):
        payload = kwargs["json" if remote else "data"]
        assert payload.get("word_timestamps") is (True if request_words else None)
        bad = {"text": "bad", "start": 3, "end": 4, "words": [{"word": "bad", "start": 3}]}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"segments": [_speech(), bad]})

    monkeypatch.setattr(httpx, "post", post)
    service = HttpTranscriber(url="https://asr.test", request_word_timestamps=request_words)
    audio = "https://audio.test/test.wav" if remote else make_audio(tmp_path)
    result = transcribe(audio, "mixed", service=service, auto_segment=True)
    assert result.segment_count == 3
    assert "task=mixed segment=2" in caplog.text


def test_segmenter_exception_preserves_original(monkeypatch, tmp_path, caplog):
    def fail(*args):
        raise RuntimeError("segmenter failed")

    monkeypatch.setattr(transcriber, "segment_by_rules", fail)
    service = SimpleNamespace(transcribe=lambda *args, **kwargs: [_speech()])
    result = transcribe(make_audio(tmp_path), "fail", service=service, auto_segment=True)
    assert result.segment_count == 1 and "One. Two!" in result.srt_path.read_text()
    assert "segmenter failed" in caplog.text
