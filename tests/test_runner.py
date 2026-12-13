"""执行器单测：验证 enqueue 提交、事件写库、失败兜底。mock run_pipeline，不真跑流水线。"""

from __future__ import annotations

import pytest

from src.service import runner
from src.service.orchestrator import PipelineEvent
from src.store import TaskStore, TranslationEngineStore
from src.config.config_repository import get_config_provider


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = TaskStore(tmp_path / "t.db")
    monkeypatch.setattr(runner, "_store", s)  # 执行器用临时库
    engines = TranslationEngineStore()
    engines.ensure_default_deepseek()
    engines.update("deepseek", api_key="sk-runner-test", availability="AVAILABLE")
    return s


def _make_task(store) -> str:
    rec = store.create(
        url="http://x/v", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
    )
    return rec.id


def test_recovery_failure_keeps_subtitle_claim_and_never_enqueues(store, monkeypatch):
    from src.service import subtitle_reburn
    task_id = _make_task(store)
    store.update(task_id, status="SUCCESS", progress=100)
    previous, token = store.claim_operation(task_id)
    queued = []
    monkeypatch.setattr(runner, "enqueue_pipeline", queued.append)
    monkeypatch.setattr(subtitle_reburn, "recover_subtitle_publication", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk unavailable")))
    assert runner.recover_interrupted_tasks() == []
    current = store.get(task_id)
    assert current.status == "BURNING"
    assert current.current_step == token
    assert queued == []


def test_enqueue_submits_to_executor(monkeypatch):
    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args):
            submitted.append((fn, args))

    monkeypatch.setattr(runner, "_executor", FakeExecutor())
    runner.enqueue_pipeline("task_x")
    assert submitted[0][0] is runner._run
    assert submitted[0][1] == ("task_x",)


def test_run_writes_progress_and_success(store, monkeypatch):
    tid = _make_task(store)

    def fake_pipeline(params, on_event, **kwargs):
        assert {"plugin_manager", "plugin_plan", "credential_resolver", "legacy_cache"}.issubset(kwargs)
        on_event(PipelineEvent("DOWNLOADING", 10, "DOWNLOADING"))
        on_event(PipelineEvent("TRANSCRIBING", 50, "TRANSCRIBING"))
        on_event(PipelineEvent(
            "SUCCESS", 100, None,
            title="My Video",
            outputs={"video": "/d/output.mp4", "subtitle": "/d/translated.srt"},
        ))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "SUCCESS"
    assert rec.progress == 100
    assert rec.title == "My Video"
    assert rec.output_video == "output.mp4"
    assert rec.output_subtitle == "translated.srt"


def test_run_passes_params_from_record(store, monkeypatch):
    rec = store.create(
        url="http://x/v", source_lang="en", target_lang="ja",
        mode="bilingual", burn="soft", model="medium", engine="deepseek",
    )
    seen = {}

    def fake_pipeline(params, on_event, **kwargs):
        seen["url"] = params.url
        seen["target"] = params.target_lang
        seen["mode"] = params.mode
        seen["burn"] = params.burn
        seen["model"] = params.model
        on_event(PipelineEvent("SUCCESS", 100, None, outputs={}))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(rec.id)

    assert seen == {"url": "http://x/v", "target": "ja", "mode": "bilingual",
                    "burn": "soft", "model": "medium"}


def test_run_failure_persists_failed(store, monkeypatch):
    tid = _make_task(store)

    def boom(params, on_event, **kwargs):
        on_event(PipelineEvent("DOWNLOADING", 5, "DOWNLOADING"))
        on_event(PipelineEvent("FAILED", 5, "DOWNLOADING", error="下载失败", error_code="download_failed"))
        raise RuntimeError("下载失败")

    monkeypatch.setattr(runner, "run_pipeline", boom)
    runner._run(tid)  # 不应抛出

    rec = store.get(tid)
    assert rec.status == "FAILED"
    assert "下载失败" in rec.error
    assert rec.error_code == "download_failed"


def test_run_failure_fallback_when_no_event(store, monkeypatch):
    """run_pipeline 直接抛异常、没发 FAILED 事件时，兜底也要写 FAILED。"""
    tid = _make_task(store)

    def boom(params, on_event, **kwargs):
        raise RuntimeError("意外崩溃")

    monkeypatch.setattr(runner, "run_pipeline", boom)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "FAILED"



