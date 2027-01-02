"""API 层单测。用 FastAPI TestClient + 隔离的临时 DB（依赖覆盖）。

执行（pipeline）在第 1 步是占位，所以这里只验证 CRUD / 文件下载 / 校验，
不涉及真实跑流水线。
"""

from __future__ import annotations

import errno
import io
import pathlib

import pytest
from fastapi.testclient import TestClient

from src.handler import tasks as tasks_routes
from src.handler import srt as srt_routes
from src.handler.app import app
from src.handler.deps import get_probe_store, get_store, reset_singletons
from src.store import RESOURCE_STATUS_AVAILABLE, RESOURCE_STATUS_MISSING, TaskStore

from src.handler.schemas import to_out
from src.core.downloader import ProbeResult
from src.store import ProbeStore, TaskStore, TaskRecord, TranslationEngineStore
from src.config.config_repository import get_config_provider
from test_plugin_preflight import creation_plugins  # noqa: F401



@pytest.fixture
def client(tmp_path, monkeypatch, creation_plugins):
    import dataclasses
    reset_singletons()
    db_path = tmp_path / "test.db"
    store = TaskStore(db_path)
    probe_store = ProbeStore(db_path)
    engine_store = TranslationEngineStore()
    engine_store.ensure_default_deepseek()
    engine_store.update("deepseek", api_key="sk-mock-key", availability="AVAILABLE")
    # 覆盖 store 依赖 -> 临时库
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_probe_store] = lambda: probe_store
    monkeypatch.setattr("src.service.runner._store", store)
    # 下载端点用 task_dir 定位文件 -> 指向临时目录
    monkeypatch.setattr(tasks_routes, "task_dir", lambda tid: tmp_path / tid)
    monkeypatch.setattr("src.service.asset_resolver.task_dir", lambda tid: tmp_path / tid)
    # 不在 API 测试里真跑流水线（执行器单独测）
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", lambda task_id: None)
    # API tests exercise request validation and persistence; model download
    # readiness is covered by the local model endpoint tests.
    monkeypatch.setattr(tasks_routes, "_ensure_local_model_ready", lambda model: None)
    # 默认 mock probe_duration 返回 10 秒，避免单元测试依赖系统 ffprobe 命令
    monkeypatch.setattr(tasks_routes, "probe_duration", lambda path, bin_path: 10.0)
    # 临时目录仍由测试替换；DeepSeek key位于显式 Memory provider中。
    monkeypatch.setattr(
        tasks_routes,
        "settings",
        dataclasses.replace(tasks_routes.settings, data_dir=tmp_path),
    )
    with TestClient(app) as c:
        c._store = store
        c._probe_store = probe_store
        c._tmp = tmp_path
        yield c
    app.dependency_overrides.clear()
    reset_singletons()


def _payload(**over):
    body = {
        "url": "https://example.com/v",
        "sourceLang": "auto",
        "targetLang": "zh-CN",
        "mode": "mono",
        "burn": "hard",
        "model": "small",
        "engine": "deepseek",
    }
    body.update(over)
    return body


# ---------- 创建 ----------

def test_create_task(client):
    r = client.post("/api/tasks", json=_payload())
    assert r.status_code == 201
    data = r.json()
    assert data["id"].startswith("task_")
    assert data["status"] == "PENDING"
    assert data["progress"] == 0
    # camelCase 字段对齐前端
    assert data["sourceLang"] == "auto"
    assert data["targetLang"] == "zh-CN"
    assert data["outputs"] is None
    assert data["createdAt"] > 0
    assert data["ttsEnabled"] is False
    assert data["ttsStatus"] == "DISABLED"


def test_saving_local_whisper_without_card_allows_task_creation(client, monkeypatch):
    from src.handler import model_settings as settings_routes

    monkeypatch.setattr(settings_routes.model_manager, "is_ready", lambda name: name == "base")
    monkeypatch.setattr(settings_routes.model_manager, "list_models", lambda: [
        {"name": "base", "status": "READY"},
    ])
    saved = client.put("/api/settings/models", json={
        "whisper": {"provider": "local", "model": "local:base", "enabled": True},
    })
    assert saved.status_code == 200, saved.text
    created = client.post("/api/tasks", json=_payload(model="local:base"))
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "PENDING"


def test_create_task_persists_webhook_url(client):
    response = client.post("/api/tasks", json=_payload(
        webhookUrl="https://hooks.example/translatedsubs",
    ))
    assert response.status_code == 201
    record = client._store.get(response.json()["id"])
    assert record.webhook_url == "https://hooks.example/translatedsubs"

    snake = client.post("/api/tasks", json=_payload(
        url="https://example.com/other",
        webhook_url="https://hooks.example/snake",
    ))
    assert snake.status_code == 201
    assert client._store.get(snake.json()["id"]).webhook_url == "https://hooks.example/snake"

    rejected = client.post("/api/tasks", json=_payload(
        url="https://example.com/bad-hook",
        webhookUrl="ftp://hooks.example/nope",
    ))
    assert rejected.status_code == 422


def test_create_task_persists_tts_options(client):
    response = client.post("/api/tasks", json=_payload(
        ttsEnabled=True, ttsVoice="zm_010", originalVoiceMode="lower",
    ))
    assert response.status_code == 201
    data = response.json()
    record = client._store.get(data["id"])
    assert (record.tts_enabled, record.tts_voice, record.original_voice_mode) == (1, "zm_010", "lower")
    assert data["ttsStatus"] == "PENDING"


@pytest.mark.parametrize(
    "quality,need_subtitle,tts_enabled",
    [
        ("audio_only", True, False),
        (" AUDIO_ONLY ", True, False),
        ("Audio_Only", True, True),
        ("audio_only", False, True),
    ],
)
def test_create_task_rejects_audio_only_with_subtitle_or_tts(client, quality, need_subtitle, tts_enabled):
    response = client.post(
        "/api/tasks",
        json=_payload(quality=quality, needSubtitle=need_subtitle, ttsEnabled=tts_enabled),
    )
    assert response.status_code == 422
    detail_text = str(response.json())
    assert "audio_only" in detail_text or "配音需要启用字幕翻译" in detail_text


def test_create_task_allows_audio_only_for_download_only(client):
    response = client.post(
        "/api/tasks",
        json=_payload(quality="audio_only", needSubtitle=False, ttsEnabled=False),
    )
    assert response.status_code == 201
    data = response.json()
    assert data["needSubtitle"] is False
    assert data["quality"] == "audio_only"


def test_tts_failure_keeps_regular_video_output(client):
    rec = TaskRecord(
        id="task_tts_failed", url="u", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        status="SUCCESS", need_subtitle=1, tts_enabled=1,
        tts_status="FAILED", tts_error="model unavailable",
    )
    output = to_out(rec)
    assert output.outputs == {
        "video": "/api/tasks/task_tts_failed/download",
        "subtitle": "/api/tasks/task_tts_failed/subtitle",
    }
    assert output.ttsStatus == "FAILED"
    assert output.ttsError == "model unavailable"


# ---------- API Token 鉴权 ----------

def test_api_token_auth_when_token_configured(client, monkeypatch):
    """云端试用校验 Redis Token，支持 Authorization 和 X-API-Token。"""
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    get_config_provider().mutate(lambda document: document["business"].update(
        {"api_token": "secret-token-123"},
    ))

    # 未提供 Token -> 401
    r_no_auth = client.post("/api/tasks", json=_payload())
    assert r_no_auth.status_code == 401
    assert "未提供有效的 API Token" in r_no_auth.json()["detail"]

    # 错误 Token -> 401
    r_bad_auth = client.post("/api/tasks", json=_payload(), headers={"Authorization": "Bearer wrong-token"})
    assert r_bad_auth.status_code == 401

    # Authorization: Bearer 正确 Token -> 201
    r_bearer = client.post("/api/tasks", json=_payload(), headers={"Authorization": "Bearer secret-token-123"})
    assert r_bearer.status_code == 201

    # X-API-Token 正确 Token -> 201
    r_header = client.post("/api/tasks", json=_payload(url="https://example.com/header-token"), headers={"X-API-Token": "secret-token-123"})
    assert r_header.status_code == 201


