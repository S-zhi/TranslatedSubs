"""保留策略后台调度器服务。

定期（默认每小时）或在修改保留配置时，自动执行离线产物清理，
并将上次清理执行时间 lastRunAt 回写到 Redis 业务配置。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from src.store import ProbeStore, TaskStore

logger = logging.getLogger(__name__)

_scheduler_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_cleanup_lock = threading.RLock()
_async_state_lock = threading.Lock()
_async_worker_thread: Optional[threading.Thread] = None
_async_pending = False


def cleanup_lock() -> threading.RLock:
    """返回调度器与手动清理共用的存储清理互斥锁。"""
    return _cleanup_lock


def execute_retention_cleanup(
    store: Optional[TaskStore] = None,
    probes: Optional[ProbeStore] = None,
) -> Optional[object]:
    """根据当前配置的保留天数执行自动清理。"""
    from src.handler import deps
    from src.handler import storage as storage_routes

    with _cleanup_lock:
        ret = storage_routes._load_retention()
        if ret.days is None or ret.days <= 0:
            return None

        task_store = store if store is not None else deps.get_store()
        probe_store = probes if probes is not None else deps.get_probe_store()

        req = storage_routes.CleanupPreviewRequest(
            olderThanDays=ret.days,
            preserveTaskRecords=True,
        )
        res = storage_routes.execute_cleanup(req, task_store, probe_store)

        now_ms = int(time.time() * 1000)
        storage_routes._record_retention_run(now_ms)

        logger.info(
            "保留策略自动清理完成: days=%d, cleaned_task_artifacts=%d, deleted_bytes=%d",
            ret.days,
            len(res.partial),
            res.deletedBytes,
        )
        return res


def _scheduler_loop(check_interval_sec: float = 3600.0) -> None:
    logger.info("保留策略调度器已启动")
    while not _stop_event.is_set():
        try:
            execute_retention_cleanup()
        except Exception as e:
            logger.exception("保留策略自动清理执行异常: %s", e)

        _stop_event.wait(check_interval_sec)


def start_retention_scheduler(check_interval_sec: float = 3600.0) -> None:
    """启动保留策略后台调度线程。"""
    global _scheduler_thread
    if _scheduler_thread is not None and _scheduler_thread.is_alive():
        return
    _stop_event.clear()
    _scheduler_thread = threading.Thread(
        target=_scheduler_loop,
        args=(check_interval_sec,),
        daemon=True,
        name="retention-scheduler",
    )
    _scheduler_thread.start()


def stop_retention_scheduler(timeout_sec: float = 2.0) -> None:
    """请求调度线程退出，并在有限时间内等待调度与异步清理线程结束。"""
    global _scheduler_thread
    _stop_event.set()
    thread = _scheduler_thread
    if thread is not None:
        thread.join(timeout=timeout_sec)
        if thread.is_alive():
            logger.warning(
                "保留策略调度线程在 %.2fs 内未退出，应用将继续关闭",
                timeout_sec,
            )
    with _async_state_lock:
        async_thread = _async_worker_thread
    if async_thread is not None and async_thread is not threading.current_thread():
        async_thread.join(timeout=timeout_sec)
        if async_thread.is_alive():
            logger.warning(
                "保留策略异步清理线程在 %.2fs 内未退出，应用将继续关闭",
                timeout_sec,
            )


def _async_cleanup_worker() -> None:
    """单飞异步清理工作线程；若运行期间收到新触发则合并补跑一轮。"""
    global _async_worker_thread, _async_pending
    current = threading.current_thread()
    try:
        while True:
            try:
                execute_retention_cleanup()
            except Exception as e:
                logger.exception("保留策略异步清理执行异常: %s", e)

            with _async_state_lock:
                if _async_pending:
                    _async_pending = False
                    continue
                if _async_worker_thread is current:
                    _async_worker_thread = None
                return
    finally:
        with _async_state_lock:
            if _async_worker_thread is current:
                _async_worker_thread = None
                _async_pending = False


def trigger_retention_cleanup_async() -> None:
    """异步触发一次保留策略清理；已有异步清理在途时合并为单次待重跑。"""
    global _async_worker_thread, _async_pending
    with _async_state_lock:
        if _async_worker_thread is not None and _async_worker_thread.is_alive():
            _async_pending = True
            return
        _async_pending = False
        thread = threading.Thread(
            target=_async_cleanup_worker,
            daemon=True,
            name="retention-cleanup-async",
        )
        _async_worker_thread = thread
        thread.start()
