"""Retention scheduler unit tests.
"""

from __future__ import annotations

import threading
import time
import pytest

from src.config import AUDIO_FILENAME, ORIGINAL_SRT, OUTPUT_VIDEO, SOURCE_VIDEO_STEM, TRANSLATED_SRT
from src.handler import deps
from src.handler import storage as storage_routes
from src.service import retention_scheduler
from src.service.retention_scheduler import (
    execute_retention_cleanup,
    start_retention_scheduler,
    stop_retention_scheduler,
    trigger_retention_cleanup_async,
)
from src.store import ProbeStore, TaskStore


def test_execute_retention_cleanup_when_none_or_zero(tmp_path, monkeypatch):
    db_p = tmp_path / "test.db"
    store = TaskStore(db_p)
    probe_store = ProbeStore(db_p)

    monkeypatch.setattr(storage_routes, "_retention_path", lambda: tmp_path / ".retention.json")

    # Explicitly configured unlimited retention -> no cleanup performed.
    storage_routes._save_retention(
        storage_routes.RetentionOut(days=None, updatedAt=int(time.time() * 1000))
    )
    res = execute_retention_cleanup(store, probe_store)
    assert res is None


def test_retention_defaults_to_30_days(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_routes, "_retention_path", lambda: tmp_path / ".retention.json")

    ret = storage_routes._load_retention()

    assert ret.days == 30


def test_execute_retention_cleanup_deletes_expired_and_updates_last_run(tmp_path, monkeypatch):
    db_p = tmp_path / "test.db"
    store = TaskStore(db_p)
    probe_store = ProbeStore(db_p)

    monkeypatch.setattr(storage_routes, "_retention_path", lambda: tmp_path / ".retention.json")
    def fake_dir(tid: str):
        return tmp_path / tid
    monkeypatch.setattr(storage_routes, "task_dir", fake_dir)

    # Set retention days = 30
    storage_routes._save_retention(storage_routes.RetentionOut(days=30, updatedAt=int(time.time() * 1000)))

    # Create old expired task (10 days old)
    rec_old = store.create(
        url="https://example.com/v1",
        source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek", title="old_task",
    )
    past_ms = int((time.time() - 31 * 86400) * 1000)
    store.update(rec_old.id, created_at=past_ms, updated_at=past_ms, status="SUCCESS")
    d_old = tmp_path / rec_old.id
    d_old.mkdir(parents=True, exist_ok=True)
    (d_old / f"{SOURCE_VIDEO_STEM}.mp4").write_bytes(b"\0" * 1024)
    (d_old / AUDIO_FILENAME).write_bytes(b"\0" * 256)
    (d_old / ORIGINAL_SRT).write_bytes(b"\0" * 64)
    (d_old / TRANSLATED_SRT).write_bytes(b"\0" * 64)
    (d_old / OUTPUT_VIDEO).write_bytes(b"\0" * 512)
    (d_old / "extra.json").write_bytes(b"{}")

    # Create fresh task (29 days old)
    rec_new = store.create(
        url="https://example.com/v2",
        source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek", title="new_task",
    )
    fresh_ms = int((time.time() - 29 * 86400) * 1000)
    store.update(rec_new.id, created_at=fresh_ms, updated_at=fresh_ms, status="SUCCESS")
    d_new = tmp_path / rec_new.id
    d_new.mkdir(parents=True, exist_ok=True)
    (d_new / f"{SOURCE_VIDEO_STEM}.mp4").write_bytes(b"\0" * 512)

    # Create running task (31 days old) - should be skipped
    rec_run = store.create(
        url="https://example.com/v3",
        source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek", title="running_task",
    )
    store.update(rec_run.id, created_at=past_ms, updated_at=past_ms, status="TRANSCRIBING")
    d_run = tmp_path / rec_run.id
    d_run.mkdir(parents=True, exist_ok=True)
    (d_run / f"{SOURCE_VIDEO_STEM}.mp4").write_bytes(b"\0" * 2048)

    res = execute_retention_cleanup(store, probe_store)

    assert res is not None
    assert res.deletedTasks == 0
    assert len(res.partial) == 1
    updated_old = store.get(rec_old.id)
    assert updated_old is not None
    assert updated_old.status == "SUCCESS"
    assert updated_old.resource_status == "MISSING"
    assert updated_old.downgrade_reason == "USER_CLEANED"
    assert not d_old.exists()

    assert store.get(rec_new.id) is not None
    assert d_new.exists()

    assert store.get(rec_run.id) is not None
    assert d_run.exists()

    # Check retention json updated with lastRunAt
    ret = storage_routes._load_retention()
    assert ret.days == 30
    assert ret.lastRunAt is not None
    assert ret.lastRunAt > 0


