"""Local Whisper cache and scheduling tests using in-memory engines."""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from src.core import transcriber as core
from src.plugin_system import FakeContext, TranscribeRequest
from src.plugins.builtin.transcriber_whisper import factory


get_service = core.get_or_create_local_whisper_transcriber


def configure_gate(monkeypatch, limit):
    monkeypatch.setenv("TRANSLATEDSUBS_WHISPER_MAX_CONCURRENT_INFERENCE", str(limit))
    monkeypatch.setattr(core, "_WHISPER_INFERENCE_GATE", core._new_whisper_inference_gate())


@pytest.fixture(autouse=True)
def isolate_runtime(monkeypatch, tmp_path):
    core.clear_local_whisper_cache()
    configure_gate(monkeypatch, 2)
    monkeypatch.setenv("TRANSLATEDSUBS_WHISPER_MODEL_CACHE_SIZE", "2")
    monkeypatch.setattr(core, "settings", SimpleNamespace())
    monkeypatch.setattr(core.model_manager, "resolve_path", lambda name: str(tmp_path))
    monkeypatch.setattr(core.model_manager, "is_hf", lambda name: False)
    yield
    core.clear_local_whisper_cache()


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "audio.wav"
    path.touch()
    return path


class Engine:
    def transcribe(self, path, **kwargs):
        return self.segments(), SimpleNamespace(duration=1.0)

    def segments(self):
        yield SimpleNamespace(text="hello", start=0, end=1)


@pytest.fixture
def loads(monkeypatch):
    loaded = []

    def load(service, path, **kwargs):
        loaded.append(service)
        return Engine()

    monkeypatch.setattr(core.LocalWhisperTranscriber, "_load_model_engine", load)
    return loaded


def test_core_and_separate_plugin_sessions_share_one_load(monkeypatch, tmp_path, audio, loads):
    monkeypatch.setattr(core, "ensure_task_dir", lambda task_id: tmp_path / task_id)
    config = dict(
        backend="local_whisper", model="small", service_url=None, credential_ref=None,
        timeout_seconds=60, device="cpu", compute_type="int8", download_root=None, beam_size=5,
    )
    for task_id in ("first", "second"):
        task_dir = tmp_path / task_id
        task_dir.mkdir()
        context = FakeContext(task_id=task_id, task_dir=task_dir, purpose="transcribe")
        session = factory.create_session(config, context)
        result = session.run(TranscribeRequest(
            stage="transcribe", operation="transcribe", purpose="transcribe",
            audio_path=audio, output_srt=task_dir / "original.srt", source_lang="en",
            backend="local_whisper", model="local:small",
        ))
        session.close()
        assert "hello" in result.original_srt.read_text()

    service = get_service(require_model_ready=True)
    for task_id in ("third", "fourth"):
        assert core._build_transcriber_service() is service
        service.transcribe(core.TranscribeRequest(audio, task_id))
    assert loads == [service]


@pytest.mark.parametrize("change", [
    {"model_name": "tiny"}, {"device": "cuda"}, {"compute_type": "float32"},
    {"download_root": "models"}, {"beam_size": 2}, {"cpu_threads": 3},
    {"word_timestamps": True}, {"require_model_ready": True},
])
def test_cache_separates_each_setting(change):
    default = get_service()
    assert get_service(**change) is not default
    assert get_service() is default


def test_normalized_keys_and_replaced_constructor(monkeypatch, tmp_path):
    service = get_service(download_root=tmp_path)
    assert get_service(
        model_name=" small ", device=" CPU ", compute_type="INT8",
        download_root=str(tmp_path) + "/.", cpu_threads=-1,
    ) is service

    class Fake(core.LocalWhisperTranscriber):
        pass

    monkeypatch.setattr(core, "LocalWhisperTranscriber", Fake)
    fake = get_service(download_root=tmp_path)
    assert type(fake) is Fake
    assert get_service(download_root=tmp_path) is fake


def test_lru_promotion_eviction_and_clear(monkeypatch):
    first = get_service()
    second = get_service(model_name="tiny")
    assert get_service() is first
    get_service(model_name="medium")
    assert get_service() is first
    assert get_service(model_name="tiny") is not second
    assert len(core._LOCAL_WHISPER_SERVICES) == 2
    monkeypatch.setenv("TRANSLATEDSUBS_WHISPER_MODEL_CACHE_SIZE", "0")
    current = get_service()
    assert len(core._LOCAL_WHISPER_SERVICES) == 1
    core.clear_local_whisper_cache()
    assert get_service() is not current
    core._LOCAL_WHISPER_SERVICES.clear()
    assert not core._LOCAL_WHISPER_SERVICES


@pytest.mark.parametrize("names", [("small",), ("small", "tiny")])
def test_concurrent_lookup_and_load(audio, loads, names):
    start = threading.Barrier(8, timeout=5)

    def run(index):
        start.wait()
        service = get_service(model_name=names[index % len(names)])
        service.transcribe(core.TranscribeRequest(audio, str(index)))
        return service

    with ThreadPoolExecutor(max_workers=8) as pool:
        services = list(pool.map(run, range(8)))
    assert len(loads) == len(names)
    assert set(loads) == set(services)
    for index, service in enumerate(services):
        assert service is get_service(model_name=names[index % len(names)])


def test_process_limit_covers_lazy_segments_across_services(monkeypatch, audio, loads):
    lock = threading.Lock()
    full = threading.Event()
    release = threading.Event()
    start = threading.Barrier(6, timeout=5)
    active = peak = 0

    def segments(self):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            if active == 2:
                full.set()
        try:
            assert release.wait(5)
            yield SimpleNamespace(text="hello", start=0, end=1)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(Engine, "segments", segments)

    def run(index):
        service = get_service(model_name=str(index))
        start.wait()
        return service.transcribe(core.TranscribeRequest(audio, str(index)))

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(run, i) for i in range(6)]
        try:
            assert full.wait(2)
            core.clear_local_whisper_cache()
            assert len(loads) == 2
        finally:
            release.set()
        for future in futures:
            assert future.result().output["segments"]
    assert peak == 2
    assert len(loads) == 6


def test_cancel_while_waiting_and_release_after_failure(monkeypatch, audio, loads):
    configure_gate(monkeypatch, 0)  # clamped to one
    service = get_service()
    request = core.TranscribeRequest(audio, "waiting")
    waiting = threading.Event()
    cancelled = threading.Event()

    def check():
        if cancelled.is_set():
            raise core.TranscribeCancelledError()
        waiting.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with core._WHISPER_INFERENCE_GATE:
            future = pool.submit(service.transcribe, request, cancel_check=check)
            assert waiting.wait(2)
            cancelled.set()
            with pytest.raises(core.TranscribeCancelledError):
                future.result(timeout=1)
            assert not loads

    def fail(self):
        raise RuntimeError("inference failed")

    monkeypatch.setattr(Engine, "segments", fail)
    with pytest.raises(core.TranscribeError) as error:
        service.transcribe(request)
    assert error.value.code == "model_error"
    assert core._WHISPER_INFERENCE_GATE.acquire(blocking=False)
    core._WHISPER_INFERENCE_GATE.release()