def test_run_cancelled_resource_error_marks_resources_missing(store, monkeypatch):
    tid = _make_task(store)

    def cancelled_resource_error(params, on_event, **kwargs):
        store.update(tid, status="CANCELLED", error="用户取消")
        runner.set_cancelled_signal(tid)
        raise runner.ResourceError("源文件缺失", runner.ResourceState.DELETED)

    monkeypatch.setattr(runner, "run_pipeline", cancelled_resource_error)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "CANCELLED"
    assert rec.resource_status == "MISSING"
    assert rec.downgrade_reason == "USER_CLEANED"
    assert rec.downgraded_at is not None


def test_run_cancelled_exception_marks_resources_missing(store, monkeypatch):
    tid = _make_task(store)

    def cancelled_exception(params, on_event, **kwargs):
        store.update(tid, status="CANCELLED", error="用户取消")
        runner.set_cancelled_signal(tid)
        raise RuntimeError("取消时异常")

    monkeypatch.setattr(runner, "run_pipeline", cancelled_exception)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "CANCELLED"
    assert rec.resource_status == "MISSING"
    assert rec.downgrade_reason == "USER_CLEANED"
    assert rec.downgraded_at is not None


def test_run_missing_task_skips(store, monkeypatch):
    called = []
    monkeypatch.setattr(runner, "run_pipeline", lambda *a, **k: called.append(1))
    runner._run("nonexistent")
    assert not called  # 任务不存在时不应调用 run_pipeline


def test_cancel_pipeline_terminates_procs_and_updates_status(store):
    import subprocess
    tid = _make_task(store)
    proc = subprocess.Popen(["sleep", "10"])
    runner.register_process(tid, proc)

    ok = runner.cancel_pipeline(tid)
    assert ok is True
    rec = store.get(tid)
    assert rec.status == "CANCELLED"
    assert rec.error == "用户取消"
    assert rec.resource_status == "MISSING"
    assert rec.downgrade_reason == "USER_CLEANED"
    assert rec.downgraded_at is not None
    proc.wait(timeout=2)
    assert proc.poll() is not None


def test_cancel_pipeline_cleans_up_partial_artifacts(store, tmp_path, monkeypatch):
    tid = _make_task(store)
    store.update(tid, status="BURNING", current_step="BURNING")

    task_dir_path = tmp_path / tid
    task_dir_path.mkdir(parents=True, exist_ok=True)
    (task_dir_path / "source.mp4").write_bytes(b"source_video")
    (task_dir_path / "audio.wav").write_bytes(b"audio_data")
    (task_dir_path / "original.srt").write_bytes(b"original_srt")
    (task_dir_path / "translated.srt").write_bytes(b"translated_srt")
    (task_dir_path / "output.mp4").write_bytes(b"partial_ffmpeg_output")

    monkeypatch.setattr("src.service.asset_resolver.task_dir", lambda t: task_dir_path)

    ok = runner.cancel_pipeline(tid)
    assert ok is True

    # Published outputs are retained; only invocation-owned partial files are removed.
    assert (task_dir_path / "source.mp4").exists()
    assert (task_dir_path / "audio.wav").exists()
    assert (task_dir_path / "original.srt").exists()
    assert (task_dir_path / "translated.srt").exists()
    assert (task_dir_path / "output.mp4").exists()


def test_retry_cancelled_task_clears_signal_and_resumes(store, monkeypatch):
    tid = _make_task(store)
    store.update(
        tid,
        status="CANCELLED",
        error="用户取消",
        resource_status="MISSING",
        downgrade_reason="USER_CLEANED",
        downgraded_at=123456,
    )

    seen_cancellation_state = []

    def fake_pipeline(params, on_event, **kwargs):
        from src.service.orchestrator import is_cancelled_signal
        seen_cancellation_state.append(is_cancelled_signal(params.task_id))
        on_event(PipelineEvent(
            "SUCCESS", 100, None,
            title="Retry Done",
            outputs={"video": "/d/output.mp4", "subtitle": "/d/translated.srt"},
        ))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)

    # Simulate retry resetting status to PENDING and enqueuing directly
    store.update(tid, status="PENDING", progress=0, error=None)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "SUCCESS"
    assert rec.resource_status == "AVAILABLE"
    assert rec.downgrade_reason is None
    assert rec.downgrade_errno is None
    assert rec.downgraded_at is None
    assert seen_cancellation_state == [False]


