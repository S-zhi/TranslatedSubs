"""SQLite 存储的共用底座。

ProbeStore 与 TaskStore 原来各写了一份：建目录、开连接（WAL +
busy_timeout）、毫秒时间戳、url 的 sha256 短哈希。改一处要改两处，
所以只留一份在这里，两个 store 都继承它。
"""

from __future__ import annotations

import hashlib
import os
import random
import sqlite3
import threading
import time
from pathlib import Path


def now_ms() -> int:
    """当前时间的 epoch 毫秒。"""
    return int(time.time() * 1000)


def calc_url_hash(url: str) -> str:
    """url 的 sha256 前 16 位十六进制字符，用作去重键。"""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


_MAX_IDLE = 2


def _file_identity(path: str) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_dev, stat.st_ino


class _FilePool:
    def __init__(self, path: str, identity: tuple[int, int] | None):
        self.path = path
        self.identity = identity
        self.idle: list[_PooledConnection] = []


class _ConnectionPool(threading.local):
    def __init__(self):
        self.files: dict[str, _FilePool] = {}


_pool = _ConnectionPool()


def _reset_after_fork() -> None:
    _pool.files.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


class _PooledConnection(sqlite3.Connection):
    """退出上下文即归还，调用方不能再使用该连接。"""

    _owner: _FilePool | None = None

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()

    def close(self) -> None:
        owner = self._owner
        if owner is None:
            return
        # 文件已替换、跨线程或 fork 后，都不能归还到另一个池。
        if _pool.files.get(owner.path) is not owner or len(owner.idle) >= _MAX_IDLE:
            super().close()
            self._owner = None
            return
        self._owner = None
        try:
            if self.in_transaction:
                self.rollback()
        except BaseException:
            super().close()
            raise
        owner.idle.append(self)


class SqliteStore:
    """SQLite 单文件存储的共用部分：建目录、线程内复用连接、建表钩子。

    子类只负责自己的建表 SQL 与增删改查；连接行为（WAL +
    busy_timeout，便于多进程并发）由这里统一管。
    """

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        path = os.path.realpath(self.db_path)
        owner = _pool.files.get(path)
        if owner is not None:
            if owner.identity != _file_identity(path):
                del _pool.files[path]
                while owner.idle:
                    sqlite3.Connection.close(owner.idle.pop())
                owner = None
            elif owner.idle:
                conn = owner.idle.pop()
                conn._owner = owner
                return conn

        deadline = time.monotonic() + 10
        while True:
            conn = None
            try:
                conn = sqlite3.connect(self.db_path, timeout=10, factory=_PooledConnection)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA busy_timeout=10000")
                if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    conn.execute("PRAGMA journal_mode=WAL")
                if owner is None:
                    owner = _FilePool(path, _file_identity(path))
                    if owner.identity is not None:
                        _pool.files[path] = owner
                conn._owner = owner
                return conn
            except BaseException as exc:
                if conn is not None:
                    sqlite3.Connection.close(conn)
                # 并发切换 WAL 可能不等 busy_timeout 就返回 SQLITE_BUSY。
                if not isinstance(exc, sqlite3.OperationalError) or str(exc).lower() not in (
                    "database is locked", "database is busy",
                ):
                    raise
                if time.monotonic() >= deadline:
                    raise
                time.sleep(random.uniform(0.01, 0.05))

    def _init_schema(self) -> None:
        """建表与轻量迁移，由子类实现各自的表结构。"""
        raise NotImplementedError
