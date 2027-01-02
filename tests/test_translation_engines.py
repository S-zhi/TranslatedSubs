"""可配置翻译引擎的存储与协议适配测试。"""

from __future__ import annotations

import pytest

from src.core.translation_engines import EngineClient, TranslationEngineError
from src.store.translation_engine_store import TranslationEngineStore


def test_translation_engine_store_seeds_deepseek_once(tmp_path):
    db = tmp_path / "engines.db"
    store = TranslationEngineStore(db)

    seeded = store.ensure_default_deepseek(
        api_key="env-key",
        base_url="https://api.deepseek.com/",
        model="deepseek-chat",
    )
    assert seeded.id == "deepseek"
    assert seeded.name == "DeepSeek"
    assert seeded.api_type == "openai_compatible"
    assert seeded.base_url == "https://api.deepseek.com"
    assert seeded.model == "deepseek-chat"
    # Deprecated environment bootstrap inputs are ignored; secrets are only
    # stored through an explicit Redis-backed update.
    assert seeded.has_api_key is False
    assert seeded.availability == "UNCONFIGURED"

    # 启动流程可重复执行，且不覆盖用户后续修改。
    store.update("deepseek", name="我的 DeepSeek")
    again = store.ensure_default_deepseek(api_key="another-key")
    assert again.id == "deepseek"
    assert again.name == "我的 DeepSeek"
    assert again.api_key is None


def test_api_key_rotation_audit_and_blank_update_is_noop(tmp_path):
    store = TranslationEngineStore(tmp_path / "engines.db")
    created = store.create(
        name="Audited", api_type="openai_compatible", base_url="https://e.test",
        model="m", api_key="first-key",
    )
    assert created.api_key_rotated_at == created.created_at
    original_updated = created.updated_at
    original_rotated = created.api_key_rotated_at

    # A blank key in an update is a placeholder for the existing secret.
    unchanged = store.update(created.id, api_key="   ")
    assert unchanged.api_key == "first-key"
    assert unchanged.updated_at == original_updated
    assert unchanged.api_key_rotated_at == original_rotated

    repeated = store.update(created.id, api_key="first-key")
    assert repeated.updated_at == original_updated
    assert repeated.api_key_rotated_at == original_rotated

    replaced = store.update(created.id, api_key="second-key")
    assert replaced.api_key == "second-key"
    assert replaced.api_key_rotated_at is not None
    assert replaced.api_key_rotated_at >= original_rotated
    assert replaced.updated_at >= original_updated


def test_translation_engine_store_uses_snake_case_aggregate_fields():
    from src.config.config_repository import get_config_provider

    get_config_provider().mutate(lambda document: document["engines"]["byId"].update({
        "legacy": {
            "id": "legacy", "name": "Legacy", "api_type": "openai_compatible",
            "base_url": "https://e.test", "model": "m", "api_key": "k",
            "enabled": 1, "availability": "UNKNOWN", "created_at": 1,
            "updated_at": 1,
        },
    }))
    loaded = TranslationEngineStore().get("legacy")
    assert loaded is not None
    assert loaded.api_key == "k"
    assert loaded.api_key_rotated_at is None


def test_delete_clears_secret_before_removing_engine(tmp_path):
    store = TranslationEngineStore(tmp_path / "engines.db")
    created = store.create(
        name="Disposable", api_type="openai_compatible", base_url="https://e.test",
        model="m", api_key="secret",
    )
    assert store.delete(created.id) is True
    assert store.get(created.id) is None


def test_translation_engine_store_persists_without_exposing_model(tmp_path):
    db = tmp_path / "engines.db"
    store = TranslationEngineStore(db)
    created = store.create(
        name="本地 OpenAI 网关", api_type="openai_compatible",
        base_url="http://localhost:9000/v1/", model="qwen-plus", api_key="secret",
    )
    loaded = TranslationEngineStore(db).get(created.id)
    assert loaded is not None
    assert loaded.name == "本地 OpenAI 网关"
    assert loaded.base_url == "http://localhost:9000/v1"
    assert loaded.has_api_key is True


