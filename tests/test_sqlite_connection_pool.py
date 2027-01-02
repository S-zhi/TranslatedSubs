"""SQLite 连接复用、事务边界和文件替换。"""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from threading import Barrier

import pytest

from src.store import TaskStore


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "app.db")


def _create(store):
    return store.create(
        url="https://example.com/v", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
    )


def test_get_and_list_reuse_connection(store):
    task = _create(store)
    queries = []
    with store._connect() as conn:
        conn.set_trace_callback(queries.append)
    try:
        for _ in range(3):
            assert store.get(task.id) == task
            assert store.list() == [task]
    finally:
        with store._connect() as reused:
            reused.set_trace_callback(None)
            assert reused is conn
    assert sum(sql.lstrip().upper().startswith("SELECT") for sql in queries) == 6


def test_transaction_boundaries(store):
    task = _create(store)
    sql = "UPDATE tasks SET progress = ? WHERE id = ?"
    with store._connect() as conn:
        conn.execute(sql, (10, task.id))
    with pytest.raises(ValueError):
        with store._connect() as conn:
            conn.execute(sql, (20, task.id))
            raise ValueError
    assert store.get(task.id).progress == 10

    with closing(store._connect()) as conn, conn:
        conn.execute(sql, (30, task.id))
    with closing(store._connect()) as conn:
        conn.execute(sql, (40, task.id))
    with store._connect() as reused:
        assert reused is conn
        assert not reused.in_transaction
    assert store.get(task.id).progress == 30


def test_recreate_deleted_database(store):
    old = _create(store)
    path = store.db_path
    for suffix in ("", "-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)

    recreated = TaskStore(path)
    assert recreated.get(old.id) is None
    new = _create(recreated)
    assert store.list() == [new]


def test_replace_database(store, tmp_path):
    replacement = tmp_path / "replacement.db"
    new = _create(store)
    # backup 将 WAL 中的数据也写进替换文件。
    with store._connect() as source, closing(sqlite3.connect(replacement)) as dest:
        source.backup(dest)
    old = _create(store)
    # 替换单个主文件之前，先清空旧库的 WAL，避免 SQLite 回放旧日志。
    with store._connect() as conn:
        assert conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    os.replace(replacement, store.db_path)
    assert store.get(old.id) is None
    assert store.list() == [new]


def test_late_release_after_recreation(store):
    path = store.db_path
    with store._connect() as borrowed:
        for suffix in ("", "-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        fresh = _create(TaskStore(path))
    with pytest.raises(sqlite3.ProgrammingError):
        borrowed.execute("SELECT 1")
    assert store.list() == [fresh]


def test_thread_local_connections(store):
    start = Barrier(4, timeout=10)

    def run(worker):
        with store._connect() as first:
            start.wait()
        ids = []
        for _ in range(10):
            task = _create(store)
            store.update(task.id, progress=worker)
            assert store.get(task.id).progress == worker
            ids.append(task.id)
        with store._connect() as last:
            assert last is first
        return first, ids

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(run, range(1, 5)))
    assert len({conn for conn, _ in results}) == 4
    expected = {
        task_id: worker
        for worker, (_, ids) in enumerate(results, 1)
        for task_id in ids
    }
    assert len(expected) == 40
    assert {task.id: task.progress for task in store.list(limit=50)} == expected


def test_nested_connections_and_idle_limit(store):
    with ExitStack() as stack:
        connections = [stack.enter_context(store._connect()) for _ in range(4)]
        assert len(set(connections)) == 4
        for conn in connections:
            assert conn.execute("SELECT 1").fetchone()[0] == 1

    with ExitStack() as stack:
        borrowed = [stack.enter_context(store._connect()) for _ in range(4)]
        assert len(set(borrowed).intersection(connections)) == 2
        for extra in set(connections).difference(borrowed):
            with pytest.raises(sqlite3.ProgrammingError):
                extra.execute("SELECT 1")


@pytest.mark.skipif(not hasattr(os, "fork"), reason="requires fork")
def test_child_does_not_reuse_parent_connection(store):
    with store._connect() as parent:
        pass
    pid = os.fork()
    if pid == 0:
        try:
            with store._connect() as child:
                assert child is not parent
                assert child.execute("SELECT 1").fetchone()[0] == 1
        except BaseException:
            os._exit(1)
        os._exit(0)
    assert os.waitpid(pid, 0) == (pid, 0)
    with store._connect() as again:
        assert again is parent