def test_cancel_retry_success_restores_resource_availability_and_outputs(store, monkeypatch):
    from src.handler.schemas import to_out
    from src.service.task import task_lifecycle

    tid = _make_task(store)
    store.update(tid, status="DOWNLOADING", current_step="DOWNLOADING")

    assert runner.cancel_pipeline(tid) is True
    cancelled = store.get(tid)
    assert cancelled.status == "CANCELLED"
    assert cancelled.resource_status == "MISSING"
    assert cancelled.downgrade_reason == "USER_CLEANED"
    assert cancelled.downgraded_at is not None
    assert to_out(cancelled).outputs is None

    enqueued = []
    retried_out = task_lifecycle.retry_task(
        store=store,
        task_id=tid,
        enqueue_pipeline=enqueued.append,
        to_out=to_out,
    )
    assert enqueued == [tid]
    assert retried_out.status == "PENDING"
    assert retried_out.resourceStatus == "AVAILABLE"
    assert retried_out.downgradeReason is None
    assert retried_out.downgradedAt is None

    def fake_pipeline(params, on_event, **kwargs):
        on_event(PipelineEvent(
            "SUCCESS", 100, None,
            title="Retried Video",
            outputs={"video": "/d/output.mp4", "subtitle": "/d/translated.srt"},
        ))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(tid)

    finished = store.get(tid)
    assert finished.status == "SUCCESS"
    assert finished.resource_status == "AVAILABLE"
    assert finished.downgrade_reason is None
    assert finished.downgrade_errno is None
    assert finished.downgraded_at is None
    out = to_out(finished)
    assert out.resourceStatus == "AVAILABLE"
    assert out.outputs == {
        "video": f"/api/tasks/{tid}/download",
        "subtitle": f"/api/tasks/{tid}/subtitle",
    }


def test_retry_waits_for_cancel_pipeline_cleanup(store, monkeypatch):
    import threading
    from src.handler.schemas import to_out
    from src.service.task import task_lifecycle

    tid = _make_task(store)
    store.update(tid, status="DOWNLOADING", current_step="DOWNLOADING")
    cleanup_started = threading.Event()
    allow_cleanup = threading.Event()

    def blocked_cleanup(task_id):
        cleanup_started.set()
        assert allow_cleanup.wait(timeout=3)

    monkeypatch.setattr(runner, "_cleanup_partial_artifacts", blocked_cleanup)

    cancel_thread = threading.Thread(target=runner.cancel_pipeline, args=(tid,))
    cancel_thread.start()
    assert cleanup_started.wait(timeout=3)

    retry_done = threading.Event()
    retry_result = []
    enqueued = []

    def do_retry():
        retry_result.append(task_lifecycle.retry_task(
            store=store,
            task_id=tid,
            enqueue_pipeline=enqueued.append,
            to_out=to_out,
        ))
        retry_done.set()

    retry_thread = threading.Thread(target=do_retry)
    retry_thread.start()
    assert not retry_done.wait(timeout=0.1)

    allow_cleanup.set()
    cancel_thread.join(timeout=3)
    retry_thread.join(timeout=3)

    assert not cancel_thread.is_alive()
    assert not retry_thread.is_alive()
    assert enqueued == [tid]
    assert retry_result and retry_result[0].status == "PENDING"
    assert retry_result[0].resourceStatus == "AVAILABLE"
    rec = store.get(tid)
    assert rec.status == "PENDING"
    assert rec.is_cancelling == 0
    assert rec.resource_status == "AVAILABLE"
    assert rec.downgrade_reason is None
    assert rec.downgraded_at is None