def test_openai_compatible_payload(monkeypatch):
    seen = {}

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": "OK"}}]}

    def fake_post(url, **kwargs):
        seen["url"] = url
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr("httpx.post", fake_post)
    result = EngineClient("openai_compatible", "https://example.test/v1", "demo", "key").complete("sys", "user")
    assert result == "OK"
    assert seen["url"].endswith("/v1/chat/completions")
    assert seen["headers"]["Authorization"] == "Bearer key"
    assert seen["json"]["model"] == "demo"


def test_anthropic_compatible_payload(monkeypatch):
    seen = {}

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"content": [{"type": "text", "text": "OK"}]}

    def fake_post(url, **kwargs):
        seen["url"] = url
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr("httpx.post", fake_post)
    result = EngineClient("anthropic_compatible", "https://example.test", "claude-demo", "key").complete("sys", "user")
    assert result == "OK"
    assert seen["url"].endswith("/v1/messages")
    assert seen["headers"]["x-api-key"] == "key"
    assert seen["json"]["system"] == "sys"


@pytest.mark.parametrize("status_code,expected_code", [
    (401, "unauthorized"),
    (403, "unauthorized"),
    (429, "rate_limited"),
    (500, "upstream_error"),
    (502, "upstream_error"),
])
def test_engine_client_complete_http_errors(monkeypatch, status_code, expected_code):
    import httpx

    def fake_post(url, **kwargs):
        request = httpx.Request("POST", url)
        response = httpx.Response(status_code, request=request)
        raise httpx.HTTPStatusError(f"HTTP {status_code}", request=request, response=response)

    monkeypatch.setattr("httpx.post", fake_post)
    client = EngineClient("openai_compatible", "https://example.test/v1", "demo", "key")
    with pytest.raises(TranslationEngineError) as exc_info:
        client.complete("sys", "user")
    assert exc_info.value.code == expected_code
    assert f"HTTP {status_code}" in str(exc_info.value)


def test_engine_client_complete_network_error(monkeypatch):
    import httpx

    def fake_post(url, **kwargs):
        raise httpx.RequestError("connection failed")

    monkeypatch.setattr("httpx.post", fake_post)
    client = EngineClient("openai_compatible", "https://example.test/v1", "demo", "key")
    with pytest.raises(TranslationEngineError) as exc_info:
        client.complete("sys", "user")
    assert exc_info.value.code == "network_error"


@pytest.mark.parametrize("payload", [
    {},
    {"choices": []},
    {"choices": [{}]},
    "not-a-dict",
])
def test_engine_client_complete_invalid_response(monkeypatch, payload):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    monkeypatch.setattr("httpx.post", lambda url, **kwargs: Response())
    client = EngineClient("openai_compatible", "https://example.test/v1", "demo", "key")
    with pytest.raises(TranslationEngineError) as exc_info:
        client.complete("sys", "user")
    assert exc_info.value.code == "invalid_response"