@pytest.mark.parametrize(
    ("expected", "provided", "status"),
    [
        ("secret", "secret", 200),
        ("secret", "wrong", 401),
        ("secret", "", 401),
        ("secret", "   ", 401),
        ("试用🔑", "试用🔑", 200),
        ("试用🔑", "试用🔒", 401),
    ],
)
def test_api_token_compare_digest(client, monkeypatch, expected, provided, status):
    import hmac
    from unittest.mock import patch

    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")
    (d / "output.mp4").write_bytes(b"OUT")
    (d / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    get_config_provider().mutate(
        lambda document: document["business"].update({"api_token": expected})
    )
    with patch("src.handler.deps.hmac.compare_digest", wraps=hmac.compare_digest) as compare:
        response = client.get(f"/api/tasks/{cid}/download", params={"token": provided})

    assert response.status_code == status
    if provided.strip():
        compare.assert_called_once_with(provided.encode("utf-8"), expected.encode("utf-8"))
    else:
        compare.assert_not_called()


def test_api_token_auth_read_and_download_endpoints(client, monkeypatch):
    """云端试用的数据读取和删除接口需要有效 Token。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")
    (d / "output.mp4").write_bytes(b"OUT")
    (d / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    get_config_provider().mutate(lambda document: document["business"].update(
        {"api_token": "secret-token-123"},
    ))

    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")

    endpoints_get = [
        "/api/tasks",
        f"/api/tasks/{cid}",
        "/api/tasks/probe/records",
        f"/api/tasks/{cid}/source",
        f"/api/tasks/{cid}/download",
        f"/api/tasks/{cid}/subtitle",
        f"/api/tasks/{cid}/subtitles",
        "/api/storage/stats",
        "/api/storage/retention",
    ]

    endpoints_head = [
        f"/api/tasks/{cid}/source",
        f"/api/tasks/{cid}/download",
    ]
    endpoints_delete = ["/api/srt/local-models/small"]

    # 未带 Token 均返回 401
    for ep in endpoints_get:
        assert client.get(ep).status_code == 401, f"{ep} 未拦截 401"
    for ep in endpoints_head:
        assert client.head(ep).status_code == 401, f"HEAD {ep} 未拦截 401"
    for ep in endpoints_delete:
        assert client.delete(ep).status_code == 401, f"DELETE {ep} 未拦截 401"
    assert client.post(
        "/api/srt/local-models/import",
        data={"name": "external"},
        files=[("files", ("model.safetensors", b"weights"))],
    ).status_code == 401
    assert client.post("/api/srt/local-models/external/check").status_code == 401
    assert client.post("/api/srt/local-models/tiny/download").status_code == 401
    assert client.post("/api/storage/cleanup_preview", json={}).status_code == 401

    # 支持 Header Authorization: Bearer
    assert client.get("/api/tasks", headers={"Authorization": "Bearer secret-token-123"}).status_code == 200
    # 支持 Header X-API-Token
    assert client.get(f"/api/tasks/{cid}", headers={"X-API-Token": "secret-token-123"}).status_code == 200
    # 支持 Query ?token=
    assert client.get(f"/api/tasks/{cid}/download?token=secret-token-123").status_code == 200
    # ?api_token= 不再接受
    assert client.get(f"/api/tasks/{cid}/subtitle?api_token=secret-token-123").status_code == 401


def test_api_token_auth_settings_and_srt_get_endpoints(client, monkeypatch):
    """云端试用保护设置和 SRT 接口，健康检查保持公开。"""
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    get_config_provider().mutate(lambda document: document["business"].update(
        {"api_token": "secret-token-123"},
    ))

    protected_get = [
        "/api/settings/models",
        "/api/settings/translation-engines",
        "/api/settings/audio",
        "/api/srt/languages",
        "/api/srt/model-weights",
        "/api/srt/model-options",
        "/api/srt/local-models",
        "/api/srt/target-languages",
    ]

    for ep in protected_get:
        no_auth = client.get(ep)
        assert no_auth.status_code == 401, f"{ep} 未拦截匿名请求"
        assert "未提供有效的 API Token" in no_auth.json()["detail"]
        bad_auth = client.get(ep, headers={"Authorization": "Bearer wrong-token"})
        assert bad_auth.status_code == 401, f"{ep} 未拦截错误 Token"
        bearer_ok = client.get(ep, headers={"Authorization": "Bearer secret-token-123"})
        assert bearer_ok.status_code == 200, f"{ep} Bearer 鉴权失败"
        header_ok = client.get(ep, headers={"X-API-Token": "secret-token-123"})
        assert header_ok.status_code == 200, f"{ep} X-API-Token 鉴权失败"

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health/ready").status_code == 200


def test_api_token_auth_when_token_unset(client, monkeypatch):
    """普通工作台未设置旧 Token 时可以直接访问。"""
    get_config_provider().mutate(lambda document: document["business"].update(
        {"api_token": None},
    ))

    r = client.post("/api/tasks", json=_payload())
    assert r.status_code == 201
    cid = r.json()["id"]

    assert client.get("/api/tasks").status_code == 200
    assert client.get(f"/api/tasks/{cid}").status_code == 200
    for ep in (
        "/api/settings/models",
        "/api/settings/translation-engines",
        "/api/settings/audio",
        "/api/srt/languages",
        "/api/srt/model-weights",
        "/api/srt/model-options",
        "/api/srt/local-models",
        "/api/srt/target-languages",
    ):
        assert client.get(ep).status_code == 200, f"{ep} 未设 Token 时应免密放行"


def test_workbench_ignores_legacy_token_and_trial_requires_credentials(client, monkeypatch):
    monkeypatch.delenv("SUBTRANS_TRIAL_AUTH", raising=False)
    get_config_provider().mutate(lambda document: document["business"].update({"api_token": "old-token"}))
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/tasks").status_code == 200
    assert client.get("/api/settings/runtime").status_code == 200
    assert client.post("/api/tasks", json=_payload()).status_code == 201
    fake = ProbeResult(ok=True, title="P", extractor="Generic", duration=9.0,
                       formats_count=2, webpage_url="https://x/v")
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)
    assert client.post("/api/tasks/probe", json={"url": "https://x/v"}).status_code == 200
    get_config_provider().mutate(lambda document: document["business"].update({"api_token": None}))
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    assert client.get("/api/tasks", headers={"X-API-Token": "anything"}).status_code == 401
    assert client.get("/api/settings/runtime").status_code == 401


def test_create_defaults_when_minimal(client, monkeypatch):
    class UnavailableLocalModel:
        @staticmethod
        def is_ready():
            return False

    monkeypatch.setattr(
        tasks_routes, "get_translation_model_manager", lambda: UnavailableLocalModel()
    )
    r = client.post("/api/tasks", json={"url": "https://x/y"})
    # Minimal requests use the local CPU engine by default.  Until its model
    # has been downloaded and converted, task creation must fail explicitly
    # instead of silently falling back to a cloud engine.
    assert r.status_code == 409
    assert r.json()["detail"]["code"] in {
        "LOCAL_TRANSLATION_MODEL_NOT_READY",
        "LOCAL_TRANSLATION_DEPENDENCY_MISSING",
    }


def test_create_missing_url_422(client):
    r = client.post("/api/tasks", json={"targetLang": "zh-CN"})
    assert r.status_code == 422


def test_create_url_enqueue_failure_removes_pending_task(client, monkeypatch):
    url = "https://example.com/enqueue-failure"

    def fail_enqueue(_task_id):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", fail_enqueue)

    with pytest.raises(RuntimeError, match="queue unavailable"):
        client.post("/api/tasks", json=_payload(url=url))

    assert client._store.list() == []

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", lambda _task_id: None)
    response = client.post("/api/tasks", json=_payload(url=url))

    assert response.status_code == 201


def test_create_url_enqueue_failure_keeps_claimed_task(client, monkeypatch):
    def fail_after_claim(task_id):
        client._store.update(task_id, status="DOWNLOADING", current_step="DOWNLOADING")
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", fail_after_claim)

    with pytest.raises(RuntimeError, match="queue unavailable"):
        client.post("/api/tasks", json=_payload(url="https://example.com/claimed"))

    records = client._store.list()
    assert len(records) == 1
    assert records[0].status == "DOWNLOADING"


def test_create_rejects_invalid_enum_params(client, monkeypatch):
    """非法枚举参数应在创建前返回 422，且不能入队。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    assert client.post("/api/tasks", json=_payload(mode="mixed")).status_code == 422
    assert client.post("/api/tasks", json=_payload(burn="weird")).status_code == 422
    assert client.post("/api/tasks", json=_payload(engine="other")).status_code == 422
    assert enqueued == []


def test_create_rejects_empty_model_and_languages(client, monkeypatch):
    """模型和语言字段为空时应在创建前返回 422，且不能入队。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    assert client.post("/api/tasks", json=_payload(model="")).status_code == 422
    assert client.post("/api/tasks", json=_payload(sourceLang="")).status_code == 422
    assert client.post("/api/tasks", json=_payload(targetLang="")).status_code == 422
    assert enqueued == []


def test_replicate_model_is_rejected_with_migration_code():
    with pytest.raises(Exception) as exc_info:
        tasks_routes._ensure_local_model_ready("replicate:tiny")
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["code"] == "REPLICATE_BACKEND_REMOVED"


def test_retry_rejects_historical_replicate_task(client, monkeypatch):
    # Historical records may still exist in upgraded databases even though
    # creating a new Replicate task is now rejected before enqueue.
    rec = client._store.create(
        url="https://example.com/legacy", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="replicate:tiny", engine="deepseek",
    )
    rec_id = rec.id
    client._store.update(rec_id, status="FAILED", error="legacy")
    response = client.post(f"/api/tasks/{rec_id}/retry")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "REPLICATE_BACKEND_REMOVED"


def test_create_task_rejects_missing_deepseek_api_key(client, monkeypatch):
    """DeepSeek 引擎在需要字幕且未配置 API Key 时应返回 422 拒绝。"""
    get_config_provider().mutate(lambda document: document["engines"]["byId"]["deepseek"].update(
        api_key=None, availability="UNCONFIGURED",
    ))

    # 1. POST /api/tasks
    r1 = client.post("/api/tasks", json=_payload(engine="deepseek", needSubtitle=True))
    assert r1.status_code == 422
    assert "缺少 DeepSeek API Key" in r1.json()["detail"]

    # 2. POST /api/tasks/upload
    r2 = _upload(client, _filename="clip.mp4", engine="deepseek", needSubtitle="true")
    assert r2.status_code == 422
    assert "缺少 DeepSeek API Key" in r2.json()["detail"]


def test_create_task_allows_missing_deepseek_api_key_when_need_subtitle_false(client, monkeypatch):
    """不需要字幕（needSubtitle=False）时，即使未配置 DeepSeek Key 也能创建任务。"""
    get_config_provider().mutate(lambda document: document["engines"]["byId"]["deepseek"].update(
        api_key=None, availability="UNCONFIGURED",
    ))

    r = client.post("/api/tasks", json=_payload(engine="deepseek", needSubtitle=False))
    assert r.status_code == 201


def test_create_task_succeeds_when_deepseek_api_key_present(client, monkeypatch):
    """已配置 DeepSeek Key 时，创建任务成功。"""
    get_config_provider().mutate(lambda document: document["engines"]["byId"]["deepseek"].update(
        api_key="sk-valid-key", availability="AVAILABLE",
    ))

    r = client.post("/api/tasks", json=_payload(engine="deepseek", needSubtitle=True))
    assert r.status_code == 201


def test_create_upload_task_persists_options_and_file(client, monkeypatch):
    """上传视频创建任务时，字幕模式与烧录方式应和链接任务一样入库透传。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = client.post(
        "/api/tasks/upload",
        data={
            "sourceLang": "en",
            "targetLang": "ja",
            "mode": "bilingual",
            "burn": "soft",
            "model": "medium",
            "engine": "deepseek",
            "needSubtitle": "true",
        },
        files={"file": ("clip.mp4", b"VIDEO", "video/mp4")},
    )

    assert r.status_code == 201
    data = r.json()
    assert data["sourceType"] == "upload"
    assert data["mode"] == "bilingual"
    assert data["burn"] == "soft"
    assert enqueued == [data["id"]]
    assert (client._tmp / data["id"] / "source.mp4").read_bytes() == b"VIDEO"


# ---------- 查询 ----------

def test_list_tasks(client):
    client.post("/api/tasks", json=_payload())
    client.post("/api/tasks", json=_payload(url="https://x/2"))
    r = client.get("/api/tasks")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_list_tasks_pagination_and_cursors(client):
    c1 = client.post("/api/tasks", json=_payload(url="https://x/1")).json()["id"]
    c2 = client.post("/api/tasks", json=_payload(url="https://x/2")).json()["id"]
    c3 = client.post("/api/tasks", json=_payload(url="https://x/3")).json()["id"]

    # 分页测试
    r_limit = client.get("/api/tasks", params={"limit": 2})
    assert r_limit.status_code == 200
    res_limit = r_limit.json()
    assert len(res_limit) == 2
    assert [t["id"] for t in res_limit] == [c3, c2]

    r_offset = client.get("/api/tasks", params={"limit": 2, "offset": 1})
    assert r_offset.status_code == 200
    res_offset = r_offset.json()
    assert [t["id"] for t in res_offset] == [c2, c1]

    # 游标测试 before_id (更早)
    r_before = client.get("/api/tasks", params={"before_id": c2})
    assert r_before.status_code == 200
    assert [t["id"] for t in r_before.json()] == [c1]

    # 游标测试 after_id (更晚)
    r_after = client.get("/api/tasks", params={"after_id": c2})
    assert r_after.status_code == 200
    assert [t["id"] for t in r_after.json()] == [c3]

    # limit 范围验证 (1~200)
    assert client.get("/api/tasks", params={"limit": 0}).status_code == 422
    assert client.get("/api/tasks", params={"limit": 201}).status_code == 422
    assert client.get("/api/tasks", params={"offset": -1}).status_code == 422


def test_get_task(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    r = client.get(f"/api/tasks/{cid}")
    assert r.status_code == 200 and r.json()["id"] == cid


def test_get_missing_404(client):
    assert client.get("/api/tasks/nope").status_code == 404


# ---------- 删除 ----------

def test_delete_task(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS")
    # 造个产物目录，验证会被清理
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"x")

    assert client.delete(f"/api/tasks/{cid}").status_code == 204
    assert client.get(f"/api/tasks/{cid}").status_code == 404
    assert not d.exists()


def test_delete_running_task_returns_409(client):
    """运行中状态（非 SUCCESS/FAILED）的任务禁止删除，返回 409。"""
    running_statuses = ["PENDING", "DOWNLOADING", "EXTRACTING", "TRANSCRIBING", "TRANSLATING", "BURNING"]
    for index, status in enumerate(running_statuses):
        cid = client.post("/api/tasks", json=_payload(url=f"https://example.com/running-{index}")).json()["id"]
        client._store.update(cid, status=status)
        d = client._tmp / cid
        d.mkdir(parents=True, exist_ok=True)
        (d / "source.mp4").write_bytes(b"SRC")

        r = client.delete(f"/api/tasks/{cid}")
        assert r.status_code == 409
        assert "任务运行中" in r.json()["detail"]
        # 验证 DB 记录与产物目录均保留
        assert client.get(f"/api/tasks/{cid}").status_code == 200
        assert d.exists()


def test_delete_missing_404(client):
    assert client.delete("/api/tasks/nope").status_code == 404


# ---------- 取消与重试 ----------

def test_cancel_running_task_succeeds(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="TRANSLATING", progress=70, current_step="TRANSLATING")

    r = client.post(f"/api/tasks/{cid}/cancel")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "CANCELLED"
    assert data["error"] == "用户取消"


def test_cancel_terminal_task_returns_409(client):
    for status in ["SUCCESS", "FAILED", "CANCELLED"]:
        cid = client.post("/api/tasks", json=_payload()).json()["id"]
        client._store.update(cid, status=status)
        r = client.post(f"/api/tasks/{cid}/cancel")
        assert r.status_code == 409
        assert "任务非运行状态" in r.json()["detail"]


def test_cancel_nonexistent_task_returns_404(client):
    assert client.post("/api/tasks/nope/cancel").status_code == 404


def test_delete_cancelled_task_succeeds(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="CANCELLED", error="用户取消")
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)

    assert client.delete(f"/api/tasks/{cid}").status_code == 204
    assert client.get(f"/api/tasks/{cid}").status_code == 404
    assert not d.exists()


def test_delete_cancelling_task_returns_409(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="CANCELLED", is_cancelling=1)

    response = client.delete(f"/api/tasks/{cid}")

    assert response.status_code == 409
    assert response.json()["detail"] == "任务正在取消，请稍后再试"
    assert client.get(f"/api/tasks/{cid}").status_code == 200


def test_retry_cancelled_task_succeeds(client, monkeypatch):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="CANCELLED", error="用户取消")
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = client.post(f"/api/tasks/{cid}/retry")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "PENDING"
    assert data["progress"] == 0
    assert data["error"] is None
    assert enqueued == [cid]


def test_retry_resets_status(client, monkeypatch):
    """失败任务重试时应重置状态并重新入队。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="FAILED", progress=40, error="boom")
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = client.post(f"/api/tasks/{cid}/retry")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "PENDING"
    assert data["progress"] == 0
    assert data["error"] is None
    assert enqueued == [cid]


def test_retry_enqueue_failure_restores_terminal_state(client, monkeypatch):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(
        cid,
        status="FAILED",
        progress=40,
        current_step="TRANSLATING",
        error="boom",
    )

    def fail_enqueue(_task_id):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", fail_enqueue)

    response = client.post(f"/api/tasks/{cid}/retry")

    assert response.status_code == 409
    rec = client._store.get(cid)
    assert rec.status == "FAILED"
    assert rec.progress == 40
    assert rec.current_step == "TRANSLATING"
    assert rec.error == "boom"


def test_retry_running_task_returns_409(client, monkeypatch):
    """运行中任务重试应返回 409 且不能重复入队。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="DOWNLOADING", progress=10, current_step="DOWNLOADING")
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = client.post(f"/api/tasks/{cid}/retry")

    assert r.status_code == 409
    assert enqueued == []
    rec = client._store.get(cid)
    assert rec.status == "DOWNLOADING"
    assert rec.progress == 10


# ---------- 文件下载 ----------