@pytest.mark.parametrize("exc_factory", [
    lambda: runner.ResourceError("missing", runner.ResourceState.DELETED),
    lambda: runner.PipelineCancelledError("cancelled"),
    lambda: RuntimeError("interrupted by cancel"),
])
def test_stale_cancelled_worker_cannot_downgrade_or_unregister_retried_run(
    store, monkeypatch, exc_factory,
):
    """Old cancelled worker resuming after cancel+retry must not flip MISSING or clear new signal."""
    import subprocess
    import threading
    from unittest.mock import MagicMock
    from src.handler.schemas import to_out
    from src.service import orchestrator
    from src.service.task import task_lifecycle

    tid = _make_task(store)
    worker_started = threading.Event()
    old_worker_observed_cancel = threading.Event()
    allow_old_worker_resume = threading.Event()
    old_proc = MagicMock(spec=subprocess.Popen)
    old_proc.poll.return_value = None
    new_proc = MagicMock(spec=subprocess.Popen)
    new_proc.poll.return_value = None

    def slow_old_pipeline(params, on_event, **kwargs):
        runner.register_process(tid, old_proc)
        worker_started.set()
        cancel_ev = kwargs.get("cancel_event")
        assert cancel_ev is not None
        assert cancel_ev.wait(timeout=3)
        old_worker_observed_cancel.set()
        # Block here while cancel_pipeline finishes and retry_task starts a new generation.
        assert allow_old_worker_resume.wait(timeout=3)
        raise exc_factory()

    monkeypatch.setattr(runner, "run_pipeline", slow_old_pipeline)
    old_worker = threading.Thread(target=runner._run, args=(tid,))
    old_worker.start()
    assert worker_started.wait(timeout=3)

    assert runner.cancel_pipeline(tid) is True
    assert old_worker_observed_cancel.wait(timeout=3)
    cancelled = store.get(tid)
    assert cancelled.status == "CANCELLED"
    assert cancelled.resource_status == "MISSING"
    assert cancelled.is_cancelling == 0

    enqueued = []
    retried = task_lifecycle.retry_task(
        store=store,
        task_id=tid,
        enqueue_pipeline=enqueued.append,
        to_out=to_out,
    )
    assert enqueued == [tid]
    assert retried.status == "PENDING"
    assert retried.resourceStatus == "AVAILABLE"
    new_cancel_event = orchestrator._cancel_events.get(tid)
    assert new_cancel_event is not None
    assert not new_cancel_event.is_set()
    runner.register_process(tid, new_proc)

    try:
        # Resume stale worker through its exception and finally cleanup paths.
        allow_old_worker_resume.set()
        old_worker.join(timeout=3)
        assert not old_worker.is_alive()

        rec = store.get(tid)
        assert rec.status == "PENDING"
        assert rec.resource_status == "AVAILABLE"
        assert rec.downgrade_reason is None
        assert rec.downgraded_at is None
        assert rec.error is None
        assert orchestrator._cancel_events.get(tid) is new_cancel_event
        assert not runner.is_cancelled_signal(tid)
        new_proc.terminate.assert_not_called()

        # Newer run's cancellation signal must still be live and responsive.
        runner.set_cancelled_signal(tid)
        assert new_cancel_event.is_set()
    finally:
        runner.unregister_process(tid, new_proc)
        orchestrator.unregister_cancellation_signal(tid)


def test_retry_waits_when_cancelled_worker_blocks_in_cleanup(store, monkeypatch):
    """Retry must serialize behind a worker's own cancellation cleanup under the task lock."""
    import threading
    from src.handler.schemas import to_out
    from src.service import orchestrator
    from src.service.task import task_lifecycle

    tid = _make_task(store)
    cleanup_entered = threading.Event()
    allow_cleanup_finish = threading.Event()

    def cooperative_cancel(params, on_event, **kwargs):
        raise runner.PipelineCancelledError("cancelled")

    def blocked_cleanup(task_id):
        cleanup_entered.set()
        assert allow_cleanup_finish.wait(timeout=3)

    monkeypatch.setattr(runner, "run_pipeline", cooperative_cancel)
    monkeypatch.setattr(runner, "_cleanup_partial_artifacts", blocked_cleanup)

    worker = threading.Thread(target=runner._run, args=(tid,))
    worker.start()
    assert cleanup_entered.wait(timeout=3)

    retry_done = threading.Event()
    retry_out = []

    def do_retry():
        retry_out.append(task_lifecycle.retry_task(
            store=store,
            task_id=tid,
            enqueue_pipeline=lambda _tid: None,
            to_out=to_out,
        ))
        retry_done.set()

    retry_thread = threading.Thread(target=do_retry)
    retry_thread.start()
    assert not retry_done.wait(timeout=0.1)

    allow_cleanup_finish.set()
    worker.join(timeout=3)
    retry_thread.join(timeout=3)

    assert not worker.is_alive()
    assert not retry_thread.is_alive()
    assert retry_out and retry_out[0].status == "PENDING"
    assert retry_out[0].resourceStatus == "AVAILABLE"
    rec = store.get(tid)
    assert rec.status == "PENDING"
    assert rec.resource_status == "AVAILABLE"
    assert rec.downgrade_reason is None
    assert rec.downgraded_at is None
    assert tid in orchestrator._cancel_events
    assert not runner.is_cancelled_signal(tid)
    orchestrator.unregister_cancellation_signal(tid)


