import os
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.service.runtime_check as runtime_check


def _settings(tmp_path):
    return SimpleNamespace(
        backend_dir=tmp_path, data_dir=tmp_path / "data", db_path=tmp_path / "state" / "app.db",
        ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe", deepseek_api_key=None, api_token=None,
        max_upload_mb=2048, max_video_minutes=180, pipeline_workers=2,
    )


def _ready(monkeypatch):
    import src.handler.deps as deps
    monkeypatch.setattr(deps, "get_translation_engine_store", lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=True)))
    monkeypatch.setattr(runtime_check, "get_translation_model_manager", lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": True, "missing": []}))
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)


def test_check_writable_directory_creates_directory(tmp_path):
    path = tmp_path / "new" / "nested"

    assert runtime_check._check_writable_directory(path) == "writable"
    assert path.is_dir()


def test_check_writable_directory_reports_not_writable(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "access", lambda path, mode: False)

    assert runtime_check._check_writable_directory(tmp_path) == "not_writable"


def test_check_writable_directory_reports_unavailable(tmp_path):
    path = tmp_path / "file"
    path.write_text("not a directory", encoding="utf-8")

    assert runtime_check._check_writable_directory(path) == "unavailable"
    assert runtime_check._check_writable_directory(path / "nested") == "unavailable"


@pytest.mark.parametrize("directory", ["data_directory", "database_directory"])
@pytest.mark.parametrize("status", ["writable", "not_writable", "unavailable"])
def test_health_ready_reports_directory_status(monkeypatch, tmp_path, directory, status):
    from src.handler.health import router

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    _ready(monkeypatch)
    paths = {
        "data_directory": current.data_dir,
        "database_directory": current.db_path.parent,
    }
    target = paths[directory]
    if status == "unavailable":
        target.write_text("not a directory", encoding="utf-8")
    elif status == "not_writable":
        access = os.access
        monkeypatch.setattr(
            os, "access", lambda path, mode: False if path == target else access(path, mode),
        )

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/api/health/ready")

    assert response.status_code == 200
    result = response.json()
    ready = status == "writable"
    for name, path in paths.items():
        assert result["checks"][name] == (status if name == directory else "writable")
        assert path.is_dir() is (status != "unavailable" or name != directory)
    assert result["ok"] is ready
    assert result["initialized"] is ready
    for capability in ("download", "full_pipeline", "soft_burn"):
        assert result["capabilities"][capability] is ready
    if ready:
        assert result["missing"] == []
        assert result["agent_action"] == "continue"
    else:
        hint = "数据目录可写权限" if directory == "data_directory" else "数据库目录可写权限"
        assert len(result["missing"]) == 1
        assert hint in result["missing"][0]
        assert result["agent_action"] == "ask_user_to_configure"


def test_readiness_has_no_removed_backend_fields_or_external_check(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    _ready(monkeypatch)
    result = runtime_check.build_readiness()
    assert result["initialized"] is True
    assert not any("cloud" in key.lower() for key in result)
    assert not any("cloud" in key.lower() for key in result["checks"])


def test_readiness_reports_missing_local_translation(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    import src.handler.deps as deps
    monkeypatch.setattr(deps, "get_translation_engine_store", lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=True)))
    monkeypatch.setattr(runtime_check, "get_translation_model_manager", lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": True, "missing": []}))
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)
    monkeypatch.setattr(runtime_check, "_check_writable_directory", lambda _: "writable")
    result = runtime_check.build_readiness()
    assert result["initialized"] is False
    assert any("本地翻译模型未就绪" in item for item in result["missing"])


def test_readiness_reports_missing_local_dependencies(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    import src.handler.deps as deps
    monkeypatch.setattr(deps, "get_translation_engine_store", lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=True)))
    monkeypatch.setattr(runtime_check, "get_translation_model_manager", lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": False, "missing": ["ctranslate2"]}))
    monkeypatch.setattr(runtime_check.shutil, "which", lambda _: "/usr/bin/tool")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)
    monkeypatch.setattr(runtime_check, "_check_writable_directory", lambda _: "writable")
    result = runtime_check.build_readiness()
    assert result["initialized"] is False
    assert result["checks"]["local_translation_dependencies"] == "missing"
    assert any("ctranslate2" in item for item in result["missing"])