def test_download_409_when_not_ready(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    assert client.get(f"/api/tasks/{cid}/download").status_code == 409
    assert client.get(f"/api/tasks/{cid}/subtitle").status_code == 409


def test_download_serves_file(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"VIDEO")
    (d / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    r = client.get(f"/api/tasks/{cid}/download")
    assert r.status_code == 200 and r.content == b"VIDEO"
    assert client.head(f"/api/tasks/{cid}/download").status_code == 204
    r2 = client.get(f"/api/tasks/{cid}/subtitle")
    assert r2.status_code == 200 and "hi" in r2.text


def test_source_video_serves_original_when_output_exists(client):
    """预览源视频时必须返回 source.*，而不是优先返回烧录后的 output.mp4。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SOURCE")
    (d / "output.mp4").write_bytes(b"OUTPUT")

    r = client.get(f"/api/tasks/{cid}/source")
    assert r.status_code == 200
    assert r.content == b"SOURCE"
    assert client.head(f"/api/tasks/{cid}/source").status_code == 204


def test_source_video_409_does_not_hide_available_subtitled_output(client):
    """源视频缺失不应连带隐藏仍可播放的带字幕成品。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"OUTPUT")
    client._store.update(cid, status="SUCCESS", progress=100)

    r = client.get(f"/api/tasks/{cid}/source")
    assert r.status_code == 409
    assert "源视频文件缺失" in r.json()["detail"]
    assert client.head(f"/api/tasks/{cid}/source").status_code == 409
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE


def test_success_task_exposes_outputs(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    data = client.get(f"/api/tasks/{cid}").json()
    assert data["outputs"]["video"] == f"/api/tasks/{cid}/download"
    assert data["outputs"]["subtitle"] == f"/api/tasks/{cid}/subtitle"
    # 资源可用时显式标注 AVAILABLE
    assert data["resourceStatus"] == RESOURCE_STATUS_AVAILABLE


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_srt_languages(client, monkeypatch):
    """测试获取源语言选项。"""
    r = client.get("/api/srt/languages")
    assert r.status_code == 200
    assert r.json()[:2] == ["en", "zh"]


def test_srt_model_weights(client, monkeypatch):
    """测试获取本地 Whisper 模型权重选项。"""
    monkeypatch.setattr(srt_routes.model_manager, "list_models", lambda: [
        {"name": "tiny", "status": "READY"}, {"name": "small", "status": "NOT_INSTALLED"},
    ])
    r = client.get("/api/srt/model-weights")
    assert r.status_code == 200
    assert r.json() == ["local:tiny"]


def test_delete_local_model_is_blocked_while_an_active_task_uses_it(client, monkeypatch):
    class ModelManagerStub:
        deleted = []

        def delete(self, name):
            self.deleted.append(name)
            return {"name": name, "status": "NOT_INSTALLED"}

    manager = ModelManagerStub()
    monkeypatch.setattr(srt_routes, "model_manager", manager)
    task_id = client.post("/api/tasks", json=_payload(model="whisper:small")).json()["id"]

    blocked = client.delete("/api/srt/local-models/small")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "MODEL_IN_USE"
    assert manager.deleted == []

    client._store.update(task_id, status="SUCCESS")
    deleted = client.delete("/api/srt/local-models/small")
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "NOT_INSTALLED"
    assert manager.deleted == ["small"]


def test_delete_current_whisper_model_and_snapshot_model_protection(client, monkeypatch):
    import dataclasses
    import json
    from src.config import settings as app_settings
    from src.store.model_settings_store import ModelSettingsStore

    monkeypatch.setattr("src.config.settings", dataclasses.replace(app_settings, db_path=client._store.db_path))
    settings_store = ModelSettingsStore(client._store.db_path)
    settings_store.update({"whisper": {
        "enabled": True, "provider": "local", "model": "local:current",
        "models": [{"id": "current", "provider": "local", "model": "local:current",
                    "enabled": True, "isCurrent": True}],
    }})

    class ModelManagerStub:
        deleted = []

        def delete(self, name):
            self.deleted.append(name)
            return {"name": name, "status": "NOT_INSTALLED"}

    manager = ModelManagerStub()
    monkeypatch.setattr(srt_routes, "model_manager", manager)
    current = client.delete("/api/srt/local-models/current")
    assert current.status_code == 409
    assert current.json()["detail"]["code"] == "MODEL_CURRENT"

    task_id = client.post("/api/tasks", json=_payload(model="local:other")).json()["id"]
    client._store.update(task_id, runtime_config_json=json.dumps({
        "whisper": {"model": "local:current"},
    }))
    settings_store.update({"whisper": {
        "provider": "local", "model": "local:other",
        "models": [{"id": "current", "provider": "local", "model": "local:other",
                    "enabled": True, "isCurrent": True}],
    }})
    in_use = client.delete("/api/srt/local-models/current")
    assert in_use.status_code == 409
    assert in_use.json()["detail"]["code"] == "MODEL_IN_USE"
    assert manager.deleted == []


def test_model_asset_actions_do_not_change_settings_and_failed_check_keeps_reference(client, monkeypatch):
    import dataclasses
    from src.config import settings as app_settings
    from src.handler import model_settings as settings_routes
    from src.service.model_manager import ModelValidationError
    from src.store.model_settings_store import ModelSettingsStore

    configured = dataclasses.replace(app_settings, db_path=client._store.db_path)
    monkeypatch.setattr("src.config.settings", configured)
    monkeypatch.setattr(settings_routes, "settings", configured)
    monkeypatch.setattr("src.handler.deps.settings", configured)
    store = ModelSettingsStore(client._store.db_path)
    before = store.get_all()

    class InventoryManager:
        inventory = [
            {"name": "tiny", "status": "NOT_INSTALLED"},
            {"name": "official-b", "status": "READY"},
            {"name": "imported-c", "status": "READY"},
        ]

        def list_models(self):
            return self.inventory

        def is_ready(self, name):
            return name in {"official-b", "imported-c"}

        def download(self, name):
            return {"name": name, "status": "READY"}

        def import_files(self, name, _label, _files):
            return {"name": name, "status": "READY"}

        def check(self, _name):
            self.inventory = [item for item in self.inventory if item["name"] != "imported-c"]
            raise ModelValidationError("broken model")

    manager = InventoryManager()
    monkeypatch.setattr(srt_routes, "model_manager", manager)
    monkeypatch.setattr(settings_routes, "model_manager", manager)
    downloaded = client.post("/api/srt/local-models/tiny/download")
    imported = client.post("/api/srt/local-models/import", data={
        "name": "imported-c", "label": "Imported",
    }, files=[("files", ("config.json", io.BytesIO(b"{}"), "application/json"))])
    assert downloaded.status_code == imported.status_code == 200
    assert store.get_all() == before

    monkeypatch.setattr(manager, "is_ready", lambda name: name == "imported-c")
    saved = client.put("/api/settings/models", json={"whisper": {
        "enabled": True, "provider": "local", "model": "local:imported-c",
        "models": [{"id": "imported-card", "provider": "local", "model": "local:imported-c",
                    "enabled": True, "isCurrent": True}],
    }})
    assert saved.status_code == 200
    failed_check = client.post("/api/srt/local-models/imported-c/check")
    assert failed_check.status_code == 422
    assert failed_check.json()["detail"]["cleaned"] is True
    assert store.get("whisper")["model"] == "local:imported-c"
    status = client.get("/api/settings/models").json()["whisper"]
    assert status["model"] == "local:imported-c" and status["status"] == "MISSING"


@pytest.mark.parametrize(
    ("target", "snapshot", "status_code", "code"),
    [
        ("A", '{"whisper":{"provider":"local","model":"local:B"}}', 200, None),
        ("B", '{"whisper":{"provider":"local","model":"local:B"}}', 409, "MODEL_IN_USE"),
        ("A", None, 409, "MODEL_IN_USE"),
        ("A", "{bad json", 409, "MODEL_IN_USE"),
        ("A", "[]", 409, "MODEL_IN_USE"),
        ("A", '{"whisper":{"model":17}}', 409, "MODEL_IN_USE"),
        ("A", '{"whisper":{"model":" "}}', 409, "MODEL_IN_USE"),
    ],
)
def test_delete_uses_valid_snapshot_then_falls_back_for_invalid_snapshot(
    client, monkeypatch, target, snapshot, status_code, code,
):
    import dataclasses
    from src.config import settings as app_settings
    from src.store.model_settings_store import ModelSettingsStore

    monkeypatch.setattr("src.config.settings", dataclasses.replace(app_settings, db_path=client._store.db_path))
    settings_store = ModelSettingsStore(client._store.db_path)
    settings_store.update({"whisper": {
        "enabled": True, "provider": "local", "model": "local:C",
        "models": [{"id": "current", "provider": "local", "model": "local:C",
                    "enabled": True, "isCurrent": True}],
    }})

    class Manager:
        deleted = []

        def delete(self, name):
            self.deleted.append(name)
            return {"name": name, "status": "NOT_INSTALLED"}

    manager = Manager()
    monkeypatch.setattr(srt_routes, "model_manager", manager)
    task_id = client.post("/api/tasks", json=_payload(model="local:A")).json()["id"]
    client._store.update(task_id, model="local:A", runtime_config_json=snapshot)
    response = client.delete(f"/api/srt/local-models/{target}")
    assert response.status_code == status_code
    if code:
        assert response.json()["detail"]["code"] == code
        assert manager.deleted == []
    else:
        assert manager.deleted == [target]


def test_import_and_check_local_model_api(client, monkeypatch, tmp_path):
    from src.service import model_manager as models

    class Manager(models.LocalModelManager):
        @property
        def root(self):
            path = tmp_path / "models"
            path.mkdir(exist_ok=True)
            return path

    manager = Manager()
    monkeypatch.setattr(srt_routes, "model_manager", manager)
    monkeypatch.setattr(models, "validate_hf_model", lambda _path: None)
    response = client.post(
        "/api/srt/local-models/import",
        data={"name": "external-whisper", "label": "External Whisper"},
        files=[("files", ("pytorch_model.bin", io.BytesIO(b"weights"), "application/octet-stream"))],
    )
    assert response.status_code == 200
    assert response.json()["format"] == "huggingface"
    assert client.post("/api/srt/local-models/external-whisper/check").status_code == 200

    def invalid(_path):
        raise models.ModelValidationError("invalid contract")

    monkeypatch.setattr(models, "validate_hf_model", invalid)
    failed = client.post("/api/srt/local-models/external-whisper/check")
    assert failed.status_code == 422
    assert failed.json()["detail"]["cleaned"] is True
    assert not (manager.root / "external-whisper").exists()


def test_official_model_download_endpoint(client, monkeypatch):
    class ModelManagerStub:
        def download(self, name):
            return {"name": name, "status": "DOWNLOADING", "phase": "queued"}

    monkeypatch.setattr(srt_routes, "model_manager", ModelManagerStub())
    response = client.post("/api/srt/local-models/tiny.en/download")
    assert response.status_code == 200
    assert response.json()["status"] == "DOWNLOADING"
    assert client.post("/api/srt/local-models/not-official/download").status_code == 404


def test_srt_target_languages(client):
    """测试获取配置/后端下发的目标语言选项。"""
    from src.config import settings
    r = client.get("/api/srt/target-languages")
    assert r.status_code == 200
    assert r.json() == list(settings.target_languages)


# ---------- issue #22：终态任务产物丢失 ----------


def test_success_task_with_missing_video_hides_outputs(client):
    """SUCCESS 任务但 output.mp4 不在 → outputs 必须为空，resourceStatus=MISSING。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    # 模拟服务重启：创建一个全新的 TaskStore 读同一个 db
    fresh = TaskStore(client._store.db_path)
    # 故意不创建任何产物文件
    marked = tasks_routes.scan_missing_terminal(fresh, data_dir=client._tmp)
    assert marked == [cid]

    data = client.get(f"/api/tasks/{cid}").json()
    assert data["status"] == "SUCCESS"  # 任务历史状态保留
    assert data["resourceStatus"] == RESOURCE_STATUS_MISSING
    assert data["outputs"] is None
    assert data["error"] == "资源已删除"
    assert data["downgradeReason"] == "UNKNOWN"
    assert data["downgradedAt"] > 0


def test_scan_missing_terminal_records_disk_failure(client):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"")
    (d / "translated.srt").write_bytes(b"")

    assert tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp) == [cid]
    rec = client._store.get(cid)
    assert rec.downgrade_reason == "DISK_FAILURE"
    assert rec.error == "资源不可读"


def test_scan_missing_terminal_records_volume_migration(client, tmp_path):
    ids = [
        client.post("/api/tasks", json=_payload(url=f"https://x/{i}")).json()["id"]
        for i in range(2)
    ]
    for task_id in ids:
        client._store.update(task_id, status="SUCCESS", progress=100)

    missing_root = tmp_path / "unmounted-data"
    marked = tasks_routes.scan_missing_terminal(client._store, data_dir=missing_root)
    assert set(marked) == set(ids)
    assert {client._store.get(task_id).downgrade_reason for task_id in ids} == {"VOLUME_MIGRATED"}



def test_scan_missing_terminal_not_a_directory_error(client, tmp_path, caplog):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    # 造一个同名文件代替目录
    not_a_dir = tmp_path / "file-as-datadir"
    not_a_dir.write_text("i am a file")

    with caplog.at_level("WARNING"):
        marked = tasks_routes.scan_missing_terminal(client._store, data_dir=not_a_dir)

    assert marked == [cid]
    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING
    assert rec.downgrade_reason == "USER_CLEANED"
    assert rec.downgrade_errno is not None
    assert "scan_missing_terminal data_dir 异常" in caplog.text

    data = client.get(f"/api/tasks/{cid}").json()
    assert data["downgradeReason"] == "USER_CLEANED"
    assert data["downgradeErrno"] == rec.downgrade_errno


def test_scan_missing_terminal_stat_os_error(client, tmp_path, monkeypatch, caplog):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    data_dir = tmp_path / "stat-error-dir"
    data_dir.mkdir()

    original_stat = pathlib.Path.stat

    def fake_stat(path, *args, **kwargs):
        if path == data_dir:
            raise OSError(errno.EIO, "Input/output error")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr("pathlib.Path.stat", fake_stat)

    with caplog.at_level("WARNING"):
        marked = tasks_routes.scan_missing_terminal(client._store, data_dir=data_dir)

    assert marked == [cid]
    rec = client._store.get(cid)
    assert rec.downgrade_reason == "DISK_FAILURE"
    assert rec.downgrade_errno == errno.EIO
    assert "scan_missing_terminal data_dir 异常" in caplog.text


def test_scan_missing_terminal_permission_error(client, tmp_path, monkeypatch, caplog):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    data_dir = tmp_path / "perm-denied-dir"
    data_dir.mkdir()

    def fake_iterdir(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("pathlib.Path.iterdir", fake_iterdir)

    with caplog.at_level("WARNING"):
        marked = tasks_routes.scan_missing_terminal(client._store, data_dir=data_dir)

    assert marked == [cid]
    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING
    assert rec.downgrade_reason == "DISK_FAILURE"
    assert rec.downgrade_errno == 13
    assert "scan_missing_terminal data_dir 异常" in caplog.text


def test_scan_missing_terminal_os_error_io(client, tmp_path, monkeypatch, caplog):
    import errno
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    data_dir = tmp_path / "eio-dir"
    data_dir.mkdir()

    def fake_iterdir(*args, **kwargs):
        err = OSError("Input/output error")
        err.errno = errno.EIO
        raise err

    monkeypatch.setattr("pathlib.Path.iterdir", fake_iterdir)

    with caplog.at_level("WARNING"):
        marked = tasks_routes.scan_missing_terminal(client._store, data_dir=data_dir)

    assert marked == [cid]
    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING
    assert rec.downgrade_reason == "DISK_FAILURE"
    assert rec.downgrade_errno == errno.EIO
    assert "scan_missing_terminal data_dir 异常" in caplog.text


def test_scan_missing_terminal_os_error_generic(client, tmp_path, monkeypatch, caplog):
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    data_dir = tmp_path / "generic-oserror-dir"
    data_dir.mkdir()

    def fake_iterdir(*args, **kwargs):
        err = OSError("Unknown error")
        err.errno = 999
        raise err

    monkeypatch.setattr("pathlib.Path.iterdir", fake_iterdir)

    with caplog.at_level("WARNING"):
        marked = tasks_routes.scan_missing_terminal(client._store, data_dir=data_dir)

    assert marked == [cid]
    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING
    assert rec.downgrade_reason == "UNKNOWN"
    assert rec.downgrade_errno == 999
    assert "scan_missing_terminal data_dir 异常" in caplog.text

def test_scan_missing_terminal_empty_data_dir_does_not_mark_volume_migration(client, tmp_path):
    """数据目录存在但为空（新装系统/空挂载）时，有多条 SUCCESS 任务不应被误标记为 VOLUME_MIGRATED。"""
    ids = [
        client.post("/api/tasks", json=_payload(url=f"https://x/{i}")).json()["id"]
        for i in range(2)
    ]
    for task_id in ids:
        client._store.update(task_id, status="SUCCESS", progress=100)

    empty_dir = tmp_path / "empty_data"
    empty_dir.mkdir(parents=True, exist_ok=True)

    marked = tasks_routes.scan_missing_terminal(client._store, data_dir=empty_dir)
    assert set(marked) == set(ids)
    assert {client._store.get(task_id).downgrade_reason for task_id in ids} == {"UNKNOWN"}



def test_success_download_only_task_with_missing_source_hides_outputs(client):
    """needSubtitle=False 的"仅下载"任务丢失 source.* 也算资源已丢失。"""
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    # 不落 source.* 文件，直接扫
    marked = tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp)
    assert marked == [cid]

    data = client.get(f"/api/tasks/{cid}").json()
    assert data["resourceStatus"] == RESOURCE_STATUS_MISSING
    assert data["outputs"] is None


def test_scan_missing_terminal_is_idempotent(client):
    """重复跑扫描不会再次写库，状态保持稳定。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    assert tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp) == [cid]
    # 第二次扫描，状态已经是 MISSING，应该返回空列表并不修改 updated_at 之外的字段
    rec_before = client._store.get(cid)
    assert tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp) == []
    rec_after = client._store.get(cid)
    # updated_at 在第二次扫描不应该被刷新（因为没有写）
    assert rec_before.updated_at == rec_after.updated_at
    assert rec_after.resource_status == RESOURCE_STATUS_MISSING


