"""任务存储（SQLite）单测。"""

from __future__ import annotations

import time
import sqlite3

import pytest

from src.store import (
    RESOURCE_STATUS_AVAILABLE,
    RESOURCE_STATUS_MISSING,
    TaskRecord,
    TaskStore,
)


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "app.db")


def _create(store, **over):
    fields = dict(
        url="http://x/v",
        source_lang="auto",
        target_lang="zh-CN",
        mode="mono",
        burn="hard",
        model="small",
        engine="deepseek",
    )
    fields.update(over)
    return store.create(**fields)


def test_create_defaults(store):
    rec = _create(store)
    assert rec.id.startswith("task_")
    assert rec.status == "PENDING"
    assert rec.progress == 0
    assert rec.created_at > 0
    assert rec.created_at == rec.updated_at


def test_is_cancelling_defaults_to_false_and_round_trips(store):
    rec = _create(store)
    assert rec.is_cancelling == 0
    updated = store.update(rec.id, is_cancelling=1)
    assert updated.is_cancelling == 1
    assert TaskStore(store.db_path).get(rec.id).is_cancelling == 1



def test_get_roundtrip(store):
    rec = _create(store)
    got = store.get(rec.id)
    assert got is not None
    assert got == rec  # dataclass 相等


def test_create_defaults_source_type_url(store):
    rec = _create(store)
    assert rec.source_type == "url"


def test_create_upload_persists_source_type_and_title(store):
    rec = _create(store, source_type="upload", title="my clip")
    got = store.get(rec.id)
    assert got.source_type == "upload"
    assert got.title == "my clip"


def test_get_missing(store):
    assert store.get("nope") is None


def test_list_newest_first(store):
    a = _create(store)
    time.sleep(0.002)
    b = _create(store)
    ids = [r.id for r in store.list()]
    assert ids[0] == b.id and ids[1] == a.id


def test_list_pagination_limit_and_offset(store):
    recs = []
    for _ in range(5):
        recs.append(_create(store))
        time.sleep(0.001)

    # 全部正序的倒排列表 (最新到最老): recs[4], recs[3], recs[2], recs[1], recs[0]
    expected_ids = [r.id for r in reversed(recs)]

    p1 = store.list(limit=2, offset=0)
    assert [r.id for r in p1] == expected_ids[:2]

    p2 = store.list(limit=2, offset=2)
    assert [r.id for r in p2] == expected_ids[2:4]

    p3 = store.list(limit=2, offset=4)
    assert [r.id for r in p3] == expected_ids[4:]


def test_list_cursor_before_and_after(store):
    recs = []
    for _ in range(5):
        recs.append(_create(store))
        time.sleep(0.002)

    # recs: [r0, r1, r2, r3, r4], store.list() 返回 [r4, r3, r2, r1, r0]
    mid = recs[2]

    # before_id: 早于 r2 (更早创建) -> [r1, r0]
    older = store.list(before_id=mid.id)
    assert [r.id for r in older] == [recs[1].id, recs[0].id]

    # after_id: 晚于 r2 (更晚创建) -> [r4, r3]
    newer = store.list(after_id=mid.id)
    assert [r.id for r in newer] == [recs[4].id, recs[3].id]

    # 不存在的 id 游标返回空
    assert store.list(before_id="task_nonexistent") == []
    assert store.list(after_id="task_nonexistent") == []


def test_update_partial(store):
    rec = _create(store)
    before = rec.updated_at
    time.sleep(0.002)
    updated = store.update(rec.id, status="TRANSCRIBING", progress=42, current_step="TRANSCRIBING")
    assert updated.status == "TRANSCRIBING"
    assert updated.progress == 42
    assert updated.current_step == "TRANSCRIBING"
    assert updated.updated_at > before
    # url 等未传字段保持不变
    assert updated.url == rec.url


def test_update_outputs_and_title(store):
    rec = _create(store)
    updated = store.update(
        rec.id, status="SUCCESS", progress=100,
        title="My Video", output_video="/d/output.mp4", output_subtitle="/d/translated.srt",
    )
    assert updated.title == "My Video"
    assert updated.output_video == "/d/output.mp4"
    assert updated.output_subtitle == "/d/translated.srt"