def test_process_environment_key_is_ignored_and_does_not_bypass_missing_local_model(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")
    import src.handler.deps as deps
    monkeypatch.setattr(deps, "get_translation_engine_store", lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=True)))
    monkeypatch.setattr(runtime_check, "get_translation_model_manager", lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": True, "missing": []}))
    monkeypatch.setattr(runtime_check.shutil, "which", lambda _: "/usr/bin/tool")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)
    monkeypatch.setattr(runtime_check, "_check_writable_directory", lambda _: "writable")
    result = runtime_check.build_readiness()
    assert result["checks"]["deepseek_api_key"] == "missing"
    assert result["checks"]["translation_engine"] == "missing"
    assert result["initialized"] is False


def test_readiness_allows_soft_burn_when_subtitle_filter_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    _ready(monkeypatch)
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: False)
    result = runtime_check.build_readiness()
    assert result["initialized"] is True
    assert result["ok"] is False
    assert result["capabilities"]["soft_burn"] is True
    assert result["agent_action"] == "use_soft_burn_or_install_libass"


def test_readiness_reports_saved_unified_key_without_returning_secret(monkeypatch, tmp_path):
    from src.store import ModelSettingsStore
    import src.handler.deps as deps

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    ModelSettingsStore(current.db_path).update({
        "llm": {
            "provider": "openai_compatible",
            "model": "saved-model",
            "baseUrl": "https://example.test/v1",
            "apiKey": "sk-readiness-secret",
            "models": [{
                "id": "llm-deepseek",
                "provider": "openai_compatible",
                "model": "saved-model",
                "baseUrl": "https://example.test/v1",
                "isCurrent": True,
            }],
        },
    })
    monkeypatch.setattr(deps, "get_translation_engine_store", lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=True)))
    monkeypatch.setattr(runtime_check, "get_translation_model_manager", lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": True, "missing": []}))
    monkeypatch.setattr(runtime_check, "_check_binary", lambda _: "available")
    monkeypatch.setattr(runtime_check, "_check_writable_directory", lambda _: "writable")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["checks"]["deepseek_api_key"] == "available"
    assert result["model_settings"]["llm"]["hasApiKey"] is True
    assert result["effective"]["llm"]["source"] == "unified"
    assert "sk-readiness-secret" not in str(result)


def test_default_whisper_status_matches_get_without_activating_settings(monkeypatch, tmp_path):
    import dataclasses
    from fastapi.testclient import TestClient
    from src.config import settings as base_settings
    from src.handler.app import app
    from src.handler import deps, model_settings as model_routes
    from src.service.model_manager import model_manager
    from src.store import ModelSettingsStore

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    monkeypatch.setattr(model_routes, "settings", dataclasses.replace(base_settings, db_path=current.db_path))
    monkeypatch.setattr(deps, "settings", dataclasses.replace(base_settings, db_path=current.db_path))
    monkeypatch.setattr(model_manager, "list_models", lambda: [{"name": "small", "status": "NOT_INSTALLED"}])
    monkeypatch.setattr(model_manager, "is_ready", lambda _name: False)
    _ready(monkeypatch)
    with TestClient(app) as client:
        public = client.get("/api/settings/models").json()["whisper"]
    readiness = runtime_check.build_readiness()
    effective = readiness["effective"]["whisper"]
    assert public["runtimeManaged"] is False
    assert public["status"] == "NOT_INSTALLED"
    assert public["model"] == effective["model"] == "local:small"
    assert public["status"] == readiness["model_settings"]["whisper"]["status"]
    assert effective["ready"] is False
    assert ModelSettingsStore(current.db_path).get("whisper")["_runtimeManaged"] is False


def test_readiness_accepts_available_cloud_translation_engine_without_local_model(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID, TranslationEngine

    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    cloud_rec = TranslationEngine(
        id="openai-main",
        name="OpenAI",
        api_type="openai_compatible",
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        api_key="sk-cloud-secret",
        enabled=1,
        availability="AVAILABLE",
    )
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(
            get=lambda eid: local_rec if eid == DEFAULT_TRANSLATION_ENGINE_ID else cloud_rec,
            list=lambda: [local_rec, cloud_rec],
        ),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": False, "missing": ["ctranslate2"]}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is True
    assert result["ok"] is True
    assert result["capabilities"]["full_pipeline"] is True
    assert result["capabilities"]["default_translation_engine"] == "openai-main"
    assert result["checks"]["translation_engine"] == "available"
    assert result["checks"]["local_translation_model"] == "not_ready"
    assert result["checks"]["local_translation_dependencies"] == "missing"
    assert result["missing"] == []
    assert result["agent_action"] == "continue"
    assert "sk-cloud-secret" not in str(result)
    assert not any("cloud" in key.lower() for key in result)
    assert not any("cloud" in key.lower() for key in result["checks"])


def test_readiness_accepts_unified_llm_without_local_model_even_when_tts_disabled(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import ModelSettingsStore

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    ModelSettingsStore(current.db_path).update({
        "llm": {
            "provider": "openai_compatible",
            "model": "saved-model",
            "baseUrl": "https://example.test/v1",
            "apiKey": "sk-unified-secret",
            "models": [{
                "id": "llm-custom",
                "provider": "openai_compatible",
                "model": "saved-model",
                "baseUrl": "https://example.test/v1",
                "isCurrent": True,
            }],
        },
        "tts": {
            "enabled": False,
        },
    })
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(get=lambda _: SimpleNamespace(enabled=1), list=lambda: []),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": False, "missing": ["ctranslate2"]}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is True
    assert result["ok"] is True
    assert result["capabilities"]["full_pipeline"] is True
    assert result["capabilities"]["default_translation_engine"] == "deepseek"
    assert result["checks"]["translation_engine"] == "available"
    assert result["checks"]["deepseek_api_key"] == "available"
    assert result["effective"]["llm"]["ready"] is True
    assert result["model_settings"]["tts"]["enabled"] is False
    assert result["missing"] == []
    assert "sk-unified-secret" not in str(result)


@pytest.mark.parametrize(
    ("enabled", "api_key", "availability", "expected_hint"),
    [
        (0, "sk-key", "AVAILABLE", None),
        (1, "", "AVAILABLE", None),
        (1, "   ", "AVAILABLE", None),
        (1, "sk-key", "UNKNOWN", "尚未通过可用性检测"),
        (1, "sk-key", "CHECKING", "尚未通过可用性检测"),
        (1, "sk-key", "UNAVAILABLE", "可用性检测未通过"),
    ],
)
def test_readiness_rejects_unusable_cloud_engine_when_local_not_ready(
    monkeypatch, tmp_path, enabled, api_key, availability, expected_hint,
):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID, TranslationEngine

    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    cloud_rec = TranslationEngine(
        id="deepseek",
        name="DeepSeek",
        api_type="openai_compatible",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        api_key=api_key,
        enabled=enabled,
        availability=availability,
    )
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(
            get=lambda eid: local_rec if eid == DEFAULT_TRANSLATION_ENGINE_ID else cloud_rec,
            list=lambda: [local_rec, cloud_rec],
        ),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": True, "missing": []}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is False
    assert result["capabilities"]["full_pipeline"] is False
    assert result["checks"]["translation_engine"] == "missing"
    if expected_hint:
        assert any(expected_hint in item for item in result["missing"])


def test_readiness_rejects_unsupported_or_unselected_unified_llm_even_with_legacy_deepseek(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID, ModelSettingsStore, TranslationEngine

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    ModelSettingsStore(current.db_path).update({
        "llm": {
            "provider": "unsupported_vendor",
            "model": "some-model",
            "apiKey": "sk-key",
            "models": [{
                "id": "llm-unsupported",
                "provider": "unsupported_vendor",
                "model": "some-model",
                "isCurrent": True,
            }],
        },
    })
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    legacy_deepseek = TranslationEngine(
        id="deepseek",
        name="DeepSeek",
        api_type="openai_compatible",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        api_key="sk-legacy",
        enabled=1,
        availability="AVAILABLE",
    )
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(get=lambda _: local_rec, list=lambda: [local_rec, legacy_deepseek]),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": True, "missing": []}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["effective"]["llm"]["ready"] is False
    assert result["effective"]["llm"]["reason"] == "unsupported_provider"
    assert result["initialized"] is False
    assert result["capabilities"]["full_pipeline"] is False


def test_readiness_prefers_local_default_engine_when_both_local_and_cloud_ready(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID, TranslationEngine

    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    cloud_rec = TranslationEngine(
        id="deepseek",
        name="DeepSeek",
        api_type="openai_compatible",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        api_key="sk-cloud",
        enabled=1,
        availability="AVAILABLE",
    )
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(get=lambda _: local_rec, list=lambda: [local_rec, cloud_rec]),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": True, "missing": []}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is True
    assert result["capabilities"]["default_translation_engine"] == DEFAULT_TRANSLATION_ENGINE_ID
    assert result["capabilities"]["default_multilingual_translation_engine"] == "deepseek"


def test_readiness_multilingual_engine_is_none_when_only_local_ready(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID

    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(get=lambda _: local_rec, list=lambda: [local_rec]),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": True, "missing": []}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is True
    assert result["capabilities"]["default_translation_engine"] == DEFAULT_TRANSLATION_ENGINE_ID
    assert result["capabilities"]["default_multilingual_translation_engine"] is None


def test_readiness_multilingual_engine_uses_unified_llm_even_with_local_ready(monkeypatch, tmp_path):
    import src.handler.deps as deps
    from src.store import DEFAULT_TRANSLATION_ENGINE_ID
    from src.store.model_settings_store import ModelSettingsStore

    current = _settings(tmp_path)
    monkeypatch.setattr(runtime_check, "settings", current)
    ModelSettingsStore(current.db_path).update(
        {
            "llm": {
                "provider": "openai",
                "model": "gpt-4o-mini",
                "apiKey": "sk-unified-test",
                "enabled": True,
                "models": [
                    {
                        "id": "card-openai",
                        "provider": "openai",
                        "model": "gpt-4o-mini",
                        "apiKey": "sk-unified-test",
                        "isCurrent": True,
                        "enabled": True,
                    }
                ],
            }
        }
    )
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    monkeypatch.setattr(
        deps,
        "get_translation_engine_store",
        lambda: SimpleNamespace(get=lambda _: local_rec, list=lambda: [local_rec]),
    )
    monkeypatch.setattr(
        runtime_check,
        "get_translation_model_manager",
        lambda: SimpleNamespace(is_ready=lambda: True, dependency_status=lambda: {"ready": True, "missing": []}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    result = runtime_check.build_readiness()

    assert result["initialized"] is True
    assert result["capabilities"]["default_translation_engine"] == DEFAULT_TRANSLATION_ENGINE_ID
    assert result["capabilities"]["default_multilingual_translation_engine"] == "deepseek"


def test_detect_js_runtime_prefers_deno(monkeypatch):
    import subprocess

    monkeypatch.setattr(
        runtime_check.shutil,
        "which",
        lambda cmd: "/usr/local/bin/deno" if cmd == "deno" else "/usr/bin/node",
    )

    def _fake_run(args, **_kwargs):
        assert args == ["/usr/local/bin/deno", "--version"]
        return SimpleNamespace(returncode=0, stdout="deno 2.3.3 (stable, release)\nv8 13.5\n")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    info = runtime_check.detect_js_runtime()
    assert info == {
        "available": True,
        "runtime": "deno",
        "version": "2.3.3",
        "status": "available",
    }


def test_detect_js_runtime_accepts_node_22_and_above(monkeypatch):
    import subprocess

    monkeypatch.setattr(
        runtime_check.shutil,
        "which",
        lambda cmd: "/usr/bin/node" if cmd == "node" else None,
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **_kwargs: SimpleNamespace(returncode=0, stdout="v22.14.0\n"),
    )
    info = runtime_check.detect_js_runtime()
    assert info == {
        "available": True,
        "runtime": "node",
        "version": "22.14.0",
        "status": "available",
    }


def test_detect_js_runtime_flags_old_node_as_unsupported_version(monkeypatch):
    import subprocess

    monkeypatch.setattr(
        runtime_check.shutil,
        "which",
        lambda cmd: "/usr/bin/node" if cmd == "node" else None,
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **_kwargs: SimpleNamespace(returncode=0, stdout="v20.11.1\n"),
    )
    info = runtime_check.detect_js_runtime()
    assert info == {
        "available": False,
        "runtime": "node",
        "version": "20.11.1",
        "status": "unsupported_version",
    }


def test_detect_js_runtime_handles_timeout_and_missing(monkeypatch):
    import subprocess

    monkeypatch.setattr(
        runtime_check.shutil,
        "which",
        lambda cmd: "/usr/local/bin/deno" if cmd == "deno" else None,
    )

    def _raise_timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=["deno", "--version"], timeout=3)

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    assert runtime_check.detect_js_runtime() == {
        "available": False,
        "runtime": None,
        "version": None,
        "status": "missing",
    }

    monkeypatch.setattr(runtime_check.shutil, "which", lambda _cmd: None)
    assert runtime_check.detect_js_runtime() == {
        "available": False,
        "runtime": None,
        "version": None,
        "status": "missing",
    }


def test_build_readiness_exposes_js_runtime_non_blocking(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_check, "settings", _settings(tmp_path))
    _ready(monkeypatch)
    monkeypatch.setattr(
        runtime_check,
        "detect_js_runtime",
        lambda: {"available": False, "runtime": None, "version": None, "status": "missing"},
    )

    missing_res = runtime_check.build_readiness()
    assert missing_res["checks"]["js_runtime"] == "missing"
    assert missing_res["capabilities"]["youtube_ejs"] is False
    assert missing_res["ok"] is True
    assert missing_res["initialized"] is True
    assert missing_res["missing"] == []

    monkeypatch.setattr(
        runtime_check,
        "detect_js_runtime",
        lambda: {"available": True, "runtime": "deno", "version": "2.3.3", "status": "available"},
    )
    available_res = runtime_check.build_readiness()
    assert available_res["checks"]["js_runtime"] == "available"
    assert available_res["capabilities"]["youtube_ejs"] is True


def test_build_readiness_exposes_hardware_acceleration_capabilities(monkeypatch, tmp_path):
    current = _settings(tmp_path)
    current.local_whisper_device = "auto"
    current.burn_encoder = "auto"
    monkeypatch.setattr(runtime_check, "settings", current)
    _ready(monkeypatch)
    monkeypatch.setattr(runtime_check, "resolve_whisper_device", lambda device, **_kw: "cuda")
    monkeypatch.setattr(runtime_check, "detect_available_whisper_devices", lambda **_kw: ["cpu", "cuda"])
    monkeypatch.setattr(runtime_check, "detect_hardware_burn_encoders", lambda _bin: ["h264_nvenc"])
    monkeypatch.setattr(runtime_check, "resolve_burn_encoder", lambda _bin, _cfg: "h264_nvenc")

    result = runtime_check.build_readiness()
    assert result["capabilities"]["whisper_device"] == "cuda"
    assert result["capabilities"]["whisper_available_devices"] == ["cpu", "cuda"]
    assert result["capabilities"]["hard_burn_encoder"] == "h264_nvenc"
    assert result["capabilities"]["hard_burn_hardware_encoders"] == ["h264_nvenc"]

    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _bin: False)
    no_hard = runtime_check.build_readiness()
    assert no_hard["capabilities"]["hard_burn"] is False
    assert no_hard["capabilities"]["hard_burn_encoder"] is None
    assert no_hard["capabilities"]["hard_burn_hardware_encoders"] == []


def test_readiness_reports_libx264_when_nvenc_driver_is_missing(monkeypatch, tmp_path):
    from src.core import subtitle_burner as sb

    current = _settings(tmp_path)
    current.local_whisper_device = "cpu"
    current.burn_encoder = "auto"
    monkeypatch.setattr(runtime_check, "settings", current)
    _ready(monkeypatch)
    monkeypatch.setattr(sb, "has_encoder", lambda _bin, name: name == "h264_nvenc")
    monkeypatch.setattr(sb, "cuda_driver_available", lambda: False)
    monkeypatch.setattr(runtime_check, "detect_hardware_burn_encoders", sb.detect_hardware_burn_encoders)
    monkeypatch.setattr(runtime_check, "resolve_burn_encoder", sb.resolve_burn_encoder)

    result = runtime_check.build_readiness()
    assert result["capabilities"]["hard_burn_hardware_encoders"] == []
    assert result["capabilities"]["hard_burn_encoder"] == "libx264"


def test_readiness_token_requirement_follows_trial_mode(monkeypatch, tmp_path):
    current = _settings(tmp_path)
    current.api_token = "legacy-token"
    monkeypatch.setattr(runtime_check, "settings", current)
    _ready(monkeypatch)
    monkeypatch.delenv("SUBTRANS_TRIAL_AUTH", raising=False)
    assert runtime_check.build_readiness()["checks"]["api_token_required"] is False
    current.api_token = None
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    assert runtime_check.build_readiness()["checks"]["api_token_required"] is True