def test_scan_missing_terminal_single_task_id(client):
    """传入 task_id 时仅扫描并降级指定任务，不影响其它任务。"""
    cid1 = client.post("/api/tasks", json=_payload(url="https://x/1")).json()["id"]
    cid2 = client.post("/api/tasks", json=_payload(url="https://x/2")).json()["id"]

    client._store.update(cid1, status="SUCCESS", progress=100)
    client._store.update(cid2, status="SUCCESS", progress=100)

    # 仅针对 cid1 扫描
    marked = tasks_routes.scan_missing_terminal(client._store, task_id=cid1, data_dir=client._tmp)
    assert marked == [cid1]

    # cid1 被降级，cid2 依然保持 AVAILABLE
    rec1 = client._store.get(cid1)
    rec2 = client._store.get(cid2)
    assert rec1.resource_status == RESOURCE_STATUS_MISSING
    assert rec2.resource_status == RESOURCE_STATUS_AVAILABLE


def test_scan_missing_terminal_skips_non_success(client):
    """非 SUCCESS 终态（如 FAILED）即使文件不存在也不应被降级。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="FAILED", progress=40, error="boom")

    assert tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp) == []
    rec = client._store.get(cid)
    assert rec.status == "FAILED"
    assert rec.resource_status == RESOURCE_STATUS_AVAILABLE
    assert rec.error == "boom"


def test_scan_missing_terminal_keeps_success_when_artifacts_present(client):
    """SUCCESS + 文件齐备时不应被误判为 MISSING。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"VIDEO")
    (d / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    assert tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp) == []
    data = client.get(f"/api/tasks/{cid}").json()
    assert data["resourceStatus"] == RESOURCE_STATUS_AVAILABLE
    assert data["outputs"]["video"] == f"/api/tasks/{cid}/download"


def test_download_missing_video_marks_resource_missing(client):
    """下载端点遇到 SUCCESS 任务但文件不在，应降级为 MISSING 并返回'资源已删除'。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    r = client.get(f"/api/tasks/{cid}/download")
    assert r.status_code == 409
    assert r.json()["detail"] == "资源已删除"

    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING
    # 详情接口同步反映新状态
    data = client.get(f"/api/tasks/{cid}").json()
    assert data["resourceStatus"] == RESOURCE_STATUS_MISSING
    assert data["outputs"] is None


def test_download_missing_subtitle_marks_resource_missing(client):
    """仅字幕缺失：下载视频成功，下载字幕时降级。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"VIDEO")
    # 不写 translated.srt
    client._store.update(cid, status="SUCCESS", progress=100)

    r = client.get(f"/api/tasks/{cid}/subtitle")
    assert r.status_code == 409
    assert r.json()["detail"] == "资源已删除"

    rec = client._store.get(cid)
    assert rec.resource_status == RESOURCE_STATUS_MISSING


def test_download_dubbed_video_returns_generated_file(client):
    cid = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(
        cid, status="SUCCESS", progress=100, tts_status="SUCCESS",
        output_dubbed_video="output_dubbed.mp4",
    )
    dubbed = client._tmp / cid / "output_dubbed.mp4"
    dubbed.parent.mkdir(parents=True, exist_ok=True)
    dubbed.write_bytes(b"DUBBED VIDEO")

    response = client.get(f"/api/tasks/{cid}/dubbed")
    assert response.status_code == 200
    assert response.content == b"DUBBED VIDEO"
    assert response.headers["content-type"] == "video/mp4"
    assert client.head(f"/api/tasks/{cid}/dubbed").status_code == 204


def test_download_dubbed_video_reports_unavailable_artifact(client):
    cid = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(
        cid, status="SUCCESS", progress=100, tts_status="SUCCESS",
        output_dubbed_video="output_dubbed.mp4",
    )

    response = client.get(f"/api/tasks/{cid}/dubbed")
    assert response.status_code == 409
    assert response.json()["detail"] == "配音视频不可用"
    assert client.head(f"/api/tasks/{cid}/dubbed").status_code == 409
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_MISSING
    assert client.get(f"/api/tasks/{cid}").json()["outputs"] is None


def test_download_unreadable_dubbed_video_marks_resource_missing(client):
    cid = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(
        cid, status="SUCCESS", progress=100, tts_status="SUCCESS",
        output_dubbed_video="output_dubbed.mp4",
    )
    dubbed = client._tmp / cid / "output_dubbed.mp4"
    dubbed.parent.mkdir(parents=True, exist_ok=True)
    dubbed.touch()

    response = client.get(f"/api/tasks/{cid}/dubbed")
    assert response.status_code == 409
    assert response.json()["detail"] == "配音视频不可用"
    record = client._store.get(cid)
    assert record.resource_status == RESOURCE_STATUS_MISSING
    assert record.downgrade_reason == "DISK_FAILURE"


def test_download_keeps_not_generated_message_for_running_task(client):
    """非 SUCCESS 任务（流水线还在跑）下载应仍返回'尚未生成'，不动 resource_status。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="TRANSLATING", progress=50, current_step="TRANSLATING")

    r = client.get(f"/api/tasks/{cid}/download")
    assert r.status_code == 409
    assert r.json()["detail"] == "成品视频尚未生成"

    rec = client._store.get(cid)
    # 运行中任务不应当被降级
    assert rec.resource_status == RESOURCE_STATUS_AVAILABLE
    assert rec.status == "TRANSLATING"


def test_list_tasks_reflects_resource_missing(client):
    """列表接口也要反映 resourceStatus，MISSING 任务的 outputs 为 None。"""
    a = client.post("/api/tasks", json=_payload()).json()["id"]
    b = client.post("/api/tasks", json=_payload(url="https://x/2")).json()["id"]

    # a 完整，b 缺文件
    d = client._tmp / a
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.mp4").write_bytes(b"VIDEO")
    (d / "translated.srt").write_text("x", encoding="utf-8")
    client._store.update(a, status="SUCCESS", progress=100)
    client._store.update(b, status="SUCCESS", progress=100)

    marked = tasks_routes.scan_missing_terminal(client._store, data_dir=client._tmp)
    assert sorted(marked) == [b]

    listed = {item["id"]: item for item in client.get("/api/tasks").json()}
    assert listed[a]["resourceStatus"] == RESOURCE_STATUS_AVAILABLE
    assert listed[a]["outputs"]["video"] == f"/api/tasks/{a}/download"
    assert listed[b]["resourceStatus"] == RESOURCE_STATUS_MISSING
    assert listed[b]["outputs"] is None


# ---------- CORS ----------

def test_cors_allows_local_workbench_origin(client):
    r = client.options(
        "/api/tasks",
        headers={
            "Origin": "http://localhost:5273",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:5273"


def test_cors_rejects_untrusted_origin(client):
    r = client.options(
        "/api/tasks",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


def _build_dynamic_cors_harness(monkeypatch, settings_obj, *, count_constructions=False):
    import importlib
    from fastapi.middleware.cors import CORSMiddleware
    app_module = importlib.import_module("src.handler.app")

    seen_scopes = []
    construct_calls = 0
    real_cors = CORSMiddleware

    async def dummy_app(scope, receive, send):
        seen_scopes.append(scope["type"])
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

    monkeypatch.setattr(app_module, "settings", settings_obj)
    middleware = app_module.DynamicCORSMiddleware(
        dummy_app,
        allow_origins=[],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization"],
    )

    if count_constructions:
        def counting_cors(*args, **kwargs):
            nonlocal construct_calls
            construct_calls += 1
            return real_cors(*args, **kwargs)

        monkeypatch.setattr(app_module, "CORSMiddleware", counting_cors)

    return middleware, seen_scopes, lambda: construct_calls


def test_cors_reuses_cached_middleware_and_skips_non_http_scope(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from fastapi.middleware.cors import CORSMiddleware

    fake_settings = SimpleNamespace(cors_allow_origins=["http://localhost:5273"])
    middleware, seen_scopes, get_construct_calls = _build_dynamic_cors_harness(
        monkeypatch, fake_settings, count_constructions=True
    )
    assert isinstance(middleware, CORSMiddleware)

    # Non-HTTP scope should delegate straight to wrapped app without building cache.
    asyncio.run(middleware({"type": "websocket"}, None, None))
    assert seen_scopes == ["websocket"]
    assert get_construct_calls() == 0
    assert middleware._cache is None

    test_client = TestClient(middleware)
    headers = {
        "Origin": "http://localhost:5273",
        "Access-Control-Request-Method": "GET",
    }
    r1 = test_client.options("/ping", headers=headers)
    first_cached = middleware._cache[1]
    r2 = test_client.options("/ping", headers=headers)
    r3 = test_client.get("/ping", headers={"Origin": "http://localhost:5273"})

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 200
    assert r1.headers["access-control-allow-origin"] == "http://localhost:5273"
    assert get_construct_calls() == 1
    assert middleware._cache[1] is first_cached


def test_cors_rebuilds_on_origin_update_and_inplace_mutation(monkeypatch):
    from types import SimpleNamespace

    origins = ["http://localhost:5273"]
    fake_settings = SimpleNamespace(cors_allow_origins=origins)
    middleware, _, get_construct_calls = _build_dynamic_cors_harness(
        monkeypatch, fake_settings, count_constructions=True
    )

    test_client = TestClient(middleware)
    r1 = test_client.options(
        "/ping",
        headers={
            "Origin": "https://app.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r1.status_code == 400
    assert get_construct_calls() == 1

    # In-place list mutation must invalidate the tuple cache key.
    origins.append("https://app.example")
    r2 = test_client.options(
        "/ping",
        headers={
            "Origin": "https://app.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r2.status_code == 200
    assert r2.headers["access-control-allow-origin"] == "https://app.example"
    assert get_construct_calls() == 2

    # Replacing settings.cors_allow_origins removes old origin immediately.
    fake_settings.cors_allow_origins = ["https://next.example"]
    r3 = test_client.options(
        "/ping",
        headers={
            "Origin": "https://app.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    r4 = test_client.options(
        "/ping",
        headers={
            "Origin": "https://next.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r3.status_code == 400
    assert r4.status_code == 200
    assert r4.headers["access-control-allow-origin"] == "https://next.example"
    assert get_construct_calls() == 3


def test_cors_fail_closed_on_config_error_and_recovers(monkeypatch):
    from src.config.config_repository import ConfigUnavailable

    class FlakySettings:
        def __init__(self):
            self.fail = False
            self.origins = ["http://localhost:5273"]

        @property
        def cors_allow_origins(self):
            if self.fail:
                raise ConfigUnavailable("redis down")
            return self.origins

    flaky = FlakySettings()
    middleware, _, _ = _build_dynamic_cors_harness(monkeypatch, flaky)

    headers = {
        "Origin": "http://localhost:5273",
        "Access-Control-Request-Method": "GET",
    }
    test_client = TestClient(middleware)
    assert test_client.options("/ping", headers=headers).status_code == 200

    flaky.fail = True
    r_down = test_client.options("/ping", headers=headers)
    assert r_down.status_code == 400
    assert "access-control-allow-origin" not in r_down.headers

    flaky.fail = False
    r_recovered = test_client.options("/ping", headers=headers)
    assert r_recovered.status_code == 200
    assert r_recovered.headers["access-control-allow-origin"] == "http://localhost:5273"


# ---------- /api/tasks/probe 探针端点 ----------

def test_probe_returns_probe_result_shape(client, monkeypatch):
    """POST /api/tasks/probe 应把 probe_video 的 ProbeResult 翻成 TaskProbeOut，并落记录。"""
    fake = ProbeResult(
        ok=True,
        title="P",
        extractor="Generic",
        duration=9.0,
        formats_count=2,
        webpage_url="https://x/v",
        available_qualities=["1080p", "720p"],
        formats=[{"formatId": "f1", "resolution": "1080p"}],
        thumbnail="https://x/thumb.jpg",
        uploader="Test Creator",
    )
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)

    r = client.post("/api/tasks/probe", json={"url": "https://x/v"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["title"] == "P"
    assert data["extractor"] == "Generic"
    assert data["duration"] == 9.0
    assert data["formatsCount"] == 2
    assert data["webpageUrl"] == "https://x/v"
    assert data["availableQualities"] == ["1080p", "720p"]
    assert len(data["formats"]) == 1
    assert data["thumbnail"] == "https://x/thumb.jpg"
    assert data["uploader"] == "Test Creator"
    assert data["reason"] is None and data["detail"] is None
    assert data["cached"] is False
    # 落库：调用一次后历史记录里应能查到此条
    records = client._probe_store.list()
    assert len(records) == 1
    assert records[0].url == "https://x/v"
    assert bool(records[0].ok) is True
    assert records[0].title == "P"
    assert records[0].formats_count == 2
    assert records[0].available_qualities == ["1080p", "720p"]
    assert records[0].thumbnail == "https://x/thumb.jpg"
    assert records[0].uploader == "Test Creator"


def test_manual_probe_updates_shared_startup_status(client, monkeypatch):
    fake = ProbeResult(ok=True, title="Manual YouTube", formats_count=1)
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)

    response = client.post(
        "/api/tasks/probe",
        json={"url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ"},
    )
    assert response.status_code == 200

    status = client.get("/api/tasks/probe/startup-status").json()
    youtube = next(site for site in status["sites"] if site["id"] == "youtube")
    assert youtube["status"] == "ok"
    assert youtube["source"] == "manual"
    assert youtube["result"]["title"] == "Manual YouTube"


def test_probe_forwards_whitelisted_browser_cookie_source(client, monkeypatch):
    import dataclasses

    captured = {}
    fake = ProbeResult(ok=True, title="P", formats_count=1)
    monkeypatch.setattr(
        tasks_routes,
        "settings",
        dataclasses.replace(tasks_routes.settings, _allow_cookies_from_browser=True),
    )

    def fake_probe(url, **kwargs):
        captured.update(kwargs)
        return fake

    monkeypatch.setattr(tasks_routes, "probe_video", fake_probe)
    r = client.post(
        "/api/tasks/probe",
        json={"url": "https://x/v", "cookiesFromBrowser": "chrome"},
    )
    assert r.status_code == 200
    assert captured == {"cookies_from_browser": "chrome"}
    assert "cookiesFromBrowser" not in r.json()
    assert "profile" not in r.text.lower()


def test_probe_rejects_invalid_browser_cookie_source(client):
    r = client.post(
        "/api/tasks/probe",
        json={"url": "https://x/v", "cookiesFromBrowser": "/tmp/profile"},
    )
    assert r.status_code == 422


def test_probe_rejects_browser_cookies_when_disabled(client, monkeypatch):
    import dataclasses

    monkeypatch.setattr(
        tasks_routes,
        "settings",
        dataclasses.replace(tasks_routes.settings, _allow_cookies_from_browser=False),
    )
    r = client.post(
        "/api/tasks/probe",
        json={"url": "https://x/v", "cookiesFromBrowser": "chrome"},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "BROWSER_COOKIES_DISABLED"
    assert "profile" not in r.text.lower()


def test_create_task_with_custom_quality(client):
    """POST /api/tasks 支持指定 quality 参数。"""
    payload = _payload(quality="1080p")
    r = client.post("/api/tasks", json=payload)
    assert r.status_code == 201
    data = r.json()
    assert data["quality"] == "1080p"
    rec = client._store.get(data["id"])
    assert rec.quality == "1080p"


def test_probe_failure_response(client, monkeypatch):
    """失败时透传 reason / detail，并落一条 ok=False 的历史。"""
    fake = ProbeResult(ok=False, reason="yt-dlp 暂不支持这个网站或链接", detail="Unsupported URL")
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)

    r = client.post("/api/tasks/probe", json={"url": "ftp://x/"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is False
    assert data["reason"] == "yt-dlp 暂不支持这个网站或链接"
    assert data["detail"] == "Unsupported URL"
    assert data["formatsCount"] == 0
    # 失败也要落库：方便用户回看错误信息
    records = client._probe_store.list()
    assert len(records) == 1
    assert bool(records[0].ok) is False
    assert records[0].reason == "yt-dlp 暂不支持这个网站或链接"
    assert records[0].detail == "Unsupported URL"


def test_manual_probe_still_runs_in_debug_mode(client, monkeypatch):
    import dataclasses

    called = []
    fake = ProbeResult(ok=False, reason="网络不可用", detail="offline")
    monkeypatch.setattr(
        tasks_routes,
        "settings",
        dataclasses.replace(tasks_routes.settings, _debug=True),
    )

    def fake_probe(url, **_kwargs):
        called.append(url)
        return fake

    monkeypatch.setattr(tasks_routes, "probe_video", fake_probe)

    response = client.post("/api/tasks/probe", json={"url": "https://example.com/offline"})

    assert response.status_code == 200
    assert called == ["https://example.com/offline"]
    assert response.json()["reason"] == "网络不可用"


def test_probe_rejects_empty_url_422(client):
    """url 字段 min_length=1：空串应被 422 拒绝。"""
    assert client.post("/api/tasks/probe", json={"url": ""}).status_code == 422


def test_probe_rejects_missing_url_422(client):
    assert client.post("/api/tasks/probe", json={}).status_code == 422


# ---------- /api/tasks/probe/records 端点 ----------

def test_list_probe_records_default_limit(client, monkeypatch):
    """GET /api/tasks/probe/records 默认 limit=50，按时间倒序。"""
    fake = ProbeResult(ok=True, title="T", formats_count=1)
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)
    for i in range(3):
        r = client.post("/api/tasks/probe", json={"url": f"https://x/{i}"})
        assert r.status_code == 200

    res = client.get("/api/tasks/probe/records")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 3
    # 倒序：最后写入的应排第一
    assert data[0]["url"] == "https://x/2"
    assert data[2]["url"] == "https://x/0"
    # 字段对齐前端契约
    assert set(data[0].keys()) == {
        "id", "url", "ok", "title", "extractor", "duration",
        "formatsCount", "webpageUrl", "reason", "detail", "createdAt",
        "language", "availableQualities", "formats", "thumbnail", "uploader",
    }


def test_list_probe_records_respects_limit(client, monkeypatch):
    fake = ProbeResult(ok=True, title="T", formats_count=1)
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)
    for i in range(3):
        client.post("/api/tasks/probe", json={"url": f"https://x/{i}"})

    res = client.get("/api/tasks/probe/records", params={"limit": 2})
    assert res.status_code == 200
    assert len(res.json()) == 2


def test_list_probe_records_rejects_invalid_limit(client):
    """limit 越界（<1 或 >500）应被 422 拒绝。"""
    assert client.get("/api/tasks/probe/records", params={"limit": 0}).status_code == 422
    assert client.get("/api/tasks/probe/records", params={"limit": 501}).status_code == 422


def test_clear_probe_records(client, monkeypatch):
    fake = ProbeResult(ok=True, title="T", formats_count=1)
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)
    for i in range(2):
        client.post("/api/tasks/probe", json={"url": f"https://x/{i}"})

    res = client.delete("/api/tasks/probe/records")
    assert res.status_code == 200
    assert res.json() == {"deleted": 2}
    # 清空后列表为空
    assert client.get("/api/tasks/probe/records").json() == []
    # 再次清空返回 0，不报错
    res2 = client.delete("/api/tasks/probe/records")
    assert res2.status_code == 200
    assert res2.json() == {"deleted": 0}


def test_delete_probe_record(client, monkeypatch):
    fake = ProbeResult(ok=True, title="T", formats_count=1)
    monkeypatch.setattr(tasks_routes, "probe_video", lambda url, **kw: fake)
    client.post("/api/tasks/probe", json={"url": "https://x/v"})

    rid = client._probe_store.list()[0].id
    res = client.delete(f"/api/tasks/probe/records/{rid}")
    assert res.status_code == 204
    assert client.get("/api/tasks/probe/records").json() == []


def test_delete_probe_record_404_when_missing(client):
    res = client.delete("/api/tasks/probe/records/probe_doesnotexist")
    assert res.status_code == 404


def test_get_probe_startup_status(client):
    res = client.get("/api/tasks/probe/startup-status")
    assert res.status_code == 200
    data = res.json()
    assert data["state"] in {"idle", "disabled", "running", "completed"}
    assert data["total"] == 10
    assert len(data["sites"]) == 10
    assert {site["id"] for site in data["sites"]} == {
        "youtube", "vimeo", "dailymotion", "twitch", "tiktok",
        "twitter", "instagram", "acfun", "niconico", "pornhub",
    }


def test_get_ytdlp_info(client):
    """GET /api/tasks/probe/ytdlp-info 应返回提取器数量、版本和配置参数。"""
    res = client.get("/api/tasks/probe/ytdlp-info")
    assert res.status_code == 200
    data = res.json()
    assert "version" in data
    assert "extractorsCount" in data
    assert data["extractorsCount"] > 0
    assert "proxyConfigured" in data
    assert "cacheTtlSec" in data
    assert isinstance(data["cacheTtlSec"], (int, float))
    assert isinstance(data["browserCookiesEnabled"], bool)
    assert isinstance(data["jsRuntimeAvailable"], bool)
    assert "jsRuntime" in data
    assert "jsRuntimeVersion" in data


@pytest.mark.parametrize(
    ("detected", "expected_available", "expected_runtime", "expected_version"),
    [
        ({"available": True, "runtime": "deno", "version": "2.3.3", "status": "available"}, True, "deno", "2.3.3"),
        ({"available": True, "runtime": "node", "version": "22.14.0", "status": "available"}, True, "node", "22.14.0"),
        ({"available": False, "runtime": "node", "version": "20.11.1", "status": "unsupported_version"}, False, "node", "20.11.1"),
        ({"available": False, "runtime": None, "version": None, "status": "missing"}, False, None, None),
    ],
)
def test_get_ytdlp_info_reports_js_runtime(
    client, monkeypatch, detected, expected_available, expected_runtime, expected_version
):
    """GET /api/tasks/probe/ytdlp-info 应准确报告 JS 运行时名称、版本与可用性。"""
    import src.service.runtime_check as runtime_check

    monkeypatch.setattr(runtime_check, "detect_js_runtime", lambda: detected)
    res = client.get("/api/tasks/probe/ytdlp-info")
    assert res.status_code == 200
    data = res.json()
    assert data["jsRuntimeAvailable"] is expected_available
    assert data["jsRuntime"] == expected_runtime
    assert data["jsRuntimeVersion"] == expected_version


# ---------- /api/tasks/upload 上传端点边界 ----------

def _upload(client, **fields):
    """构造上传 multipart 请求；name 字段走默认值。"""
    defaults = {
        "sourceLang": "en", "targetLang": "ja", "mode": "mono",
        "burn": "hard", "model": "small", "engine": "deepseek",
        "needSubtitle": "true",
    }
    defaults.update(fields)
    return client.post(
        "/api/tasks/upload",
        data=defaults,
        files={"file": (fields["_filename"], fields.get("_content", b"VIDEO"), "video/mp4")},
    )


def test_upload_rejects_unsupported_extension_400(client, monkeypatch):
    """非视频扩展名应在创建记录前返回 400，且不入队、不落盘。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = _upload(client, _filename="clip.txt", _content=b"x", mode="mono")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert detail["code"] == "UNSUPPORTED_FORMAT"
    assert "不支持的视频格式" in detail["message"]
    assert ".mp4" in detail["limits"]["supportedFormats"]
    assert detail["suggestion"]
    assert enqueued == []