def test_stale_cancelled_orchestrator_cleanup_does_not_delete_retried_files(
    store, tmp_path, monkeypatch,
):
    """Stale worker unwinding through orchestrator.cleanup_unpublished cannot delete retried outputs."""
    import json
    import threading
    from src.handler.schemas import to_out
    from src.plugin_system import PluginCancelled
    from src.service import orchestrator
    from src.service.task import task_lifecycle
    import src.plugins

    tid = _make_task(store)
    tdir = tmp_path / tid
    tdir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(runner, "task_dir", lambda _t: tdir)
    monkeypatch.setattr("src.service.orchestrator.task_dir", lambda _t: tdir)
    monkeypatch.setattr("src.service.asset_resolver.task_dir", lambda _t: tdir)
    store.update(tid, need_subtitle=0, plugin_plan_json=json.dumps({
        "schema_version": 1,
        "slots": {
            "download": {
                "plugin_id": "builtin.ytdlp",
                "implementation_version": "1",
                "config": {"quality": "480p"},
            },
        },
    }))
    monkeypatch.setattr(runner, "ensure_plan", lambda rec, *_a, **_k: rec)

    plugin_started = threading.Event()
    allow_plugin_exit = threading.Event()

    class BlockingPluginManager:
        def run(self, plugin_id, version, request, config, context):
            (request.target_dir / "source.mp4").write_bytes(b"old-partial")
            plugin_started.set()
            assert allow_plugin_exit.wait(timeout=3)
            context.check_cancelled()
            raise PluginCancelled("cancelled")

    monkeypatch.setattr(src.plugins, "get_plugin_manager", lambda: BlockingPluginManager())

    worker = threading.Thread(target=runner._run, args=(tid,))
    worker.start()
    assert plugin_started.wait(timeout=3)

    assert runner.cancel_pipeline(tid) is True
    assert store.get(tid).resource_status == "MISSING"

    task_lifecycle.retry_task(
        store=store,
        task_id=tid,
        enqueue_pipeline=lambda _tid: None,
        to_out=to_out,
    )
    # Simulate retried run writing a fresh source artifact before old worker unwinds.
    retried_source = tdir / "source.mp4"
    retried_source.write_bytes(b"new-retried-video")

    allow_plugin_exit.set()
    worker.join(timeout=3)
    assert not worker.is_alive()

    assert retried_source.exists()
    assert retried_source.read_bytes() == b"new-retried-video"
    rec = store.get(tid)
    assert rec.status == "PENDING"
    assert rec.resource_status == "AVAILABLE"
    assert not runner.is_cancelled_signal(tid)
    orchestrator.unregister_cancellation_signal(tid)


def test_run_does_not_overwrite_cancelled_status(store, monkeypatch):
    tid = _make_task(store)
    store.update(tid, status="CANCELLED", error="用户取消")

    def boom(params, on_event, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "run_pipeline", boom)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "CANCELLED"
    assert rec.error == "用户取消"


def test_run_registration_and_cancel_are_serialized(store, monkeypatch):
    """Cancellation arriving after row-read cannot be cleared by signal registration."""
    import threading

    tid = _make_task(store)
    entered_ensure = threading.Event()
    continue_ensure = threading.Event()
    called = []
    original_ensure = runner.ensure_plan

    def blocking_ensure(*args, **kwargs):
        entered_ensure.set()
        assert continue_ensure.wait(timeout=2)
        return original_ensure(*args, **kwargs)

    def pipeline(params, on_event, **kwargs):
        called.append(True)
        if runner.is_cancelled_signal(tid):
            raise runner.PipelineCancelledError("cancelled")

    monkeypatch.setattr(runner, "ensure_plan", blocking_ensure)
    monkeypatch.setattr(runner, "run_pipeline", pipeline)
    worker = threading.Thread(target=runner._run, args=(tid,))
    worker.start()
    assert entered_ensure.wait(timeout=2)

    cancelled = []
    cancel_worker = threading.Thread(
        target=lambda: cancelled.append(runner.cancel_pipeline(tid))
    )
    cancel_worker.start()
    continue_ensure.set()
    worker.join(timeout=2)
    cancel_worker.join(timeout=2)

    assert not worker.is_alive() and not cancel_worker.is_alive()
    assert cancelled == [True]
    assert store.get(tid).status == "CANCELLED"


def test_plugin_cooperative_cancel_marks_task_cancelled(store, monkeypatch):
    tid = _make_task(store)

    def cooperative_cancel(params, on_event, **kwargs):
        raise runner.PipelineCancelledError("plugin requested cancellation")

    monkeypatch.setattr(runner, "run_pipeline", cooperative_cancel)
    runner._run(tid)

    rec = store.get(tid)
    assert rec.status == "CANCELLED"
    assert rec.error_code == "cancelled"
    assert rec.resource_status == "MISSING"
    assert rec.downgrade_reason == "USER_CLEANED"
    assert rec.downgraded_at is not None