def test_update_ignores_unknown_field(store):
    rec = _create(store)
    updated = store.update(rec.id, bogus="x", progress=5)
    assert updated.progress == 5
    assert not hasattr(updated, "bogus")


def test_update_missing_returns_none(store):
    assert store.update("nope", progress=1) is None


def test_delete(store):
    rec = _create(store)
    assert store.delete(rec.id) is True
    assert store.get(rec.id) is None
    assert store.delete(rec.id) is False


def test_persistence_across_instances(tmp_path):
    path = tmp_path / "app.db"
    s1 = TaskStore(path)
    rec = _create(s1)
    s2 = TaskStore(path)  # 新实例读同一文件
    assert s2.get(rec.id) == rec


# ---------- resource_status 字段（issue #22） ----------

def test_resource_status_default_available(store):
    """新创建的任务默认是 AVAILABLE（资源还在）。"""
    rec = _create(store)
    assert rec.resource_status == RESOURCE_STATUS_AVAILABLE


def test_resource_status_round_trip(store):
    """resource_status 写入后可读回，模拟服务重启场景。"""
    rec = _create(store)
    updated = store.update(rec.id, resource_status=RESOURCE_STATUS_MISSING, error="资源已删除")
    assert updated.resource_status == RESOURCE_STATUS_MISSING
    assert updated.error == "资源已删除"

    # 重新打开 store 模拟重启
    s2 = TaskStore(store.db_path)
    got = s2.get(rec.id)
    assert got is not None
    assert got.resource_status == RESOURCE_STATUS_MISSING
    assert got.error == "资源已删除"