def test_upload_rejects_no_extension_400(client, monkeypatch):
    """无扩展名视为未知格式，返回 400。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = _upload(client, _filename="clip", _content=b"x")
    assert r.status_code == 400
    assert "未知" in r.json()["detail"]["message"]
    assert enqueued == []


def test_upload_normalizes_uppercase_extension(client, monkeypatch):
    """扩展名大小写不敏感：.MP4 与 .Mp4 都应被接受。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = _upload(client, _filename="A.MP4", _content=b"VIDEO")
    assert r.status_code == 201
    data = r.json()
    rec = client._store.get(data["id"])
    assert (client._tmp / data["id"] / f"source.mp4").exists()
    assert rec.title == "A"


def _count_task_dirs(base: Path) -> int:
    """统计 base 下形如 task_* 的目录数量，用于验证清理是否彻底。"""
    return sum(1 for p in base.iterdir() if p.is_dir() and p.name.startswith("task_"))


def test_upload_empty_file_400_and_cleanup(client, monkeypatch):
    """0 字节文件应被拒为 400，且任务记录与产物目录应被清理。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    released = []
    monkeypatch.setattr(tasks_routes, "release_lock", released.append)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"")
    assert r.status_code == 400
    assert "空" in r.json()["detail"]

    # 不能留任何孤儿任务或任务目录
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before
    assert enqueued == []
    assert released == []


def test_upload_save_failure_500_and_cleanup(client, monkeypatch):
    """落盘失败时记为 500，任务记录与任务目录应被清掉，避免孤儿。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    released = []
    monkeypatch.setattr(tasks_routes, "release_lock", released.append)

    def boom(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr("pathlib.Path.open", boom)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert r.status_code == 500
    assert "保存上传文件失败" in r.json()["detail"]

    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before
    assert enqueued == []
    assert released == []


def test_upload_uses_filename_stem_as_title(client, monkeypatch):
    """title 取自文件名 stem（去后缀）。"""
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", lambda tid: None)

    r = _upload(client, _filename="my-clip.mp4", _content=b"VIDEO")
    assert r.status_code == 201
    rec = client._store.get(r.json()["id"])
    assert rec.title == "my-clip"


def test_upload_title_uses_stem_for_dotted_name(client, monkeypatch):
    """以点开头的文件名（Path 中 stem 非空但带点）也应按 stem 入库。"""
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", lambda tid: None)

    # '..mp4' -> Path('..mp4').suffix == '.mp4'、stem == '.' （不会被 "" 兜底）
    r = _upload(client, _filename="..mp4", _content=b"VIDEO")
    assert r.status_code == 201
    rec = client._store.get(r.json()["id"])
    assert rec.title == "."


def test_upload_persists_need_subtitle_false(client, monkeypatch):
    """needSubtitle=false 应入库为 0，并能在响应里读到。"""
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", lambda tid: None)

    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO", needSubtitle="false")
    assert r.status_code == 201
    data = r.json()
    assert data["sourceType"] == "upload"
    assert data["needSubtitle"] is False

    rec = client._store.get(data["id"])
    assert rec.source_type == "upload"
    assert rec.need_subtitle == 0


def test_upload_invalid_enum_param_422(client, monkeypatch):
    """上传端点也对 mode/burn/engine 枚举做校验，非法值应 422。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    for bad in [{"mode": "mixed"}, {"burn": "weird"}, {"engine": "other"}]:
        r = _upload(client, _filename="clip.mp4", _content=b"VIDEO", **bad)
        assert r.status_code == 422, f"应被 422 拒绝: {bad}"
    assert enqueued == []


def test_upload_calls_enqueue_with_task_id(client, monkeypatch):
    """上传成功时 enqueue_pipeline 收到新建的 task_id。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    data = r.json()
    assert r.status_code == 201
    assert enqueued == [data["id"]]


def test_upload_allows_file_when_multipart_content_length_exceeds_max(client, monkeypatch):
    """multipart 总长度超过上限时，只要实际视频未超限仍应允许上传。"""
    import dataclasses

    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    s = dataclasses.replace(tasks_routes.settings, max_upload_mb=1)
    monkeypatch.setattr(tasks_routes, "settings", s)

    # 模拟 multipart 封装开销使请求总长度超过 1MB，但文件实际只有 4 字节。
    r = client.post(
        "/api/tasks/upload",
        headers={"Content-Length": str(2 * 1024 * 1024)},
        data={
            "sourceLang": "en", "targetLang": "ja", "mode": "mono",
            "burn": "hard", "model": "small", "engine": "deepseek",
            "needSubtitle": "true",
        },
        files={"file": ("clip.mp4", b"VIDEO", "video/mp4")},
    )
    assert r.status_code == 201
    assert enqueued == [r.json()["id"]]


def test_upload_streaming_bytes_exceeds_max_413_and_cleanup(client, monkeypatch):
    """流式写入过程中累计大小超过 max_upload_mb 触发 413 并清理落盘文件及 DB 记录。"""
    import dataclasses
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    s = dataclasses.replace(tasks_routes.settings, max_upload_mb=1)
    monkeypatch.setattr(tasks_routes, "settings", s)

    # 构造超过 1MB (1024 * 1024) 的内容 (1.5MB)
    large_content = b"X" * (1500 * 1024)
    before = _count_task_dirs(client._tmp)

    # 不发 Content-Length，以强制走流式 copy 字节统计逻辑
    r = client.post(
        "/api/tasks/upload",
        data={
            "sourceLang": "en", "targetLang": "ja", "mode": "mono",
            "burn": "hard", "model": "small", "engine": "deepseek",
            "needSubtitle": "true",
        },
        files={"file": ("clip.mp4", large_content, "video/mp4")},
    )
    assert r.status_code == 413
    detail = r.json()["detail"]
    assert detail["code"] == "UPLOAD_TOO_LARGE"
    assert "超过最大限制" in detail["message"]
    assert enqueued == []
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_creates_atomic_source_file_and_no_part_remaining(client, monkeypatch):
    """上传成功后，正式文件 source.mp4 存在，且不残留 .part 文件。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    r = _upload(client, _filename="clip.mp4", _content=b"ATOMIC_VIDEO")
    assert r.status_code == 201
    tid = r.json()["id"]
    tdir = client._tmp / tid

    assert (tdir / "source.mp4").exists()
    assert (tdir / "source.mp4").read_bytes() == b"ATOMIC_VIDEO"
    assert not (tdir / "source.mp4.part").exists()


def test_upload_probe_duration_none_400_and_cleanup(client, monkeypatch):
    """probe_duration 返回 None 时（如 ffprobe 缺失或解析失败）返回 400 并清理记录与目录。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    monkeypatch.setattr(tasks_routes, "probe_duration", lambda path, bin_path: None)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="corrupted.mp4", _content=b"CORRUPTED_VIDEO_HEADER")
    assert r.status_code == 400
    assert "无法解析视频时长" in r.json()["detail"]
    assert enqueued == []
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_duration_exceeds_max_400_and_cleanup(client, monkeypatch):
    """视频时长超过 max_video_minutes 时返回 400 并清理已建记录与目录。"""
    import dataclasses
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    s = dataclasses.replace(tasks_routes.settings, max_video_minutes=10)
    monkeypatch.setattr(tasks_routes, "settings", s)
    # mock probe_duration 返回 601 秒 (10.01 分钟 > 10 分钟)
    monkeypatch.setattr(tasks_routes, "probe_duration", lambda path, bin_path: 601.0)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert detail["code"] == "UPLOAD_DURATION_EXCEEDED"
    assert "视频时长" in detail["message"]
    assert "超过最大限制" in detail["message"]
    assert detail["limits"] == {"maxMinutes": 10, "durationMinutes": 10.0}
    assert detail["suggestion"]
    assert enqueued == []
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_probe_duration_exception_500_and_cleanup(client, monkeypatch):
    """probe_duration 抛出未预期异常时返回 500，并清理数据库记录与任务目录。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)

    def boom(_path, _bin):
        raise RuntimeError("ffprobe crashed")

    monkeypatch.setattr(tasks_routes, "probe_duration", boom)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert r.status_code == 500
    assert "视频时长探测失败" in r.json()["detail"]
    assert enqueued == []
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_replace_exception_500_and_cleanup(client, monkeypatch):
    """dest_part.replace 抛出异常时返回 500，不入队并清理数据库记录与 .part 文件。"""
    enqueued = []
    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", enqueued.append)
    orig_replace = pathlib.Path.replace

    def boom(self, target):
        if self.name.endswith(".part"):
            raise OSError("rename failed")
        return orig_replace(self, target)

    monkeypatch.setattr(pathlib.Path, "replace", boom)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert r.status_code == 500
    assert "提交上传任务失败" in r.json()["detail"]
    assert enqueued == []
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_enqueue_exception_500_and_cleanup(client, monkeypatch):
    """enqueue_pipeline 抛出异常时返回 500，并回滚数据库记录与已落盘的源视频目录。"""
    attempted = []

    def boom(task_id):
        attempted.append(task_id)
        raise RuntimeError("executor down")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", boom)

    before = _count_task_dirs(client._tmp)
    r = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert r.status_code == 500
    assert "提交上传任务失败" in r.json()["detail"]
    assert len(attempted) == 1
    assert client.get("/api/tasks").json() == []
    assert _count_task_dirs(client._tmp) == before


def test_upload_enqueue_failure_keeps_claimed_task_and_source(client, monkeypatch):
    def fail_after_claim(task_id):
        client._store.update(task_id, status="TRANSCRIBING", current_step="TRANSCRIBING")
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", fail_after_claim)

    response = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert response.status_code == 500
    assert "提交上传任务失败" in response.json()["detail"]
    records = client._store.list()
    assert len(records) == 1
    assert records[0].status == "TRANSCRIBING"
    assert (client._tmp / records[0].id / "source.mp4").read_bytes() == b"VIDEO"


def test_upload_enqueue_failure_preserves_error_when_cleanup_fails(client, monkeypatch):
    def fail_enqueue(task_id):
        raise RuntimeError("queue unavailable")

    def fail_delete(task_id, expected_statuses):
        raise RuntimeError("store unavailable")

    monkeypatch.setattr(tasks_routes, "enqueue_pipeline", fail_enqueue)
    monkeypatch.setattr(client._store, "delete_if_status", fail_delete)

    response = _upload(client, _filename="clip.mp4", _content=b"VIDEO")
    assert response.status_code == 500
    assert "提交上传任务失败" in response.json()["detail"]
    (record,) = client._store.list()
    assert (client._tmp / record.id / "source.mp4").read_bytes() == b"VIDEO"


# ---------- to_out() 链路新增字段透出 ----------

def test_to_out_exposes_source_type_and_need_subtitle():
    """TaskOut 应携带 sourceType / needSubtitle，与前端契约对齐。"""
    rec = TaskRecord(
        id="task_abc", url="u", source_lang="en", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        source_type="upload", need_subtitle=0,
    )
    out = to_out(rec)
    assert out.sourceType == "upload"
    assert out.needSubtitle is False


def test_to_out_need_subtitle_field_defaults_to_true():
    """need_subtitle 默认 1（True）应翻为 needSubtitle=true。"""
    rec = TaskRecord(
        id="t", url="u", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
    )
    out = to_out(rec)
    assert out.sourceType == "url"
    assert out.needSubtitle is True


def test_to_out_success_with_subtitle_when_need_subtitle_true():
    """SUCCESS + need_subtitle=True：outputs 应同时含 video / subtitle。"""
    rec = TaskRecord(
        id="task_x", url="u", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        status="SUCCESS", need_subtitle=1,
    )
    out = to_out(rec)
    assert out.outputs == {
        "video": "/api/tasks/task_x/download",
        "subtitle": "/api/tasks/task_x/subtitle",
    }


def test_to_out_success_without_subtitle_when_need_subtitle_false():
    """SUCCESS + need_subtitle=False：outputs 只含 video（仅下载场景无字幕）。"""
    rec = TaskRecord(
        id="task_y", url="u", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        status="SUCCESS", need_subtitle=0,
    )
    out = to_out(rec)
    assert out.outputs == {"video": "/api/tasks/task_y/download"}
    assert "subtitle" not in out.outputs


def test_to_out_non_success_no_outputs():
    """非 SUCCESS 状态不应有 outputs，避免把未烧录路径暴露给前端。"""
    rec = TaskRecord(
        id="task_z", url="u", source_lang="auto", target_lang="zh-CN",
        mode="mono", burn="hard", model="small", engine="deepseek",
        status="BURNING", progress=90, current_step="BURNING",
        need_subtitle=1,
    )
    out = to_out(rec)
    assert out.outputs is None


# ---------- _resolve_video 下载回退 ----------

def test_resolve_video_prefers_output_mp4(client, monkeypatch, tmp_path):
    """output.mp4 存在时优先返回它（烧录成品）。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")
    (d / "output.mp4").write_bytes(b"OUT")

    assert tasks_routes._resolve_video(cid) == d / "output.mp4"