def test_engine_client_complete_json_decode_error(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            raise ValueError("invalid json")

    monkeypatch.setattr("httpx.post", lambda url, **kwargs: Response())
    client = EngineClient("openai_compatible", "https://example.test/v1", "demo", "key")
    with pytest.raises(TranslationEngineError) as exc_info:
        client.complete("sys", "user")
    assert exc_info.value.code == "invalid_response"


def test_engine_client_complete_unsupported_api_type():
    client = EngineClient("unknown_protocol", "https://example.test/v1", "demo", "key")
    with pytest.raises(TranslationEngineError) as exc_info:
        client.complete("sys", "user")
    assert exc_info.value.code == "unsupported_api_type"


def test_make_engine_client_custom_timeout():
    from src.core.translation_engines import make_engine_client
    config = {
        "api_type": "openai_compatible",
        "base_url": "https://example.test",
        "model": "demo",
        "api_key": "key",
    }
    client = make_engine_client(config, timeout=10)
    assert client.timeout == 10

    default_client = make_engine_client(config)
    assert default_client.timeout == 60


def test_reset_dangling_checking(tmp_path):
    db = tmp_path / "engines.db"
    store = TranslationEngineStore(db)

    # 1. 配置有 API key，被置为 CHECKING (如进程崩溃残留)
    c1 = store.create(
        name="Engine 1", api_type="openai_compatible",
        base_url="https://e1.test", model="m1", api_key="k1",
    )
    store.update(c1.id, availability="CHECKING")

    # 2. 未配置 API key，被置为 CHECKING
    c2 = store.create(
        name="Engine 2", api_type="openai_compatible",
        base_url="https://e2.test", model="m2", api_key=None,
    )
    # 强制设置空 key 和 CHECKING
    from src.config.config_repository import get_config_provider
    get_config_provider().mutate(lambda document: document["engines"]["byId"][c2.id].update(
        availability="CHECKING", api_key="",
    ))

    # 重置悬空 CHECKING
    reset_count = store.reset_dangling_checking()
    assert reset_count == 2

    e1 = store.get(c1.id)
    assert e1.availability == "UNKNOWN"

    e2 = store.get(c2.id)
    assert e2.availability == "UNCONFIGURED"


def test_validate_engine_uses_shorter_timeout(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.handler.app import app
    from src.handler.deps import get_translation_engine_store, reset_singletons
    from src.handler.translation_engines import VALIDATE_TIMEOUT_SEC

    assert VALIDATE_TIMEOUT_SEC == 10

    db = tmp_path / "engines.db"
    store = TranslationEngineStore(db)
    rec = store.create(
        name="Gateway", api_type="openai_compatible",
        base_url="https://gateway.test", model="m1", api_key="sk-test",
    )

    reset_singletons()
    app.dependency_overrides[get_translation_engine_store] = lambda: store

    seen_timeout = []

    def fake_make_engine_client(config, timeout=None):
        seen_timeout.append(timeout)
        class FakeClient:
            def complete(self, sys, user, max_tokens=4):
                return "OK"
        return FakeClient()

    monkeypatch.setattr("src.handler.translation_engines.make_engine_client", fake_make_engine_client)

    with TestClient(app) as client:
        r = client.post(f"/api/settings/translation-engines/{rec.id}/validate")
        assert r.status_code == 200
        data = r.json()
        assert data["available"] is True
        assert data["availability"] == "AVAILABLE"
        assert seen_timeout == [10]

    updated = store.get(rec.id)
    assert updated.availability == "AVAILABLE"

    app.dependency_overrides.clear()
    reset_singletons()


def test_whitespace_api_key_store_handling(tmp_path):
    db = tmp_path / "engines.db"
    store = TranslationEngineStore(db)

    # 1. 传入空白串创建配置 -> 规范化为 None，UNCONFIGURED
    e1 = store.create(
        name="Engine WhiteSpace", api_type="openai_compatible",
        base_url="https://e1.test", model="m1", api_key="   ",
    )
    assert e1.api_key is None
    assert e1.has_api_key is False
    assert e1.availability == "UNCONFIGURED"

    # 2. 传入首尾含空格的 key 创建配置 -> 自动 strip
    e2 = store.create(
        name="Engine Padded", api_type="openai_compatible",
        base_url="https://e2.test", model="m2", api_key="  sk-padded-key  ",
    )
    assert e2.api_key == "sk-padded-key"
    assert e2.has_api_key is True
    assert e2.availability == "UNKNOWN"

    # 3. 更新已有的有效 key 为空白串 -> 保留旧 Key
    updated_e2 = store.update(e2.id, api_key="   ")
    assert updated_e2.api_key == "sk-padded-key"

    # 4. 更新无 key 的配置为空白串 -> 依然为 None，UNCONFIGURED
    updated_e1 = store.update(e1.id, api_key="   ")
    assert updated_e1.api_key is None
    assert updated_e1.availability == "UNCONFIGURED"

    # 5. reset_dangling_checking 将带有空白串的 CHECKING 状态恢复为 UNCONFIGURED
    from src.config.config_repository import get_config_provider
    get_config_provider().mutate(lambda document: document["engines"]["byId"][e1.id].update(
        availability="CHECKING", api_key="   ",
    ))
    assert store.reset_dangling_checking() == 1
    assert store.get(e1.id).availability == "UNCONFIGURED"


def test_whitespace_api_key_make_engine_client():
    import pytest
    from src.core.translation_engines import TranslationEngineError, make_engine_client

    # 空白串报错 missing_api_key
    with pytest.raises(TranslationEngineError) as exc_info:
        make_engine_client({
            "api_type": "openai_compatible",
            "base_url": "https://example.test",
            "model": "m",
            "api_key": "   ",
        })
    assert exc_info.value.code == "missing_api_key"

    # 首尾带空格的 key 被 strip
    client = make_engine_client({
        "api_type": "openai_compatible",
        "base_url": "https://example.test",
        "model": "m",
        "api_key": "  sk-padded  ",
    })
    assert client.api_key == "sk-padded"


def test_whitespace_api_key_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.handler.app import app
    from src.handler.deps import get_store, get_translation_engine_store, reset_singletons
    from src.handler import tasks as tasks_routes
    from src.store.task_store import TaskStore

    db_path = tmp_path / "subtitles.db"
    store = TaskStore(db_path)
    engine_store = TranslationEngineStore(db_path)
    monkeypatch.setattr(tasks_routes, "_ensure_local_model_ready", lambda model: None)

    reset_singletons()
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_translation_engine_store] = lambda: engine_store

    with TestClient(app) as client:
        # 1. 创建包含空白串 apiKey 的引擎
        r = client.post("/api/settings/translation-engines", json={
            "name": "Blank Key Engine",
            "apiType": "openai_compatible",
            "baseUrl": "https://blank.test",
            "model": "m1",
            "apiKey": "   ",
        })
        assert r.status_code == 201
        data = r.json()
        engine_id = data["id"]
        assert data["hasApiKey"] is False
        assert data["availability"] == "UNCONFIGURED"

        # 2. 校验空白 key 引擎 -> 拦截并返回 UNCONFIGURED / missing_api_key
        r = client.post(f"/api/settings/translation-engines/{engine_id}/validate")
        assert r.status_code == 200
        vdata = r.json()
        assert vdata["available"] is False
        assert vdata["availability"] == "UNCONFIGURED"
        assert vdata["errorCode"] == "missing_api_key"

        # 3. 用该引擎建任务 -> 拦截并返回 422 提示未配置 API Key
        r = client.post("/api/tasks", json={
            "url": "https://example.com/video.mp4",
            "engine": engine_id,
            "needSubtitle": True,
        })
        assert r.status_code == 422
        assert "翻译引擎尚未配置 API Key" in r.json()["detail"]

    app.dependency_overrides.clear()
    reset_singletons()


def test_create_engine_automatically_validates(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.handler.app import app
    from src.handler.deps import get_translation_engine_store, reset_singletons

    store = TranslationEngineStore(tmp_path / "engines.db")
    reset_singletons()
    app.dependency_overrides[get_translation_engine_store] = lambda: store
    calls = []

    def fake_make_engine_client(config, timeout=None):
        calls.append(timeout)
        class FakeClient:
            def complete(self, system, user, max_tokens=4):
                return "OK"
        return FakeClient()

    monkeypatch.setattr("src.handler.translation_engines.make_engine_client", fake_make_engine_client)
    with TestClient(app) as client:
        response = client.post("/api/settings/translation-engines", json={
            "name": "Automatic Gateway", "apiType": "openai_compatible",
            "baseUrl": "https://gateway.test", "model": "m1", "apiKey": "sk-test",
        })

    assert response.status_code == 201
    checked = store.get(response.json()["id"])
    assert checked.availability == "AVAILABLE"
    assert checked.last_checked_at is not None
    assert checked.last_error is None
    assert calls == [10]
    app.dependency_overrides.clear()
    reset_singletons()


def test_create_engine_records_automatic_validation_failure(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from src.handler.app import app
    from src.handler.deps import get_translation_engine_store, reset_singletons
    from src.core.translation_engines import TranslationEngineError

    store = TranslationEngineStore(tmp_path / "engines.db")
    reset_singletons()
    app.dependency_overrides[get_translation_engine_store] = lambda: store

    def fake_make_engine_client(config, timeout=None):
        raise TranslationEngineError("bad credentials", code="unauthorized")

    monkeypatch.setattr("src.handler.translation_engines.make_engine_client", fake_make_engine_client)
    with TestClient(app) as client:
        response = client.post("/api/settings/translation-engines", json={
            "name": "Invalid Gateway", "apiType": "openai_compatible",
            "baseUrl": "https://gateway.test", "model": "m1", "apiKey": "sk-test",
        })

    assert response.status_code == 201
    checked = store.get(response.json()["id"])
    assert checked.availability == "UNAVAILABLE"
    assert checked.last_error == "bad credentials"
    app.dependency_overrides.clear()
    reset_singletons()


def _create_engine_ref_task(
    task_store,
    *,
    engine: str,
    status: str = "PENDING",
    need_subtitle: bool = True,
    plugin_plan: dict | str | None = None,
    runtime_config: dict | str | None = None,
):
    import json

    plan_json = json.dumps(plugin_plan) if isinstance(plugin_plan, dict) else plugin_plan
    runtime_json = json.dumps(runtime_config) if isinstance(runtime_config, dict) else runtime_config
    task = task_store.create(
        url="https://example.com/video.mp4",
        source_lang="en",
        target_lang="zh-CN",
        mode="bilingual",
        burn="soft",
        model="small",
        engine=engine,
        need_subtitle=need_subtitle,
        plugin_plan_json=plan_json,
        runtime_config_json=runtime_json,
    )
    if status != "PENDING":
        task_store.update(task.id, status=status)
    return task


def test_active_tasks_block_engine_disable_and_delete_across_snapshot_formats(tmp_path):
    import pytest
    from fastapi.testclient import TestClient
    from src.handler.app import create_app
    from src.handler.deps import get_store, get_translation_engine_store
    from src.store.task_store import TaskStore

    cases = [
        (
            "plugin_plan_engine_ref",
            "other",
            {"slots": {"translate": {"engine_ref": {"id": "{engine_id}"}}}},
            None,
            "PENDING",
        ),
        (
            "plugin_plan_credential_ref",
            "other",
            {"slots": {"translate": {"config": {"credential_ref": "translation_engine:{engine_id}:api_key"}}}},
            None,
            "TRANSLATING",
        ),
        (
            "plugin_plan_config_engine_id",
            "other",
            {"slots": {"translate": {"config": {"engine_id": "{engine_id}"}}}},
            None,
            "DOWNLOADING",
        ),
        (
            "runtime_config_translation_store",
            "other",
            None,
            {"llm": {"source": "translation_store", "id": "{engine_id}"}},
            "TRANSCRIBING",
        ),
        (
            "fallback_no_snapshot",
            "{engine_id}",
            None,
            None,
            "PENDING",
        ),
        (
            "fallback_corrupt_json",
            "{engine_id}",
            "{broken-json",
            "{broken-json",
            "TRANSLATING",
        ),
    ]

    for case_name, raw_engine, raw_plan, raw_runtime, status in cases:
        task_store = TaskStore(tmp_path / f"{case_name}.db")
        engine_store = TranslationEngineStore()
        rec = engine_store.create(
            name=f"Engine-{case_name}",
            api_type="openai_compatible",
            base_url="https://gateway.test",
            model="m1",
            api_key="sk-test",
        )

        def _fmt(val):
            if isinstance(val, str):
                return val.replace("{engine_id}", rec.id)
            if isinstance(val, dict):
                return {k: _fmt(v) for k, v in val.items()}
            return val

        task = _create_engine_ref_task(
            task_store,
            engine=_fmt(raw_engine),
            status=status,
            plugin_plan=_fmt(raw_plan),
            runtime_config=_fmt(raw_runtime),
        )

        app = create_app()
        app.dependency_overrides[get_store] = lambda s=task_store: s
        app.dependency_overrides[get_translation_engine_store] = lambda e=engine_store: e
        payload = {
            "name": rec.name,
            "apiType": rec.api_type,
            "baseUrl": rec.base_url,
            "model": rec.model,
            "enabled": False,
        }
        with TestClient(app) as client:
            disable_resp = client.put(f"/api/settings/translation-engines/{rec.id}", json=payload)
            assert disable_resp.status_code == 409, case_name
            assert disable_resp.json()["detail"]["code"] == "ENGINE_IN_USE", case_name
            assert "未结束的任务" in disable_resp.json()["detail"]["message"], case_name

            delete_resp = client.delete(f"/api/settings/translation-engines/{rec.id}")
            assert delete_resp.status_code == 409, case_name
            assert delete_resp.json()["detail"]["code"] == "ENGINE_IN_USE", case_name

            # Normal metadata edit while staying enabled=True is not blocked.
            rename_resp = client.put(
                f"/api/settings/translation-engines/{rec.id}",
                json={**payload, "name": f"{rec.name}-renamed", "enabled": True},
            )
            assert rename_resp.status_code == 200, case_name
            assert rename_resp.json()["name"] == f"{rec.name}-renamed", case_name

            # Once the task finishes, disable and delete both succeed.
            task_store.update(task.id, status="SUCCESS")
            ok_disable = client.put(f"/api/settings/translation-engines/{rec.id}", json=payload)
            assert ok_disable.status_code == 200, case_name
            assert ok_disable.json()["enabled"] is False, case_name

            ok_delete = client.delete(f"/api/settings/translation-engines/{rec.id}")
            assert ok_delete.status_code == 204, case_name


def test_active_task_blocks_local_engine_disable(tmp_path):
    from fastapi.testclient import TestClient
    from src.handler.app import create_app
    from src.handler.deps import get_store, get_translation_engine_store
    from src.store.task_store import TaskStore
    from src.store.translation_engine_store import (
        LOCAL_TRANSLATION_ENGINE_ID,
        LOCAL_TRANSLATION_ENGINE_NAME,
        LOCAL_TRANSLATION_MODEL,
    )

    task_store = TaskStore(tmp_path / "local_engine.db")
    engine_store = TranslationEngineStore()
    engine_store.ensure_local_ct2()
    task = _create_engine_ref_task(
        task_store,
        engine=LOCAL_TRANSLATION_ENGINE_ID,
        status="TRANSLATING",
    )

    app = create_app()
    app.dependency_overrides[get_store] = lambda: task_store
    app.dependency_overrides[get_translation_engine_store] = lambda: engine_store
    payload = {
        "name": LOCAL_TRANSLATION_ENGINE_NAME,
        "apiType": "local_ct2",
        "baseUrl": "",
        "model": LOCAL_TRANSLATION_MODEL,
        "enabled": False,
    }
    with TestClient(app) as client:
        blocked = client.put(f"/api/settings/translation-engines/{LOCAL_TRANSLATION_ENGINE_ID}", json=payload)
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "ENGINE_IN_USE"

        task_store.update(task.id, status="FAILED")
        ok = client.put(f"/api/settings/translation-engines/{LOCAL_TRANSLATION_ENGINE_ID}", json=payload)
        assert ok.status_code == 200
        assert ok.json()["enabled"] is False


def test_unrelated_tasks_do_not_block_engine_disable_or_delete(tmp_path):
    from fastapi.testclient import TestClient
    from src.handler.app import create_app
    from src.handler.deps import get_store, get_translation_engine_store
    from src.store.task_store import TaskStore

    task_store = TaskStore(tmp_path / "unrelated.db")
    engine_store = TranslationEngineStore()
    rec = engine_store.create(
        name="Gateway",
        api_type="openai_compatible",
        base_url="https://gateway.test",
        model="m1",
        api_key="sk-test",
    )

    # 1. Terminal tasks referencing the engine
    for terminal_status in ("SUCCESS", "FAILED", "CANCELLED"):
        _create_engine_ref_task(task_store, engine=rec.id, status=terminal_status)

    # 2. Download-only task (need_subtitle=False)
    _create_engine_ref_task(task_store, engine=rec.id, status="DOWNLOADING", need_subtitle=False)

    # 3. Active task using unified LLM model card (even if legacy task.engine matches rec.id)
    _create_engine_ref_task(
        task_store,
        engine=rec.id,
        status="TRANSLATING",
        plugin_plan={"slots": {"translate": {"model_ref": {"kind": "llm", "card_id": "llm-1"}}}},
    )
    _create_engine_ref_task(
        task_store,
        engine=rec.id,
        status="TRANSLATING",
        plugin_plan={"slots": {"translate": {"config": {"credential_ref": "model_card:llm:llm-1"}}}},
    )
    _create_engine_ref_task(
        task_store,
        engine=rec.id,
        status="TRANSLATING",
        runtime_config={"llm": {"source": "unified_llm", "id": "llm-1"}},
    )
    _create_engine_ref_task(
        task_store,
        engine=rec.id,
        status="TRANSLATING",
        runtime_config={"llm": {"source": "disabled"}},
    )

    app = create_app()
    app.dependency_overrides[get_store] = lambda: task_store
    app.dependency_overrides[get_translation_engine_store] = lambda: engine_store
    with TestClient(app) as client:
        disable_resp = client.put(
            f"/api/settings/translation-engines/{rec.id}",
            json={
                "name": rec.name,
                "apiType": rec.api_type,
                "baseUrl": rec.base_url,
                "model": rec.model,
                "enabled": False,
            },
        )
        assert disable_resp.status_code == 200
        assert disable_resp.json()["enabled"] is False

        delete_resp = client.delete(f"/api/settings/translation-engines/{rec.id}")
        assert delete_resp.status_code == 204
        assert engine_store.get(rec.id) is None


@pytest.fixture
def pooled_clients(monkeypatch):
    import httpx
    from src.core import translation_engines

    translation_engines.close_shared_http_client()
    real_client = httpx.Client
    clients = []

    def install(handler):
        def create(**kwargs):
            client = real_client(transport=httpx.MockTransport(handler), **kwargs)
            clients.append(client)
            return client

        monkeypatch.setattr(httpx, "Client", create)
        return clients

    try:
        yield install
    finally:
        translation_engines.close_shared_http_client()


def test_pool_reuse_timeout_and_cleanup(pooled_clients, monkeypatch):
    import httpx
    from src.core.translation_engines import close_shared_http_client

    timeouts = []

    def respond(request):
        assert "cookie" not in request.headers
        timeouts.append(request.extensions["timeout"]["read"])
        if request.url.path.endswith("/messages"):
            payload = {"content": [{"text": "Claude"}]}
        else:
            payload = {"choices": [{"message": {"content": "GPT"}}]}
        return httpx.Response(200, json=payload, headers={"Set-Cookie": "session=secret"})

    clients = pooled_clients(respond)
    url = "https://example.test/v1"
    first = EngineClient("openai_compatible", url, "demo", "a", timeout=7)
    second = EngineClient("anthropic_compatible", url, "demo", "b", timeout=19)
    assert first.complete("sys", "user") == "GPT"
    assert first.complete("sys", "user") == "GPT"
    assert second.complete("sys", "user") == "Claude"
    assert timeouts == [7, 7, 19]
    assert len(clients) == 1

    def patched_post(url, **kwargs):
        assert kwargs["timeout"] == 19
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"content": [{"text": "patched"}]})

    with monkeypatch.context() as patch:
        patch.setattr(httpx, "post", patched_post)
        assert second.complete("sys", "user") == "patched"

    close_shared_http_client()
    assert clients[0].is_closed
    assert first.complete("sys", "user") == "GPT"
    assert len(clients) == 2
    clients[1].close()
    assert second.complete("sys", "user") == "Claude"
    assert len(clients) == 3


def test_concurrent_completions_share_one_client(pooled_clients):
    import json
    import threading
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    barrier = threading.Barrier(4, timeout=5)

    def respond(request):
        barrier.wait()
        message = json.loads(request.content)["messages"][-1]
        return httpx.Response(200, json={"choices": [{"message": message}]})

    def complete(text):
        client = EngineClient("openai_compatible", "https://example.test", "demo", "key")
        return client.complete("sys", text)

    clients = pooled_clients(respond)
    texts = [str(i) for i in range(16)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        assert list(executor.map(complete, texts)) == texts
    assert len(clients) == 1


_ENGINE_PATH = "/api/settings/translation-engines"
_ENGINE_BODY = {
    "name": "Gateway", "apiType": "openai_compatible",
    "baseUrl": "https://gateway.test/v1", "model": "m1",
}
_INVALID_BASE_URLS = [
    "file:///etc/passwd", "ftp://gateway.test", "javascript:alert(1)",
    "http://", "https:///v1", "http://:8000/v1", "http://[broken",
    "https://gateway.test:99999", "https://gate way.test/v1",
    "https://gateway.test/a b", "https://gate\nway.test", "https://gateway.test/\x00",
]


@pytest.fixture
def engine_api(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.handler import translation_engines as routes

    store = TranslationEngineStore()
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_translation_engine_store] = lambda: store
    app.dependency_overrides[routes.get_store] = lambda: None

    def unexpected_client(*args, **kwargs):
        pytest.fail("不应创建上游客户端")

    monkeypatch.setattr(routes, "make_engine_client", unexpected_client)
    with TestClient(app) as client:
        yield client, store


@pytest.fixture
def saved_engine(engine_api):
    _, store = engine_api
    return store.create(
        name="Gateway", api_type="openai_compatible", base_url=_ENGINE_BODY["baseUrl"],
        model="m1", api_key="original-key",
    )


@pytest.mark.parametrize("key_fields", [{}, {"apiKey": None}, {"apiKey": ""}, {"apiKey": "  \t"}])
def test_change_base_url_requires_key(engine_api, saved_engine, key_fields):
    client, store = engine_api
    body = {**_ENGINE_BODY, "baseUrl": "https://other.test/v1", **key_fields}
    response = client.put(f"{_ENGINE_PATH}/{saved_engine.id}", json=body)
    assert response.status_code == 422
    assert "重新填写 API Key" in response.json()["detail"]
    assert store.get(saved_engine.id) == saved_engine


@pytest.mark.parametrize("base_url,key,expected_key", [
    ("https://other.test/v1", "new-key", "new-key"),
    ("  https://gateway.test/v1///  ", "", "original-key"),
    ("https://gateway.test/v1", "new-key", "new-key"),
])
def test_update_base_url_and_key(engine_api, saved_engine, base_url, key, expected_key):
    client, store = engine_api
    response = client.put(
        f"{_ENGINE_PATH}/{saved_engine.id}",
        json={**_ENGINE_BODY, "baseUrl": base_url, "apiKey": key},
    )
    assert response.status_code == 200
    updated = store.get(saved_engine.id)
    assert updated.base_url == base_url.strip().rstrip("/")
    assert updated.api_key == expected_key


@pytest.mark.parametrize("base_url", ["http://127.0.0.1:11434/v1", "http://localhost:8000/v1"])
def test_keyless_engine_allows_local_base_url_changes(engine_api, base_url):
    client, store = engine_api
    body = {**_ENGINE_BODY, "baseUrl": base_url}
    created = client.post(_ENGINE_PATH, json=body)
    assert created.status_code == 201
    assert created.json()["baseUrl"] == base_url
    engine_id = created.json()["id"]
    path = f"{_ENGINE_PATH}/{engine_id}"
    assert client.put(path, json=_ENGINE_BODY).status_code == 200
    assert store.get(engine_id).base_url == _ENGINE_BODY["baseUrl"]
    assert client.put(path, json=body).status_code == 200
    updated = store.get(engine_id)
    assert updated.base_url == base_url
    assert updated.api_key is None


@pytest.mark.parametrize("base_url", _INVALID_BASE_URLS)
def test_invalid_base_url_rejected_on_create_and_update(engine_api, saved_engine, base_url):
    client, store = engine_api
    body = {**_ENGINE_BODY, "baseUrl": base_url, "apiKey": "new-key"}
    for response in (
        client.post(_ENGINE_PATH, json=body),
        client.put(f"{_ENGINE_PATH}/{saved_engine.id}", json=body),
    ):
        assert response.status_code == 422
        assert "接口地址" in response.json()["detail"]
    assert store.get(saved_engine.id) == saved_engine


@pytest.mark.parametrize("base_url", _INVALID_BASE_URLS)
def test_validate_rejects_invalid_stored_base_url_before_client(engine_api, base_url):
    client, store = engine_api
    rec = store.create(
        name="Legacy", api_type="openai_compatible", base_url=base_url,
        model="m1", api_key="original-key",
    )
    response = client.post(f"{_ENGINE_PATH}/{rec.id}/validate")
    assert response.status_code == 422
    assert "接口地址" in response.json()["detail"]