def test_runner_resolves_cookie_path_setting_for_download_plugin(store, monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace

    from src.plugin_system import DownloadResult
    import src.plugins

    tid = _make_task(store)
    cookie_path = tmp_path / "cookies.txt"
    cookie_path.write_text("cookie data")
    monkeypatch.setattr(runner, "settings", SimpleNamespace(cookies_file=cookie_path))
    store.update(tid, need_subtitle=0, plugin_plan_json=json.dumps({
        "schema_version": 1,
        "slots": {
            "download": {
                "plugin_id": "builtin.ytdlp",
                "implementation_version": "1",
                "config": {"quality": "480p", "cookies_ref": "settings:cookies_file"},
            },
        },
    }))

    class Manager:
        def __init__(self):
            self.cookie = None

        def run(self, plugin_id, version, request, config, context):
            self.cookie = context.resolve_credential(config["cookies_ref"])
            output = request.target_dir / "source.mp4"
            output.write_bytes(b"source")
            return DownloadResult(output, title="source")

    manager = Manager()
    monkeypatch.setattr(src.plugins, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(runner, "ensure_plan", lambda rec, *_args: rec)
    runner._run(tid)

    assert manager.cookie == str(cookie_path)
    assert store.get(tid).status == "SUCCESS"


def test_recover_interrupted_tasks_requeues_only_non_terminal(store, monkeypatch):
    running = _make_task(store)
    pending = _make_task(store)
    success = _make_task(store)
    failed = _make_task(store)
    store.update(running, status="TRANSLATING", progress=70, current_step="TRANSLATING")
    store.update(pending, status="PENDING")
    store.update(success, status="SUCCESS", progress=100)
    store.update(failed, status="FAILED", error="boom")

    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args):
            submitted.append((fn, args))

    monkeypatch.setattr(runner, "_executor", FakeExecutor())

    recovered = runner.recover_interrupted_tasks()

    assert set(recovered) == {running, pending}
    assert {args for _, args in submitted} == {(running,), (pending,)}


def test_recover_interrupted_upload_task_fails_when_source_missing(store, tmp_path, monkeypatch):
    """恢复中断的 upload 任务时，如果缺乏有效 source.* 文件（如仅有 .part），直接置为 FAILED 且不入队。"""
    upload_rec = store.create(
        url="clip.mp4", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        source_type="upload", title="clip",
    )
    store.update(upload_rec.id, status="PENDING")

    # 模拟磁盘目录，只留一个半截 .part 文件，没有正式 source.mp4
    tdir = tmp_path / upload_rec.id
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "source.mp4.part").write_bytes(b"half_upload_data")

    monkeypatch.setattr("src.service.asset_resolver.task_dir", lambda tid: tmp_path / tid)

    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args):
            submitted.append((fn, args))

    monkeypatch.setattr(runner, "_executor", FakeExecutor())

    recovered = runner.recover_interrupted_tasks()

    assert upload_rec.id not in recovered
    assert submitted == []

    updated = store.get(upload_rec.id)
    assert updated.status == "FAILED"
    assert updated.error == "上传源文件缺失或损坏"
    assert updated.error_code == "resource_error"


def test_recover_interrupted_replicate_task_is_failed_without_requeue(store, monkeypatch):
    """历史 Replicate 任务不能在服务重启后再次调用已删除的后端。"""
    rec = store.create(
        url="http://x/v", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="soft", model="replicate:tiny", engine="deepseek",
    )
    store.update(rec.id, status="TRANSCRIBING")
    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args):
            submitted.append((fn, args))

    monkeypatch.setattr(runner, "_executor", FakeExecutor())
    assert runner.recover_interrupted_tasks() == []
    assert submitted == []
    updated = store.get(rec.id)
    assert updated.status == "FAILED"
    assert updated.error_code == "REPLICATE_BACKEND_REMOVED"