def test_resolve_video_falls_back_to_source_when_no_output(client, tmp_path):
    """output.mp4 缺失但 source.* 存在 -> 回退到 source.*。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")

    assert tasks_routes._resolve_video(cid) == d / "source.mp4"


def test_resolve_video_supports_other_source_extension(client, tmp_path):
    """source.* 兼容任意扩展名（mkv / mov / webm 等）。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mkv").write_bytes(b"SRC")

    assert tasks_routes._resolve_video(cid) == d / "source.mkv"


def test_resolve_video_returns_none_when_missing(client, tmp_path):
    """目录或文件都不存在时返回 None。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    assert tasks_routes._resolve_video(cid) is None


def test_resolve_video_ignores_part_file(client, tmp_path):
    """yt-dlp 下载中的 source.<ext>.part 临时文件必须被过滤，不能作为成品/源视频返回。"""
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4.part").write_bytes(b"PARTIAL_BYTES")

    assert tasks_routes._resolve_video(cid) is None


def test_download_video_returns_409_during_downloading_with_part_file(client, tmp_path):
    """仅下载模式在 DOWNLOADING 期间存在 .part 临时文件时，调 /download 必须返回 409 拒绝。"""
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    client._store.update(cid, status="DOWNLOADING", progress=30)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4.part").write_bytes(b"PARTIAL_BYTES")

    r = client.get(f"/api/tasks/{cid}/download")
    assert r.status_code == 409
    assert r.json()["detail"] == "成品视频尚未生成"


def test_download_only_task_serves_source_without_output(client):
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")

    url = f"/api/tasks/{cid}/download"
    r = client.get(url)
    assert r.status_code == 200
    assert r.content == b"SRC"
    assert client.head(url).status_code == 204
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_subtitle_task_download_marks_output_missing_when_only_source_exists(client, method):
    cid = client.post("/api/tasks", json=_payload(needSubtitle=True)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE

    task_url = f"/api/tasks/{cid}"
    response = client.request(method, f"{task_url}/download")
    assert response.status_code == 409
    if method == "GET":
        assert response.json()["detail"] == "资源已删除"
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_MISSING
    detail = client.get(task_url).json()
    assert detail["status"] == "SUCCESS"
    assert detail["resourceStatus"] == RESOURCE_STATUS_MISSING
    assert detail["outputs"] is None

    source = client.get(f"{task_url}/source")
    assert source.status_code == 200
    assert source.content == b"SRC"
    assert client.head(f"{task_url}/source").status_code == 204


@pytest.mark.parametrize("need_subtitle", [False, True])
@pytest.mark.parametrize(("burn", "other_burn"), [("hard", "soft"), ("soft", "hard")])
def test_download_prefers_matching_output_then_legacy_output(client, need_subtitle, burn, other_burn):
    cid = client.post("/api/tasks", json=_payload(needSubtitle=need_subtitle, burn=burn)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "source.mp4").write_bytes(b"SRC")
    (d / f"output_{other_burn}.mp4").write_bytes(b"OTHER_MODE")
    (d / "output.mp4").write_bytes(b"LEGACY")
    preferred = d / f"output_{burn}.mp4"
    preferred.write_bytes(b"PREFERRED")

    url = f"/api/tasks/{cid}/download"
    response = client.get(url)
    assert response.status_code == 200
    assert response.content == b"PREFERRED"
    assert client.head(url).status_code == 204

    preferred.unlink()
    response = client.get(url)
    assert response.status_code == 200
    assert response.content == b"LEGACY"
    assert client.head(url).status_code == 204


def test_download_subtitle_409_when_need_subtitle_false(client):
    """need_subtitle=False 的任务不应能下载字幕（链路不会生成）。"""
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100, need_subtitle=0)
    r_missing = client.get(f"/api/tasks/{cid}/subtitle")
    assert r_missing.status_code == 409
    assert r_missing.json()["detail"] == "译文字幕尚未生成"
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE

    # 即使存在残留物理文件也不应被读取或返回，且不应触发资源缺失降级
    task_path = client._tmp / cid
    task_path.mkdir(parents=True, exist_ok=True)
    (task_path / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nleftover\n", encoding="utf-8")
    (task_path / "original.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")

    r = client.get(f"/api/tasks/{cid}/subtitle")
    assert r.status_code == 409
    assert r.json()["detail"] == "译文字幕尚未生成"
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE

    r_orig = client.get(f"/api/tasks/{cid}/subtitle?locale=original&format=vtt")
    assert r_orig.status_code == 409
    assert r_orig.json()["detail"] == "原文字幕尚未生成"
    assert client._store.get(cid).resource_status == RESOURCE_STATUS_AVAILABLE


def test_download_subtitle_variants_locale_and_format(client):
    """字幕下载支持 locale=translated|original 与 format=srt|vtt，不传参保持 100% 兼容。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "translated.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nHello\n你好\n",
        encoding="utf-8",
    )
    (d / "original.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nHello\n",
        encoding="utf-8",
    )

    # 默认无参：译文 SRT
    r_default = client.get(f"/api/tasks/{cid}/subtitle")
    assert r_default.status_code == 200
    assert "application/x-subrip" in r_default.headers["content-type"]
    assert f"{cid}.srt" in r_default.headers["content-disposition"]
    assert "你好" in r_default.text

    # 译文 VTT
    r_tr_vtt = client.get(f"/api/tasks/{cid}/subtitle?format=vtt")
    assert r_tr_vtt.status_code == 200
    assert r_tr_vtt.headers["content-type"].startswith("text/vtt")
    assert f"{cid}.vtt" in r_tr_vtt.headers["content-disposition"]
    assert not r_tr_vtt.content.startswith(b"\xef\xbb\xbf")
    assert r_tr_vtt.text == "WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nHello\n你好\n"

    # 原文 SRT
    r_orig_srt = client.get(f"/api/tasks/{cid}/subtitle?locale=original")
    assert r_orig_srt.status_code == 200
    assert "application/x-subrip" in r_orig_srt.headers["content-type"]
    assert f"{cid}.original.srt" in r_orig_srt.headers["content-disposition"]
    assert "Hello" in r_orig_srt.text
    assert "你好" not in r_orig_srt.text

    # 原文 VTT
    r_orig_vtt = client.get(f"/api/tasks/{cid}/subtitle?locale=original&format=vtt")
    assert r_orig_vtt.status_code == 200
    assert r_orig_vtt.headers["content-type"].startswith("text/vtt")
    assert f"{cid}.original.vtt" in r_orig_vtt.headers["content-disposition"]
    assert r_orig_vtt.text == "WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nHello\n"


def test_download_subtitle_original_missing_does_not_downgrade_resource_status(client):
    """original.srt 缺失返回 409，但不得把整单 resource_status 降级为 MISSING。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100, resource_status="AVAILABLE")
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)
    (d / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")

    r = client.get(f"/api/tasks/{cid}/subtitle?locale=original")
    assert r.status_code == 409
    assert client._store.get(cid).resource_status == "AVAILABLE"


def test_download_subtitle_not_found_and_invalid_params(client):
    """不存在的任务返回 404；非法 locale 或 format 返回 422。"""
    assert client.get("/api/tasks/nonexistent_task_id/subtitle?locale=original&format=vtt").status_code == 404

    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    assert client.get(f"/api/tasks/{cid}/subtitle?locale=unknown").status_code == 422
    assert client.get(f"/api/tasks/{cid}/subtitle?format=ssa").status_code == 422


def test_success_task_outputs_skip_subtitle_when_need_subtitle_false(client):
    """SUCCESS 且 needSubtitle=False 时 GET 任务的 outputs 不应含 subtitle 键。"""
    cid = client.post("/api/tasks", json=_payload(needSubtitle=False)).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100, need_subtitle=0)
    data = client.get(f"/api/tasks/{cid}").json()
    assert data["outputs"] == {"video": f"/api/tasks/{cid}/download"}
    assert "subtitle" not in data["outputs"]


# ---------- POST /api/tasks/{id}/folder 端点安全测试 ----------

def test_open_task_folder_succeeds(client, monkeypatch):
    """合法 task_id 且目录存在时，调用 _open_folder 成功打开。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    d = client._tmp / cid
    d.mkdir(parents=True, exist_ok=True)

    opened = []
    monkeypatch.setattr(tasks_routes.subprocess, "Popen", lambda cmd, **kw: opened.append(cmd))

    r = client.post(f"/api/tasks/{cid}/folder")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert len(opened) == 1
    assert str(d.resolve()) in opened[0]