def test_resource_status_migration_adds_column(tmp_path):
    """旧库没有 resource_status 列时，初始化应补上并默认 AVAILABLE。"""
    import sqlite3

    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    # 旧版表结构（没有 resource_status、source_type、need_subtitle 之外最新列的子集）
    conn.execute(
        """
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            source_lang TEXT NOT NULL,
            target_lang TEXT NOT NULL,
            mode TEXT NOT NULL,
            burn TEXT NOT NULL,
            model TEXT NOT NULL,
            engine TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'url',
            need_subtitle INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL,
            progress INTEGER NOT NULL,
            current_step TEXT,
            title TEXT,
            error TEXT,
            output_video TEXT,
            output_subtitle TEXT,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO tasks (id, url, source_lang, target_lang, mode, burn, model, engine, "
        "status, progress, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "task_legacy1", "http://x/v", "auto", "zh-CN", "mono", "hard", "small", "deepseek",
            "SUCCESS", 100, 0, 0,
        ),
    )
    conn.commit()
    conn.close()

    # 触发迁移
    s = TaskStore(db_path)
    rec = s.get("task_legacy1")
    assert rec is not None
    assert rec.resource_status == RESOURCE_STATUS_AVAILABLE
    assert rec.status == "SUCCESS"  # 其它字段保持不变
    assert rec.tts_enabled == 0
    assert rec.tts_status == "DISABLED"


def test_downgrade_audit_round_trip(store):
    rec = _create(store)
    now = int(time.time() * 1000)
    updated = store.update(
        rec.id,
        resource_status=RESOURCE_STATUS_MISSING,
        downgrade_reason="USER_CLEANED",
        downgraded_at=now,
    )
    assert updated.downgrade_reason == "USER_CLEANED"
    assert updated.downgraded_at == now

    reopened = TaskStore(store.db_path).get(rec.id)
    assert reopened.downgrade_reason == "USER_CLEANED"
    assert reopened.downgraded_at == now


def test_downgrade_audit_migration_adds_columns(tmp_path):
    import sqlite3

    db_path = tmp_path / "legacy_audit.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY, url TEXT NOT NULL, source_lang TEXT NOT NULL,
            target_lang TEXT NOT NULL, mode TEXT NOT NULL, burn TEXT NOT NULL,
            model TEXT NOT NULL, engine TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'url',
            need_subtitle INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL, progress INTEGER NOT NULL,
            current_step TEXT, title TEXT, error TEXT,
            output_video TEXT, output_subtitle TEXT,
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
            resource_status TEXT NOT NULL DEFAULT 'AVAILABLE', error_code TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO tasks (id, url, source_lang, target_lang, mode, burn, model, engine, "
        "status, progress, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("task_old", "http://x", "auto", "zh-CN", "mono", "hard", "small", "deepseek", "SUCCESS", 100, 0, 0),
    )
    conn.commit()
    conn.close()

    rec = TaskStore(db_path).get("task_old")
    assert rec.downgrade_reason is None
    assert rec.downgraded_at is None


def test_create_if_no_recent_active_reuses_running_task(store):
    fields = dict(url="http://x/v", source_lang="auto", target_lang="zh-CN", mode="mono", burn="hard", model="small", engine="deepseek")
    first, created = store.create_if_no_recent_active(**fields)
    second, created_again = store.create_if_no_recent_active(**{**fields, "source_lang": "en"})
    assert created is True
    assert created_again is False
    assert second.id == first.id


def test_create_if_no_recent_active_allows_terminal_task(store):
    first = _create(store)
    store.update(first.id, status="SUCCESS")
    second, created = store.create_if_no_recent_active(
        url=first.url, source_lang="auto", target_lang="zh-CN", mode="mono",
        burn="hard", model="small", engine="deepseek",
    )
    assert created is True
    assert second.id != first.id


def test_plugin_plan_roundtrips_internally_but_is_hidden_from_public_dict(store):
    plan = '{"schema_version":1,"slots":{}}'
    record = _create(store, plugin_plan_json=plan)
    loaded = store.get(record.id)
    assert loaded.plugin_plan_json == plan
    assert "plugin_plan_json" not in loaded.to_dict()


def test_old_database_without_plugin_plan_column_migrates_to_null(tmp_path):
    db_path = tmp_path / "old.db"
    store = TaskStore(db_path)
    record = _create(store)
    with sqlite3.connect(db_path) as conn:
        conn.execute("ALTER TABLE tasks DROP COLUMN plugin_plan_json")
        conn.execute("PRAGMA user_version = 0")

    migrated = TaskStore(db_path).get(record.id)
    assert migrated is not None
    assert migrated.id == record.id
    assert migrated.plugin_plan_json is None
    with sqlite3.connect(db_path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    assert "plugin_plan_json" in columns
    assert version == TaskStore.SCHEMA_VERSION


def test_legacy_database_migrates_absolute_paths_and_bumps_user_version(tmp_path):
    db_path = tmp_path / "legacy_paths.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                source_lang TEXT NOT NULL,
                target_lang TEXT NOT NULL,
                mode TEXT NOT NULL,
                burn TEXT NOT NULL,
                model TEXT NOT NULL,
                engine TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL,
                current_step TEXT,
                title TEXT,
                error TEXT,
                output_video TEXT,
                output_subtitle TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO tasks (
                id, url, source_lang, target_lang, mode, burn, model, engine,
                status, progress, output_video, output_subtitle, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "task-legacy-1",
                "https://youtu.be/legacy",
                "en",
                "zh-CN",
                "bilingual",
                "hard",
                "small",
                "deepseek",
                "SUCCESS",
                100,
                "/old/data/task-legacy-1/final.mp4",
                "/old/data/task-legacy-1/sub.srt",
                1000,
                2000,
            ),
        )
        conn.execute("PRAGMA user_version = 0")

    store = TaskStore(db_path)
    migrated = store.get("task-legacy-1")
    assert migrated is not None
    assert migrated.output_video == "final.mp4"
    assert migrated.output_subtitle == "sub.srt"
    assert migrated.url_hash is not None
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == TaskStore.SCHEMA_VERSION


def test_migrated_database_skips_legacy_scan_and_table_info_on_reinit(tmp_path, monkeypatch):
    db_path = tmp_path / "migrated.db"
    store = TaskStore(db_path)
    record = _create(store)
    sentinel_video = f"/sentinel/{record.id}/should-not-be-rewritten.mp4"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET output_video = ? WHERE id = ?",
            (sentinel_video, record.id),
        )

    traced_sql: list[str] = []
    orig_connect = TaskStore._connect

    def traced_connect(self):
        conn = orig_connect(self)
        conn.set_trace_callback(traced_sql.append)
        return conn

    monkeypatch.setattr(TaskStore, "_connect", traced_connect)
    reopened = TaskStore(db_path)

    normalized = [" ".join(sql.lower().split()) for sql in traced_sql]
    assert not any("pragma table_info(tasks)" in sql for sql in normalized)
    assert not any(
        "select id, output_video, output_subtitle from tasks" in sql for sql in normalized
    )
    assert reopened.get(record.id).output_video == sentinel_video


def test_schema_migration_is_idempotent_under_concurrent_init(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    db_path = tmp_path / "concurrent.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                source_lang TEXT NOT NULL,
                target_lang TEXT NOT NULL,
                mode TEXT NOT NULL,
                burn TEXT NOT NULL,
                model TEXT NOT NULL,
                engine TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL,
                current_step TEXT,
                title TEXT,
                error TEXT,
                output_video TEXT,
                output_subtitle TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO tasks (
                id, url, source_lang, target_lang, mode, burn, model, engine,
                status, progress, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "task-conc-1",
                "https://youtu.be/conc",
                "en",
                "zh-CN",
                "bilingual",
                "hard",
                "small",
                "deepseek",
                "PENDING",
                0,
                1000,
                1000,
            ),
        )
        conn.execute("PRAGMA user_version = 0")

    with ThreadPoolExecutor(max_workers=4) as pool:
        stores = list(pool.map(lambda _: TaskStore(db_path), range(4)))

    rec = stores[0].get("task-conc-1")
    assert rec is not None
    assert rec.url_hash is not None
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == TaskStore.SCHEMA_VERSION


def test_schema_migration_rolls_back_user_version_on_failure(tmp_path, monkeypatch):
    import pytest

    db_path = tmp_path / "rollback.db"
    orig_migrate = TaskStore._migrate_legacy_schema

    def fail_migrate(self, conn):
        raise RuntimeError("migration failed")

    monkeypatch.setattr(TaskStore, "_migrate_legacy_schema", fail_migrate)
    with pytest.raises(RuntimeError, match="migration failed"):
        TaskStore(db_path)

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0

    monkeypatch.setattr(TaskStore, "_migrate_legacy_schema", orig_migrate)
    TaskStore(db_path)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == TaskStore.SCHEMA_VERSION


def test_ensure_plugin_plan_compare_and_set_preserves_existing_winner(store):
    record = _create(store)
    winner = '{"schema_version":1,"slots":{}}'
    loser = '{"schema_version":1,"slots":{"download":{}}}'
    persisted = store.ensure_plugin_plan(record.id, winner)
    assert persisted.plugin_plan_json == winner
    again = store.ensure_plugin_plan(record.id, loser)
    assert again.plugin_plan_json == winner
    assert store.ensure_plugin_plan("missing", winner) is None


def test_v1_database_migrates_subtitle_style_column_and_bumps_user_version(tmp_path):
    db_path = tmp_path / "v1.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                url_hash TEXT,
                source_lang TEXT NOT NULL,
                target_lang TEXT NOT NULL,
                mode TEXT NOT NULL,
                burn TEXT NOT NULL,
                model TEXT NOT NULL,
                engine TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'url',
                task_origin TEXT NOT NULL DEFAULT 'web',
                need_subtitle INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL,
                current_step TEXT,
                title TEXT,
                error TEXT,
                output_video TEXT,
                output_subtitle TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                resource_status TEXT NOT NULL DEFAULT 'AVAILABLE',
                error_code TEXT,
                downgrade_reason TEXT,
                downgrade_errno INTEGER,
                downgraded_at INTEGER,
                is_cancelling INTEGER NOT NULL DEFAULT 0,
                quality TEXT NOT NULL DEFAULT '480p',
                tts_enabled INTEGER NOT NULL DEFAULT 0,
                tts_voice TEXT NOT NULL DEFAULT 'auto',
                original_voice_mode TEXT NOT NULL DEFAULT 'keep',
                tts_status TEXT NOT NULL DEFAULT 'DISABLED',
                tts_error TEXT,
                output_dubbed_video TEXT,
                plugin_plan_json TEXT,
                runtime_config_json TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO tasks (id, url, source_lang, target_lang, mode, burn, model, engine, status, progress, created_at, updated_at) "
            "VALUES ('task-v1', 'https://example.com', 'en', 'zh-CN', 'bilingual', 'hard', 'local:tiny', 'deepseek', 'SUCCESS', 100, 1, 2)"
        )
        conn.execute("PRAGMA user_version = 1")

    migrated = TaskStore(db_path)
    rec = migrated.get("task-v1")
    assert rec is not None
    assert rec.subtitle_style is None
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == TaskStore.SCHEMA_VERSION


def test_wal_switch_retries_after_writer_releases_lock(tmp_path, monkeypatch):
    from contextlib import closing

    db_path = tmp_path / "locked.db"
    with closing(sqlite3.connect(db_path)) as writer:
        writer.execute("PRAGMA journal_mode=DELETE")
        writer.execute("BEGIN IMMEDIATE")

        def release_lock(delay):
            assert delay > 0
            writer.rollback()

        monkeypatch.setattr("src.store.sqlite_base.time.sleep", release_lock)
        store = TaskStore(db_path)
        assert not writer.in_transaction

    with closing(store._connect()) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000


@pytest.mark.parametrize("round_no", range(5))
def test_concurrent_wal_switch_and_probe_migration(tmp_path, round_no):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from threading import Barrier

    from src.store import ProbeStore

    db_path = tmp_path / f"shared-{round_no}.db"
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute(
            "CREATE TABLE probe_records (id TEXT PRIMARY KEY, url TEXT, created_at INTEGER)"
        )

    start = Barrier(8, timeout=10)

    def initialize(store_type):
        start.wait()
        return store_type(db_path)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(initialize, [TaskStore, ProbeStore] * 4))

    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == TaskStore.SCHEMA_VERSION
        assert "url_hash" in {row[1] for row in conn.execute("PRAGMA table_info(probe_records)")}


def test_list_keyword_literal_and_case_insensitive(store):
    hit = _create(store, title="Épisode 50%_! clip", url="https://x/VideoABC")
    _create(store, title="Episode 50xxA clip", url="https://x/other")
    for keyword in ("éPISODE", "50%", "%_!", "!", "_!", "videoabc", hit.id.upper()):
        assert store.list(q=keyword) == [hit]
    assert store.list(q="50_") == []


def test_list_status_groups(store):
    pending = _create(store)
    running, success, failed, cancelled = [
        store.update(_create(store).id, status=status)
        for status in ("DUBBING", "SUCCESS", "FAILED", "CANCELLED")
    ]
    assert len(store.list(status="ALL")) == 5
    assert {t.id for t in store.list(status="Active")} == {pending.id, running.id}
    assert store.list(status="dubbing") == [running]
    assert store.list(status="DONE") == [success]
    assert {t.id for t in store.list(status="FaIlEd")} == {failed.id, cancelled.id}
    assert store.list(status="cancelled") == [cancelled]


def test_filtered_cursor_with_tied_timestamps(store, monkeypatch):
    monkeypatch.setattr("src.store.task_store._now_ms", lambda: 123456)
    expected = [_create(store, title="News", target_lang="fr").id for _ in range(7)]
    _create(store, title="News", target_lang="fr", task_origin="mcp")
    _create(store, title="News", target_lang="de")
    _create(store, title="Other", target_lang="fr")
    store.update(_create(store, title="News", target_lang="fr").id, status="FAILED")
    filters = dict(task_origin="web", status="active", q="NEWS", target_lang="FR")
    ids = []
    for _ in range(5):
        page = store.list(limit=2, before_id=ids[-1] if ids else None, **filters)
        if not page:
            break
        ids.extend(t.id for t in page)
    assert ids == sorted(expected, reverse=True)