def test_retention_cleanup_preserves_probe_records(tmp_path, monkeypatch):
    db_p = tmp_path / "test.db"
    store = TaskStore(db_p)
    probe_store = ProbeStore(db_p)

    monkeypatch.setattr(storage_routes, "_retention_path", lambda: tmp_path / ".retention.json")
    monkeypatch.setattr("src.store.probe_store._now_ms", lambda: int((time.time() - 31 * 86400) * 1000))
    probe_store.record(url="https://example.com/old", ok=True)
    storage_routes._save_retention(storage_routes.RetentionOut(days=30))

    result = execute_retention_cleanup(store, probe_store)

    assert result is not None
    assert result.deletedProbeRecords == 0
    assert len(probe_store.list()) == 1


def test_start_retention_scheduler(tmp_path):
    start_retention_scheduler(check_interval_sec=3600.0)
    assert retention_scheduler._scheduler_thread is not None
    assert retention_scheduler._scheduler_thread.is_alive()
    stop_retention_scheduler()
    assert not retention_scheduler._scheduler_thread.is_alive()


def test_stop_retention_scheduler_without_thread_is_safe(monkeypatch, caplog):
    monkeypatch.setattr(retention_scheduler, "_scheduler_thread", None)
    with caplog.at_level("WARNING", logger="src.service.retention_scheduler"):
        stop_retention_scheduler()
    assert caplog.records == []


def test_start_retention_scheduler_is_idempotent(monkeypatch, caplog):
    cleanup_entered = threading.Event()
    monkeypatch.setattr(
        retention_scheduler,
        "execute_retention_cleanup",
        lambda *_args, **_kwargs: cleanup_entered.set(),
    )
    stop_retention_scheduler()

    try:
        start_retention_scheduler(check_interval_sec=3600.0)
        assert cleanup_entered.wait(timeout=5.0)
        first_thread = retention_scheduler._scheduler_thread
        assert first_thread is not None and first_thread.is_alive()

        start_retention_scheduler(check_interval_sec=3600.0)
        assert retention_scheduler._scheduler_thread is first_thread
        assert first_thread.is_alive()

        with caplog.at_level("WARNING", logger="src.service.retention_scheduler"):
            stop_retention_scheduler()
        assert not first_thread.is_alive()
        assert caplog.records == []
    finally:
        stop_retention_scheduler()


def test_stop_retention_scheduler_timeout_logs_warning_and_exits_after_unblock(
    monkeypatch, caplog
):
    entered = threading.Event()
    release = threading.Event()

    def blocked_cleanup(*_args, **_kwargs):
        entered.set()
        release.wait(timeout=5.0)
        return None

    monkeypatch.setattr(retention_scheduler, "execute_retention_cleanup", blocked_cleanup)
    stop_retention_scheduler()

    thread = None
    try:
        start_retention_scheduler(check_interval_sec=3600.0)
        assert entered.wait(timeout=5.0)
        thread = retention_scheduler._scheduler_thread
        assert thread is not None and thread.is_alive()

        with caplog.at_level("WARNING", logger="src.service.retention_scheduler"):
            stop_retention_scheduler(timeout_sec=0.05)

        assert retention_scheduler._stop_event.is_set()
        assert thread.is_alive()
        assert any("保留策略调度线程" in record.message for record in caplog.records)

        release.set()
        thread.join(timeout=5.0)
        assert not thread.is_alive()
    finally:
        release.set()
        if thread is not None:
            thread.join(timeout=5.0)