def test_open_task_folder_invalid_task_id_400(client):
    """非 task_ 前缀或含非法字符的 task_id 应返回 400。"""
    invalid_ids = [
        "invalid_id",
        "task_123\\sub",
        "task_123;rm",
        "task_123&calc",
        "task_123|calc",
    ]
    for bad_id in invalid_ids:
        r = client.post(f"/api/tasks/{bad_id}/folder")
        assert r.status_code == 400
        assert "task_id 格式不符合规范" in r.json()["detail"]


def test_open_task_folder_not_found_404(client):
    """不存在的任务返回 404。"""
    r = client.post("/api/tasks/task_12345678/folder")
    assert r.status_code == 404


def test_open_task_folder_dir_not_generated_409(client):
    """任务存在但磁盘目录尚未生成时返回 409。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    # 保证目录不存在
    d = client._tmp / cid
    if d.exists():
        d.rmdir()

    r = client.post(f"/api/tasks/{cid}/folder")
    assert r.status_code == 409
    assert "任务目录尚未生成" in r.json()["detail"]


def test_open_task_folder_path_traversal_400(client, monkeypatch):
    """即便通过 DB 校验，若 task_dir 解出的路径在 data_dir 之外，应返回 400 拒绝。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    outside_dir = client._tmp.parent / "outside"
    outside_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(tasks_routes, "task_dir", lambda tid: outside_dir)

    r = client.post(f"/api/tasks/{cid}/folder")
    assert r.status_code == 400
    assert "任务目录路径非法" in r.json()["detail"]


# ---------- SSE 进度流端点与事件 ----------