def test_recover_url_task_cleans_download_temp_files(store, tmp_path, monkeypatch):
    """URL 任务恢复前删除 yt-dlp 临时文件，但保留正式源文件并继续入队。"""
    rec = store.create(
        url="http://x/v", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
    )
    store.update(rec.id, status="DOWNLOADING")

    task_path = tmp_path / rec.id
    task_path.mkdir()
    (task_path / "source.mp4.part").write_bytes(b"partial")
    (task_path / "source.mp4.ytdl").write_text("metadata")
    (task_path / "source.mp4").write_bytes(b"complete")
    monkeypatch.setattr("src.service.asset_resolver.task_dir", lambda tid: tmp_path / tid)

    submitted = []

    class FakeExecutor:
        def submit(self, fn, *args):
            submitted.append((fn, args))

    monkeypatch.setattr(runner, "_executor", FakeExecutor())

    recovered = runner.recover_interrupted_tasks()

    assert recovered == [rec.id]
    assert submitted == [(runner._run, (rec.id,))]
    assert not (task_path / "source.mp4.part").exists()
    assert not (task_path / "source.mp4.ytdl").exists()
    assert (task_path / "source.mp4").exists()


def test_get_executor_dynamic_worker_update(monkeypatch):
    runner.shutdown_executor(wait=True)
    get_config_provider().mutate(
        lambda document: document["business"].update({"pipeline_workers": 3})
    )
    exec1 = runner.get_executor()
    assert exec1._max_workers == 3

    # Redis business config changes rebuild the pool dynamically.
    get_config_provider().mutate(
        lambda document: document["business"].update({"pipeline_workers": 5})
    )
    exec2 = runner.get_executor()
    assert exec2._max_workers == 5
    assert exec2 is not exec1

    runner.shutdown_executor(wait=True)
    assert runner._executor is None


def test_shutdown_executor_clears_state():
    runner.get_executor()
    assert runner._executor is not None
    runner.shutdown_executor(wait=True)
    assert runner._executor is None
    assert runner._current_max_workers == 0


def test_on_event_db_write_throttling(store, monkeypatch):
    tid = _make_task(store)

    update_calls = []
    orig_update = store.update

    def tracked_update(*args, **kwargs):
        update_calls.append((args, kwargs))
        return orig_update(*args, **kwargs)

    monkeypatch.setattr(store, "update", tracked_update)

    def fake_pipeline(params, on_event, **kwargs):
        # DOWNLOADING 1 (status changed -> write)
        on_event(PipelineEvent("DOWNLOADING", 1, "DOWNLOADING"))
        # Duplicate 1 and 1..19 step by 1 -> writes at 3, 5, 7, 9, 11, 13, 15, 17, 19
        on_event(PipelineEvent("DOWNLOADING", 1, "DOWNLOADING"))
        for p in range(2, 20):
            on_event(PipelineEvent("DOWNLOADING", p, "DOWNLOADING"))
        # TRANSCRIBING 20 (status changed with <2% delta -> write)
        on_event(PipelineEvent("TRANSCRIBING", 20, "TRANSCRIBING"))
        # 99 (+79% -> write), then 100 (+1% but progress==100 -> write)
        on_event(PipelineEvent("RENDERING", 99, "RENDERING"))
        on_event(PipelineEvent("RENDERING", 100, "RENDERING"))
        # SUCCESS 100 (terminal & status changed -> write)
        on_event(PipelineEvent("SUCCESS", 100, None, title="Done"))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(tid)

    progress_writes = [
        (kwargs.get("status"), kwargs.get("progress"))
        for _, kwargs in update_calls
        if "progress" in kwargs
    ]
    assert progress_writes == [
        ("DOWNLOADING", 1),
        ("DOWNLOADING", 3),
        ("DOWNLOADING", 5),
        ("DOWNLOADING", 7),
        ("DOWNLOADING", 9),
        ("DOWNLOADING", 11),
        ("DOWNLOADING", 13),
        ("DOWNLOADING", 15),
        ("DOWNLOADING", 17),
        ("DOWNLOADING", 19),
        ("TRANSCRIBING", 20),
        ("RENDERING", 99),
        ("RENDERING", 100),
        ("SUCCESS", 100),
    ]
    assert store.get(tid).status == "SUCCESS"