def test_normal_api_lifespan_starts_and_stops_real_retention_scheduler(
    monkeypatch, caplog
):
    import importlib
    from fastapi.testclient import TestClient

    app_module = importlib.import_module("src.handler.app")
    cleanup_entered = threading.Event()

    class FakeManager:
        def start_warmup(self):
            return False

        def cancel_warmup(self):
            return True

    monkeypatch.delenv("SUBTRANS_DESKTOP", raising=False)
    monkeypatch.setattr(app_module, "initialize_config_document", lambda: None)
    monkeypatch.setattr(app_module, "get_store", lambda: object())
    monkeypatch.setattr(app_module.tasks, "scan_missing_terminal", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(app_module, "get_translation_model_manager", lambda: FakeManager())
    monkeypatch.setattr(app_module, "recover_interrupted_tasks", lambda: [])
    monkeypatch.setattr(app_module, "start_config_subscription", lambda: None)
    monkeypatch.setattr(app_module, "stop_config_subscription", lambda: None)
    monkeypatch.setattr(app_module, "get_probe_store", lambda: object())
    monkeypatch.setattr(app_module, "start_startup_probe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(app_module, "stop_startup_probe", lambda: None)
    monkeypatch.setattr(app_module, "shutdown_executor", lambda **_kwargs: None)
    monkeypatch.setattr(
        retention_scheduler,
        "execute_retention_cleanup",
        lambda *_args, **_kwargs: cleanup_entered.set(),
    )

    stop_retention_scheduler()
    thread = None
    try:
        with caplog.at_level("WARNING", logger="src.service.retention_scheduler"):
            with TestClient(app_module.create_app()) as client:
                assert cleanup_entered.wait(timeout=5.0)
                thread = retention_scheduler._scheduler_thread
                assert thread is not None
                assert thread.is_alive()
                assert client.get("/api/health").status_code == 200

        assert thread is not None
        assert not thread.is_alive()
        assert retention_scheduler._stop_event.is_set()
        assert caplog.records == []
    finally:
        stop_retention_scheduler()


def test_execute_retention_cleanup_reuses_deps_singleton_stores(tmp_path, monkeypatch):
    db_p = tmp_path / "singleton.db"
    singleton_store = TaskStore(db_p)
    singleton_probes = ProbeStore(db_p)

    storage_routes._save_retention(storage_routes.RetentionOut(days=30))
    monkeypatch.setattr(deps, "get_store", lambda: singleton_store)
    monkeypatch.setattr(deps, "get_probe_store", lambda: singleton_probes)

    seen: list[tuple[TaskStore, ProbeStore]] = []

    def fake_execute_cleanup(body, store, probes):
        seen.append((store, probes))
        return storage_routes.CleanupResponse(
            deletedTasks=0,
            deletedBytes=0,
            skippedTasks=[],
            partial=[],
            deletedProbeRecords=0,
        )

    monkeypatch.setattr(storage_routes, "execute_cleanup", fake_execute_cleanup)

    execute_retention_cleanup()
    execute_retention_cleanup()

    assert seen == [
        (singleton_store, singleton_probes),
        (singleton_store, singleton_probes),
    ]


def test_trigger_retention_cleanup_async_coalesces_without_concurrency(tmp_path, monkeypatch):
    db_p = tmp_path / "coalesce.db"
    singleton_store = TaskStore(db_p)
    singleton_probes = ProbeStore(db_p)

    storage_routes._save_retention(storage_routes.RetentionOut(days=30))
    monkeypatch.setattr(deps, "get_store", lambda: singleton_store)
    monkeypatch.setattr(deps, "get_probe_store", lambda: singleton_probes)

    first_entered = threading.Event()
    allow_first_finish = threading.Event()
    state_guard = threading.Lock()
    active = 0
    max_active = 0
    call_count = 0

    def fake_execute_cleanup(body, store, probes):
        nonlocal active, max_active, call_count
        with state_guard:
            call_count += 1
            current_call = call_count
            active += 1
            max_active = max(max_active, active)
        try:
            if current_call == 1:
                first_entered.set()
                assert allow_first_finish.wait(timeout=5.0)
            return storage_routes.CleanupResponse(
                deletedTasks=0,
                deletedBytes=0,
                skippedTasks=[],
                partial=[],
                deletedProbeRecords=0,
            )
        finally:
            with state_guard:
                active -= 1

    monkeypatch.setattr(storage_routes, "execute_cleanup", fake_execute_cleanup)

    trigger_retention_cleanup_async()
    assert first_entered.wait(timeout=5.0)

    # 首个异步清理执行期间连续触发 4 次，均应合并为单次待重跑且不派生新线程
    for _ in range(4):
        trigger_retention_cleanup_async()

    async_threads = [
        t for t in threading.enumerate()
        if t.name == "retention-cleanup-async" and t.is_alive()
    ]
    assert len(async_threads) == 1

    worker = retention_scheduler._async_worker_thread
    allow_first_finish.set()
    assert worker is not None
    worker.join(timeout=5.0)
    assert not worker.is_alive()

    assert max_active == 1
    assert call_count == 2


def test_trigger_retention_cleanup_async_resets_pending_after_exception(tmp_path, monkeypatch):
    db_p = tmp_path / "async_err.db"
    singleton_store = TaskStore(db_p)
    singleton_probes = ProbeStore(db_p)

    storage_routes._save_retention(storage_routes.RetentionOut(days=30))
    monkeypatch.setattr(deps, "get_store", lambda: singleton_store)
    monkeypatch.setattr(deps, "get_probe_store", lambda: singleton_probes)

    first_entered = threading.Event()
    allow_first_finish = threading.Event()
    calls = 0

    def flaky_execute_cleanup(body, store, probes):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_entered.set()
            assert allow_first_finish.wait(timeout=5.0)
            raise RuntimeError("boom")
        return storage_routes.CleanupResponse(
            deletedTasks=0,
            deletedBytes=0,
            skippedTasks=[],
            partial=[],
            deletedProbeRecords=0,
        )

    monkeypatch.setattr(storage_routes, "execute_cleanup", flaky_execute_cleanup)

    trigger_retention_cleanup_async()
    assert first_entered.wait(timeout=5.0)
    trigger_retention_cleanup_async()
    worker = retention_scheduler._async_worker_thread
    allow_first_finish.set()
    assert worker is not None
    worker.join(timeout=5.0)

    assert calls == 2
    assert retention_scheduler._async_pending is False
    assert retention_scheduler._async_worker_thread is None


def test_manual_cleanup_waits_for_retention_cleanup_lock(tmp_path, monkeypatch):
    db_p = tmp_path / "mutex.db"
    store = TaskStore(db_p)
    probe_store = ProbeStore(db_p)
    storage_routes._save_retention(storage_routes.RetentionOut(days=30))

    auto_entered = threading.Event()
    release_auto = threading.Event()
    events: list[str] = []
    guard = threading.Lock()
    active = 0
    max_active = 0

    def fake_execute_cleanup(body, _store, _probes):
        nonlocal active, max_active
        kind = "auto" if body.preserveTaskRecords else "manual"
        with guard:
            active += 1
            max_active = max(max_active, active)
            events.append(f"{kind}_start")
        try:
            if kind == "auto":
                auto_entered.set()
                assert release_auto.wait(timeout=5.0)
            return storage_routes.CleanupResponse(
                deletedTasks=0,
                deletedBytes=0,
                skippedTasks=[],
                partial=[],
                deletedProbeRecords=0,
            )
        finally:
            with guard:
                events.append(f"{kind}_end")
                active -= 1

    monkeypatch.setattr(storage_routes, "execute_cleanup", fake_execute_cleanup)

    auto_thread = threading.Thread(
        target=execute_retention_cleanup,
        args=(store, probe_store),
    )
    auto_thread.start()
    assert auto_entered.wait(timeout=5.0)

    manual_thread = threading.Thread(
        target=storage_routes.cleanup,
        args=(storage_routes.CleanupPreviewRequest(taskIds=[]), store, probe_store),
    )
    manual_thread.start()
    time.sleep(0.05)
    with guard:
        assert events == ["auto_start"]

    release_auto.set()
    auto_thread.join(timeout=5.0)
    manual_thread.join(timeout=5.0)

    assert max_active == 1
    assert events == ["auto_start", "auto_end", "manual_start", "manual_end"]


def test_concurrent_manual_and_retention_cleanup_no_race_exception(tmp_path, monkeypatch):
    db_p = tmp_path / "race.db"
    store = TaskStore(db_p)
    probe_store = ProbeStore(db_p)

    monkeypatch.setattr(storage_routes, "task_dir", lambda tid: tmp_path / tid)
    storage_routes._save_retention(storage_routes.RetentionOut(days=30))

    past_ms = int((time.time() - 31 * 86400) * 1000)
    expired_ids: list[str] = []
    for idx in range(5):
        rec = store.create(
            url=f"https://example.com/v_{idx}",
            source_lang="en",
            target_lang="zh-CN",
            mode="mono",
            burn="hard",
            model="small",
            engine="deepseek",
            title=f"old_{idx}",
        )
        store.update(rec.id, created_at=past_ms, updated_at=past_ms, status="SUCCESS")
        d = tmp_path / rec.id
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{SOURCE_VIDEO_STEM}.mp4").write_bytes(b"\0" * 512)
        (d / OUTPUT_VIDEO).write_bytes(b"\0" * 512)
        expired_ids.append(rec.id)

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def run_auto():
        try:
            barrier.wait(timeout=5.0)
            execute_retention_cleanup(store, probe_store)
        except BaseException as exc:  # pragma: no cover - 仅失败时记录
            errors.append(exc)

    def run_manual():
        try:
            barrier.wait(timeout=5.0)
            storage_routes.cleanup(
                storage_routes.CleanupPreviewRequest(
                    olderThanDays=30,
                    preserveTaskRecords=True,
                ),
                store,
                probe_store,
            )
        except BaseException as exc:  # pragma: no cover - 仅失败时记录
            errors.append(exc)

    t1 = threading.Thread(target=run_auto)
    t2 = threading.Thread(target=run_manual)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert errors == []
    for tid in expired_ids:
        assert not (tmp_path / tid).exists()
        rec = store.get(tid)
        assert rec is not None
        assert rec.resource_status == "MISSING"