def test_sse_stream_terminal_emits_end_event(client):
    """终态任务进 SSE 流应立即推送 event: end 并结束。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    assert any(line == "event: end" for line in lines)
    assert any("data: {" in line for line in lines)


def test_sse_stream_timeout_emits_reconnect_event(client, monkeypatch):
    """到达 SUBTRANS_STREAM_TIMEOUT_SEC 超时时间后应推送 retry 与 event: reconnect 并断开。"""
    import dataclasses
    from src.config import settings
    cid = client.post("/api/tasks", json=_payload()).json()["id"]

    # 替换超时配置为 0 秒（立即触发超时重连）
    monkeypatch.setattr(tasks_routes, "settings", dataclasses.replace(settings, stream_timeout_sec=0))

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    assert "retry: 1000" in lines
    assert "event: reconnect" in lines
    assert 'data: {"retry":1000,"error":"stream timeout"}' in lines
    assert "event: timeout" not in lines


def test_sse_stream_keepalive(client, monkeypatch):
    """连续无状态变化时，应推送心跳保活行 :keepalive。"""
    import time
    cid = client.post("/api/tasks", json=_payload()).json()["id"]

    # 模拟 time.time，让第二次循环判定 15 秒已过，触发 keepalive
    times = [100.0, 100.0, 100.0, 120.0, 120.0]
    monkeypatch.setattr(time, "time", lambda: times.pop(0) if times else 120.0)

    sleep_count = 0
    def fake_sleep(sec):
        nonlocal sleep_count
        sleep_count += 1
        if sleep_count >= 2:
            client._store.update(cid, status="SUCCESS", progress=100)

    monkeypatch.setattr(time, "sleep", fake_sleep)

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    assert ":keepalive" in lines


def test_sse_payload_calls_to_out_once(client):
    """sse_payload 单次序列化仅调用一次 to_out(rec) 且输出结构一致。"""
    import json
    from src.service.task import task_runtime

    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    rec_running = client._store.get(cid)
    assert rec_running is not None

    call_count = 0

    def counting_to_out(rec):
        nonlocal call_count
        call_count += 1
        return to_out(rec)

    raw_running = task_runtime.sse_payload(rec_running, to_out=counting_to_out)
    assert call_count == 1
    assert raw_running.startswith("data: ") and raw_running.endswith("\n\n")
    expected_running = to_out(rec_running)
    assert json.loads(raw_running.removeprefix("data: ").strip()) == {
        "id": rec_running.id,
        "status": rec_running.status,
        "progress": rec_running.progress,
        "currentStep": rec_running.current_step,
        "title": rec_running.title,
        "error": rec_running.error,
        "errorCode": rec_running.error_code,
        "resourceStatus": expected_running.resourceStatus,
        "outputs": expected_running.outputs,
        "ttsStatus": expected_running.ttsStatus,
        "ttsError": expected_running.ttsError,
    }

    client._store.update(
        cid,
        status="SUCCESS",
        progress=100,
        current_step="done",
        title="Demo",
        output_video="/tmp/out.mp4",
        output_subtitle="/tmp/out.srt",
    )
    rec_done = client._store.get(cid)
    assert rec_done is not None

    call_count = 0
    raw_done = task_runtime.sse_payload(rec_done, to_out=counting_to_out)
    assert call_count == 1
    expected_done = to_out(rec_done)
    assert json.loads(raw_done.removeprefix("data: ").strip()) == {
        "id": rec_done.id,
        "status": rec_done.status,
        "progress": rec_done.progress,
        "currentStep": rec_done.current_step,
        "title": rec_done.title,
        "error": rec_done.error,
        "errorCode": rec_done.error_code,
        "resourceStatus": expected_done.resourceStatus,
        "outputs": expected_done.outputs,
        "ttsStatus": expected_done.ttsStatus,
        "ttsError": expected_done.ttsError,
    }


def test_sse_stream_calls_to_out_once_per_emitted_event(client, monkeypatch):
    """SSE 端点每发送一条事件仅触发一次 to_out 调用。"""
    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="SUCCESS", progress=100)

    call_count = 0

    def counting_to_out(rec):
        nonlocal call_count
        call_count += 1
        return to_out(rec)

    monkeypatch.setattr(tasks_routes, "to_out", counting_to_out)

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    assert "event: end" in lines
    assert call_count == 1


def test_sse_stream_emits_event_when_current_step_changes_at_same_progress(client, monkeypatch):
    """相同 status 和 progress 下 current_step 变化应立即推送新 SSE 事件并保持去重。"""
    import json
    import time

    cid = client.post("/api/tasks", json=_payload()).json()["id"]
    client._store.update(cid, status="DOWNLOADING", progress=10, current_step="step_one")

    monkeypatch.setattr(time, "time", lambda: 100.0)

    sleep_count = 0

    def fake_sleep(sec):
        nonlocal sleep_count
        sleep_count += 1
        if sleep_count == 1:
            # 保持 status/progress/current_step 不变，验证去重不重复发送
            return
        if sleep_count == 2:
            # 仅变更 current_step，保持 status 与 progress 不变
            client._store.update(cid, current_step="step_two")
            return
        client._store.update(cid, status="SUCCESS", progress=100, current_step="done")

    monkeypatch.setattr(time, "sleep", fake_sleep)

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    payloads = [json.loads(line[len("data: "):]) for line in lines if line.startswith("data: ")]
    assert [(p["status"], p["progress"], p["currentStep"]) for p in payloads] == [
        ("DOWNLOADING", 10, "step_one"),
        ("DOWNLOADING", 10, "step_two"),
        ("SUCCESS", 100, "done"),
    ]
    assert lines.count("event: end") == 1


def test_sse_payload_includes_tts_fields_and_caches_to_out():
    """sse_payload 应只调用一次 to_out 并输出 ttsStatus / ttsError。"""
    import json
    from src.service.task import task_runtime

    for tts_status, tts_error in [
        ("DISABLED", None),
        ("PENDING", None),
        ("SUCCESS", None),
        ("FAILED", "Kokoro 模型加载失败"),
    ]:
        rec = TaskRecord(
            id="task_sse_1",
            url="https://example.com/v",
            source_lang="en",
            target_lang="zh-CN",
            mode="bilingual",
            burn="soft",
            model="small",
            engine="deepseek",
            status="SUCCESS" if tts_status in {"SUCCESS", "FAILED"} else "DUBBING",
            progress=100 if tts_status in {"SUCCESS", "FAILED"} else 99,
            tts_enabled=0 if tts_status == "DISABLED" else 1,
            tts_status=tts_status,
            tts_error=tts_error,
        )
        calls = 0

        def counting_to_out(item):
            nonlocal calls
            calls += 1
            return to_out(item)

        frame = task_runtime.sse_payload(rec, to_out=counting_to_out)
        assert calls == 1
        assert frame.startswith("data: ")
        payload = json.loads(frame.removeprefix("data: ").strip())
        assert payload["ttsStatus"] == tts_status
        assert payload["ttsError"] == tts_error


def test_sse_stream_terminal_tts_success_and_failed_payload(client):
    """终态 SSE event: end 应包含 ttsStatus 与 ttsError，并正确透出 outputs.dubbedVideo。"""
    import json

    cid_ok = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(
        cid_ok,
        status="SUCCESS",
        progress=100,
        tts_status="SUCCESS",
        tts_error=None,
    )
    with client.stream("GET", f"/api/tasks/{cid_ok}/stream") as res:
        lines_ok = [line for line in res.iter_lines() if line]
    assert res.status_code == 200
    assert "event: end" in lines_ok
    data_line_ok = next(line for line in lines_ok if line.startswith("data: "))
    payload_ok = json.loads(data_line_ok.removeprefix("data: "))
    assert payload_ok["ttsStatus"] == "SUCCESS"
    assert payload_ok["ttsError"] is None
    assert payload_ok["outputs"]["dubbedVideo"] == f"/api/tasks/{cid_ok}/dubbed"

    cid_fail = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(
        cid_fail,
        status="SUCCESS",
        progress=100,
        tts_status="FAILED",
        tts_error="Kokoro 模型未就绪",
    )
    with client.stream("GET", f"/api/tasks/{cid_fail}/stream") as res:
        lines_fail = [line for line in res.iter_lines() if line]
    assert res.status_code == 200
    assert "event: end" in lines_fail
    data_line_fail = next(line for line in lines_fail if line.startswith("data: "))
    payload_fail = json.loads(data_line_fail.removeprefix("data: "))
    assert payload_fail["ttsStatus"] == "FAILED"
    assert payload_fail["ttsError"] == "Kokoro 模型未就绪"
    assert "dubbedVideo" not in (payload_fail["outputs"] or {})


def test_sse_stream_pushes_when_tts_status_changes_at_same_progress(client, monkeypatch):
    """status 与 progress 未变但 tts_status 变化时，SSE 仍应推送增量帧。"""
    import json
    import time

    cid = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(cid, status="DUBBING", progress=99, tts_status="RUNNING")

    step = 0

    def fake_sleep(sec):
        nonlocal step
        step += 1
        if step == 1:
            client._store.update(cid, status="DUBBING", progress=99, tts_status="FAILED", tts_error="合成超时")
        elif step >= 2:
            client._store.update(cid, status="SUCCESS", progress=100, tts_status="FAILED", tts_error="合成超时")

    monkeypatch.setattr(time, "sleep", fake_sleep)

    with client.stream("GET", f"/api/tasks/{cid}/stream") as res:
        lines = [line for line in res.iter_lines() if line]

    assert res.status_code == 200
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in lines
        if line.startswith("data: ")
    ]
    assert len(payloads) == 3
    assert [(p["status"], p["progress"], p["ttsStatus"], p["ttsError"]) for p in payloads] == [
        ("DUBBING", 99, "RUNNING", None),
        ("DUBBING", 99, "FAILED", "合成超时"),
        ("SUCCESS", 100, "FAILED", "合成超时"),
    ]

    cid_ok = client.post("/api/tasks", json=_payload(ttsEnabled=True)).json()["id"]
    client._store.update(cid_ok, status="DUBBING", progress=99, tts_status="RUNNING")
    step_ok = 0

    def fake_sleep_ok(sec):
        nonlocal step_ok
        step_ok += 1
        if step_ok == 1:
            client._store.update(cid_ok, status="DUBBING", progress=99, tts_status="SUCCESS")
        elif step_ok >= 2:
            client._store.update(cid_ok, status="SUCCESS", progress=100, tts_status="SUCCESS")

    monkeypatch.setattr(time, "sleep", fake_sleep_ok)

    with client.stream("GET", f"/api/tasks/{cid_ok}/stream") as res_ok:
        lines_ok = [line for line in res_ok.iter_lines() if line]

    assert res_ok.status_code == 200
    assert "event: end" in lines_ok
    payloads_ok = [
        json.loads(line.removeprefix("data: "))
        for line in lines_ok
        if line.startswith("data: ")
    ]
    assert [(p["status"], p["progress"], p["ttsStatus"]) for p in payloads_ok] == [
        ("DUBBING", 99, "RUNNING"),
        ("DUBBING", 99, "SUCCESS"),
        ("SUCCESS", 100, "SUCCESS"),
    ]
    assert payloads_ok[-1]["outputs"]["dubbedVideo"] == f"/api/tasks/{cid_ok}/dubbed"


def test_create_task_duplicate_url_returns_existing_task_id(client):
    first = client.post("/api/tasks", json=_payload())
    duplicate = client.post("/api/tasks", json=_payload())
    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "TASK_ALREADY_RUNNING"
    assert duplicate.json()["detail"]["taskId"] == first.json()["id"]


@pytest.mark.parametrize(
    "path",
    [
        "/tasks",
        "/mcp",
        "/preview",
        "/editor",
        "/probe",
        "/storage",
        "/drive",
        "/settings",
        "/model-settings",
    ],
)
def test_spa_routes_fallback_returns_index_html(client, path):
    """前端 SPA 深链接刷新或直访应回退到 web/index.html 并返回 200。"""
    index_html = (pathlib.Path(__file__).resolve().parents[1] / "web" / "index.html").read_bytes()
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert r.content == index_html


def test_unknown_static_path_returns_404(client):
    """未注册为 SPA 路由且不存在于 web/ 的路径应返回 404。"""
    r = client.get("/nonexistent-spa-route")
    assert r.status_code == 404


def test_openapi_version_matches_api_version(client):
    """默认 app 的 OpenAPI info.version 应与 _api_version() 一致。"""
    import importlib

    app_module = importlib.import_module("src.handler.app")
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert r.json()["info"]["version"] == app_module._api_version()


def test_openapi_version_reads_installed_package_metadata(monkeypatch):
    """已安装包元数据存在时，create_app 的 OpenAPI info.version 应与包版本一致。"""
    import importlib

    app_module = importlib.import_module("src.handler.app")
    queried: list[str] = []

    def _fake_version(pkg: str) -> str:
        queried.append(pkg)
        return "1.0.2"

    monkeypatch.setattr(app_module, "version", _fake_version)
    assert app_module._api_version() == "1.0.2"

    fresh_app = app_module.create_app()
    assert fresh_app.version == "1.0.2"
    r = TestClient(fresh_app).get("/openapi.json")
    assert r.status_code == 200
    assert r.json()["info"]["version"] == "1.0.2"
    assert queried == ["translatedsubs-backend", "translatedsubs-backend"]


def test_openapi_version_falls_back_when_package_metadata_missing(monkeypatch):
    """无包元数据环境下 _api_version 与 create_app 应安全回退为 0.1.0 而不抛异常。"""
    import importlib
    from importlib.metadata import PackageNotFoundError

    app_module = importlib.import_module("src.handler.app")

    def _raise_missing(_pkg: str) -> str:
        raise PackageNotFoundError("translatedsubs-backend")

    monkeypatch.setattr(app_module, "version", _raise_missing)
    assert app_module._api_version() == "0.1.0"

    fallback_app = app_module.create_app()
    assert fallback_app.version == "0.1.0"
    r = TestClient(fallback_app).get("/openapi.json")
    assert r.status_code == 200
    assert r.json()["info"]["version"] == "0.1.0"


def test_task_subtitle_style_persisted_and_ass_export_downloadable(client, monkeypatch):
    """创建任务时透传并持久化 subtitleStyle，且支持导出 .ass 字幕文件。"""
    import json
    from src.core.srt_utils import Subtitle, write_srt

    r = client.post("/api/tasks", json=_payload(mode="bilingual", subtitleStyle="dark_box"))
    assert r.status_code == 201
    data = r.json()
    assert data["subtitleStyle"] == "dark_box"
    tid = data["id"]

    rec = client._store.get(tid)
    assert rec.subtitle_style == "dark_box"
    plan = json.loads(rec.plugin_plan_json)
    assert plan["slots"]["render.subtitle"]["config"]["style"] == "dark_box"

    # 上传任务也支持 subtitleStyle 表单字段
    upload_r = client.post(
        "/api/tasks/upload",
        data={
            "sourceLang": "en",
            "targetLang": "zh-CN",
            "mode": "bilingual",
            "burn": "hard",
            "model": "local:tiny",
            "engine": "deepseek",
            "needSubtitle": "true",
            "subtitleStyle": "mobile_large",
        },
        files={"file": ("clip.mp4", b"VIDEO", "video/mp4")},
    )
    assert upload_r.status_code == 201
    assert upload_r.json()["subtitleStyle"] == "mobile_large"

    # 准备 translated.srt 并验证 ?format=ass 动态生成与 subtitles.ass 文件直出
    task_dir = client._tmp / tid
    task_dir.mkdir(parents=True, exist_ok=True)
    write_srt([Subtitle(1, 0.0, 2.0, "Hello\n你好")], task_dir / "translated.srt")
    client._store.update(tid, status="SUCCESS", progress=100)

    ass_resp = client.get(f"/api/tasks/{tid}/subtitle?format=ass")
    assert ass_resp.status_code == 200
    assert "[Script Info]" in ass_resp.text
    assert ",3," in ass_resp.text  # dark_box BorderStyle=3
    assert "Hello" in ass_resp.text
    assert "你好" in ass_resp.text

    # 任务目录存在 subtitles.ass 时可通过 /file 浏览下载且优先返回落盘文件
    (task_dir / "subtitles.ass").write_text("[Script Info]\n; persisted ass\n", encoding="utf-8")
    file_resp = client.get(f"/api/tasks/{tid}/file", params={"path": "subtitles.ass"})
    assert file_resp.status_code == 200
    assert "; persisted ass" in file_resp.text
    ass_persisted_resp = client.get(f"/api/tasks/{tid}/subtitle?format=ass")
    assert ass_persisted_resp.status_code == 200
    assert "; persisted ass" in ass_persisted_resp.text

    bad_fmt = client.get(f"/api/tasks/{tid}/subtitle?format=ssa")
    assert bad_fmt.status_code == 422


def test_download_subtitle_ass_respects_mono_mode_original_locale_and_freshness(client):
    """?format=ass 在单语多行、原文字幕、软字幕以及旧 subtitles.ass 过期时保持正确内容。"""
    import os
    from src.core.srt_utils import Subtitle, write_srt

    # 1. mode="mono" 含两行字幕时，?format=ass 不应拆分为双语或颠倒行序
    mono_id = client.post("/api/tasks", json=_payload(mode="mono", burn="hard")).json()["id"]
    client._store.update(mono_id, status="SUCCESS", progress=100)
    mono_dir = client._tmp / mono_id
    mono_dir.mkdir(parents=True, exist_ok=True)
    write_srt(
        [Subtitle(1, 0.0, 2.0, "第一行主语\n第二行谓语")],
        mono_dir / "translated.srt",
    )

    mono_ass = client.get(f"/api/tasks/{mono_id}/subtitle?format=ass")
    assert mono_ass.status_code == 200
    mono_dialogues = [ln for ln in mono_ass.text.splitlines() if ln.startswith("Dialogue:")]
    assert len(mono_dialogues) == 1
    assert ",Primary,,0,0,0,,第一行主语\\N第二行谓语" in mono_dialogues[0]
    assert ",Secondary," not in mono_ass.text

    # 2. 双语任务存在 subtitles.ass 时：
    #    - ?locale=original&format=ass 必须基于 original.srt 按单语生成，绝不返回 translated subtitles.ass
    #    - translated.srt 更新时间晚于 subtitles.ass 时，必须重新生成而不是返回过期缓存
    #    - burn="soft" 时忽略残留的 subtitles.ass
    bi_id = client.post("/api/tasks", json=_payload(mode="bilingual", burn="hard", subtitleStyle="dark_box")).json()["id"]
    client._store.update(bi_id, status="SUCCESS", progress=100)
    bi_dir = client._tmp / bi_id
    bi_dir.mkdir(parents=True, exist_ok=True)
    srt_path = bi_dir / "translated.srt"
    orig_path = bi_dir / "original.srt"
    ass_path = bi_dir / "subtitles.ass"
    write_srt([Subtitle(1, 0.0, 2.0, "Hello\n你好（新版）")], srt_path)
    write_srt([Subtitle(1, 0.0, 2.0, "Original line 1\nOriginal line 2")], orig_path)
    ass_path.write_text("[Script Info]\n; stale persisted ass\n", encoding="utf-8")

    # 即使 subtitles.ass 存在，?locale=original&format=ass 也必须导出原文字幕（单语保序）
    orig_ass = client.get(f"/api/tasks/{bi_id}/subtitle?locale=original&format=ass")
    assert orig_ass.status_code == 200
    assert f"{bi_id}.original.ass" in orig_ass.headers["content-disposition"]
    assert "; stale persisted ass" not in orig_ass.text
    orig_dialogues = [ln for ln in orig_ass.text.splitlines() if ln.startswith("Dialogue:")]
    assert len(orig_dialogues) == 1
    assert ",Primary,,0,0,0,,Original line 1\\NOriginal line 2" in orig_dialogues[0]

    # 把 subtitles.ass 的 mtime 设早于 translated.srt -> 必须重新生成最新 ASS
    srt_mtime = srt_path.stat().st_mtime
    os.utime(ass_path, (srt_mtime - 10, srt_mtime - 10))
    refreshed_ass = client.get(f"/api/tasks/{bi_id}/subtitle?format=ass")
    assert refreshed_ass.status_code == 200
    assert "; stale persisted ass" not in refreshed_ass.text
    assert "你好（新版）" in refreshed_ass.text
    assert ",Secondary," in refreshed_ass.text

    # 将任务切为 burn="soft" 后，即使 subtitles.ass mtime 更新也不复用旧硬烧录文件
    os.utime(ass_path, (srt_mtime + 10, srt_mtime + 10))
    client._store.update(bi_id, burn="soft")
    soft_ass = client.get(f"/api/tasks/{bi_id}/subtitle?format=ass")
    assert soft_ass.status_code == 200
    assert "; stale persisted ass" not in soft_ass.text
    assert "你好（新版）" in soft_ass.text


@pytest.mark.parametrize("choice", ["latest", None])
def test_retry_refreshes_only_download_and_resumes(client, monkeypatch, caplog, choice):
    import json
    from src.core import downloader
    from src.config import storage
    from src.handler import download_settings
    from src.service import runner
    from src.service.task_webhook import build_webhook_payload
    from test_download_settings import BASE, DATA, SECRET, upload
    from test_downloader import make_fake_ydl

    monkeypatch.setattr(storage, "settings", tasks_routes.settings)
    monkeypatch.setattr(download_settings, "settings", tasks_routes.settings)
    task = client.post("/api/tasks", json=_payload(needSubtitle=False, quality="720p")).json()
    tid, url = task["id"], task["url"]
    directory = client._tmp / tid
    part = directory / "source.mp4.part"
    side = directory / "source.mp4.ytdl"
    calls = []
    caplog.set_level("INFO")

    def extract(url, download, options):
        calls.append(options)
        if len(calls) == 1:
            part.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"media" * 100)
            side.write_text("{}")
            (directory / "source.mp4").write_bytes(b"bad")
            (directory / "download.tmp").write_bytes(b"bad")
            raise RuntimeError("connection lost")
        if len(calls) == 2:
            raise RuntimeError("Sign in")
        if len(calls) == 3:
            path = pathlib.Path(options["cookiefile"])
            assert path.read_bytes() == DATA
            assert path != pathlib.Path(download_settings.settings.cookies_file)
            assert part.exists() and side.exists()
            options["logger"].warning(SECRET)
            raise RuntimeError(f"HTTP 403 {SECRET} {path}")
        part.rename(directory / "source.mp4")
        side.unlink()
        return {"filepath": str(directory / "source.mp4")}

    monkeypatch.setattr(downloader, "YoutubeDL", make_fake_ydl(extract))
    runner._run(tid)
    rec = client._store.get(tid)
    assert rec.error_code == "download_network" and rec.current_step == "DOWNLOADING"
    assert to_out(rec).canResumeDownload
    assert not (directory / "source.mp4").exists() and not (directory / "download.tmp").exists()
    assert upload(client).status_code == 200
    proxy = "http://localhost:1080"
    assert client.put(BASE + "/proxy", json={"proxy": proxy}).status_code == 200
    for key in (url, "https://other.test"):
        downloader._probe_cache[(key, "", "", "", "")] = (0, None)
    endpoint = f"/api/tasks/{tid}/retry"
    response = client.post(endpoint, **({"json": {"downloadSettings": choice}} if choice else {}))
    assert response.status_code == 200 and response.json()["downloadSettings"] == "latest"
    assert client.post(endpoint).status_code == 409
    assert [k[0] for k in downloader._probe_cache] == ["https://other.test"]
    downloader.clear_probe_cache()
    new = client._store.get(tid)
    expected = json.loads(rec.plugin_plan_json)
    expected["slots"]["download"]["config"].update(
        proxy=proxy, cookies_mode="when_needed", cookies_ref="settings:cookies_file",
    )
    assert json.loads(new.plugin_plan_json) == expected
    assert new.runtime_config_json == rec.runtime_config_json
    runner._run(tid)
    failed = client._store.get(tid)
    assert failed.error_code == "download_forbidden"
    assert calls[1]["proxy"] == calls[2]["proxy"] == proxy and "cookiefile" not in calls[1]
    assert not pathlib.Path(calls[2]["cookiefile"]).exists()
    public = caplog.text + to_out(failed).model_dump_json() + json.dumps(
        build_webhook_payload(failed, data_dir=client._tmp))
    assert SECRET not in public and calls[2]["cookiefile"] not in public
    assert download_settings.settings.cookies_file not in public
    assert client.delete(BASE + "/cookies").status_code == 200
    assert client.post(endpoint, json={"downloadSettings": "original"}).status_code == 200
    assert client._store.get(tid).plugin_plan_json == new.plugin_plan_json
    runner._run(tid)
    assert client._store.get(tid).status == "SUCCESS"
    assert len(calls) == 4 and "cookiefile" not in calls[-1]
    assert "原 Cookie 已删除/停用" in caplog.text


def test_retry_instance_proxy_and_default_after_transcription(client):
    from src.config import update_runtime_settings
    import json

    provider = get_config_provider()
    proxy = "http://instance:1080"
    provider.mutate(lambda doc: doc["plugins"]["byId"]["default_download"]["config"].update(proxy=proxy))
    tid = client.post("/api/tasks", json=_payload()).json()["id"]
    endpoint = f"/api/tasks/{tid}/retry"
    update_runtime_settings({"download_proxy": "http://global:8080", "cookies_mode": "always"})
    rec = client._store.update(tid, status="FAILED", current_step="TRANSCRIBING")
    assert client.post(endpoint, json={"downloadSettings": "unknown"}).status_code == 422
    assert client.post(endpoint).json()["downloadSettings"] == "original"
    assert client._store.get(tid).plugin_plan_json == rec.plugin_plan_json
    client._store.update(tid, status="CANCELLED", current_step="DOWNLOADING")
    result = client.post(endpoint).json()
    assert result["downloadSettings"] == "latest" and result["proxyFromInstance"]
    config = json.loads(client._store.get(tid).plugin_plan_json)["slots"]["download"]["config"]
    assert config["proxy"] == proxy and config["cookies_mode"] == "always"


def test_filtered_task_history(client):
    ids = []
    for i in range(4):
        task_id = client.post("/api/tasks", json=_payload(url=f"https://x/Clip{i}")).json()["id"]
        client._store.update(task_id, status="CANCELLED", title="Demo")
        ids.append(task_id)

    def listed(**params):
        response = client.get("/api/tasks", params=params)
        assert response.status_code == 200
        return [task["id"] for task in response.json()]

    filters = dict(q="demo", status="FAILED", target_lang="zh-CN", origin="web")
    first = listed(limit=2, **filters)
    assert len(first) == 2
    assert first + listed(before_id=first[-1], limit=2, **filters) == listed()
    assert listed(q="CLIP2") == [ids[2]]
    assert listed(q=ids[3].upper()) == [ids[3]]
    assert listed(status="done") == listed(target_lang="de") == []
    assert client.get("/api/tasks", params={"status": "unknown"}).status_code == 422


def test_task_history_ignores_blank_search_and_unrestricted_language(client):
    task_id = client.post("/api/tasks", json=_payload()).json()["id"]
    for language in ("", "  ", "all", " ALL "):
        response = client.get("/api/tasks", params={"q": " \t ", "target_lang": language})
        assert response.status_code == 200
        assert [task["id"] for task in response.json()] == [task_id]