def test_on_event_persists_current_step_changes_within_same_decade(store, monkeypatch):
    from types import SimpleNamespace

    tid = _make_task(store)

    update_calls = []
    orig_update = store.update

    def tracked_update(*args, **kwargs):
        update_calls.append((args, kwargs))
        return orig_update(*args, **kwargs)

    monkeypatch.setattr(store, "update", tracked_update)

    observed_steps = []

    def fake_pipeline(params, on_event, **kwargs):
        on_event(PipelineEvent("DOWNLOADING", 1, "DOWNLOADING"))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Same status, same 10% decade, same current_step -> throttled
        on_event(PipelineEvent("DOWNLOADING", 2, "DOWNLOADING"))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Same status, same 10% decade, different current_step -> persisted immediately
        on_event(PipelineEvent("DOWNLOADING", 3, "DOWNLOADING:probe"))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Same current_step again -> throttled
        on_event(PipelineEvent("DOWNLOADING", 4, "DOWNLOADING:probe"))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Another current_step change within same decade -> persisted immediately
        on_event(PipelineEvent("DOWNLOADING", 5, "DOWNLOADING:fetch"))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Event double missing current_step attribute stays compatible (changes to None)
        on_event(SimpleNamespace(
            status="DOWNLOADING",
            progress=6,
            title=None,
            error=None,
            error_code=None,
            outputs=None,
            tts_status=None,
            tts_error=None,
        ))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        # Repeated event without current_step in same decade -> throttled
        on_event(SimpleNamespace(
            status="DOWNLOADING",
            progress=7,
            title=None,
            error=None,
            error_code=None,
            outputs=None,
            tts_status=None,
            tts_error=None,
        ))
        observed_steps.append((store.get(tid).progress, store.get(tid).current_step))
        on_event(PipelineEvent("SUCCESS", 100, None, title="Done"))

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(tid)

    assert observed_steps == [
        (1, "DOWNLOADING"),
        (1, "DOWNLOADING"),
        (3, "DOWNLOADING:probe"),
        (3, "DOWNLOADING:probe"),
        (5, "DOWNLOADING:fetch"),
        (6, None),
        (6, None),
    ]
    # 1 immutable snapshot write + 5 progress writes (1, 3, 5, 6, 100).
    assert len(update_calls) == 6
    assert store.get(tid).status == "SUCCESS"


def test_terminate_process_sigkill_fallback(monkeypatch):
    import subprocess
    from unittest.mock import MagicMock

    proc = MagicMock(spec=subprocess.Popen)
    proc.poll.return_value = None
    proc.wait.side_effect = [subprocess.TimeoutExpired(cmd="ffmpeg", timeout=5), None]

    runner._terminate_process(proc, task_id="task_123")

    proc.terminate.assert_called_once()
    proc.kill.assert_called_once()
    assert proc.wait.call_count == 2


def test_cancel_pipeline_cleans_up_partial_artifacts(store, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "task_dir", lambda task_id: tmp_path / task_id)

    tid = _make_task(store)
    tdir = tmp_path / tid
    tdir.mkdir(parents=True, exist_ok=True)

    out_mp4 = tdir / "output.mp4"
    out_mp4.write_text("half mp4 content")
    part_file = tdir / "video.mp4.part"
    part_file.write_text("downloading part")
    tmp_file = tdir / "tmp_burn.srt"
    tmp_file.write_text("tmp srt")
    source_file = tdir / "source.mp4"
    source_file.write_text("valid source video")

    ok = runner.cancel_pipeline(tid)
    assert ok is True

    assert out_mp4.exists()
    assert not part_file.exists()
    assert not tmp_file.exists()
    assert source_file.exists()


def test_run_finally_terminates_procs_and_cleans_artifacts(store, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "task_dir", lambda task_id: tmp_path / task_id)

    tid = _make_task(store)
    tdir = tmp_path / tid
    tdir.mkdir(parents=True, exist_ok=True)

    out_mp4 = tdir / "output.mp4"
    out_mp4.write_text("half mp4 content")

    import subprocess
    from unittest.mock import MagicMock
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.poll.return_value = None

    def fake_pipeline(params, on_event, **kwargs):
        runner.register_process(tid, mock_proc)
        runner.set_cancelled_signal(tid)
        raise runner.PipelineCancelledError("cancelled")

    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    runner._run(tid)

    mock_proc.terminate.assert_called_once()
    assert out_mp4.exists()


def test_import_runner_has_no_db_side_effects_until_get_store(tmp_path):
    import os
    import subprocess
    import sys

    desktop_home = (tmp_path / "isolated_home").resolve()
    db_path = desktop_home / "db" / "app.db"

    env = os.environ.copy()
    env["SUBTRANS_DESKTOP"] = "1"
    env["SUBTRANS_DESKTOP_HOME"] = str(desktop_home)

    script = (
        "from pathlib import Path\n"
        "import src.service.runner as runner\n"
        f"db_path = Path({str(db_path)!r})\n"
        "assert runner._store is None\n"
        "assert not db_path.exists()\n"
        "assert not db_path.parent.exists()\n"
        "store = runner._get_store()\n"
        "assert store.db_path == db_path\n"
        "assert runner._store is store\n"
        "assert db_path.is_file()\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert db_path.is_file()
