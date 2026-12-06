import asyncio

import pytest

from src.mcp_server.tools import SubtitleMcpTools
from src.store import DEFAULT_TRANSLATION_ENGINE_ID


class FakeBusinessApi:
    def __init__(self):
        self.created_payload = None

    async def readiness(self):
        return {
            "ok": True,
            "capabilities": {
                "download": True,
                "full_pipeline": True,
                "hard_burn": True,
            },
        }

    async def probe_video(self, url):
        return {"ok": True, "title": "Demo", "webpageUrl": url}

    async def create_task(self, payload):
        self.created_payload = payload
        return {
            "id": "task_1",
            "status": "PENDING",
            "progress": 0,
            "currentStep": None,
            "resourceStatus": "AVAILABLE",
        }

    async def get_task(self, task_id):
        return {
            "id": task_id,
            "status": "SUCCESS",
            "progress": 100,
            "resourceStatus": "AVAILABLE",
            "outputs": {
                "video": "/api/tasks/task_1/download",
                "subtitle": "/api/tasks/task_1/subtitle",
            },
        }

    async def list_tasks(self, limit=50, offset=0, before_id=None, after_id=None):
        self.list_params = {"limit": limit, "offset": offset, "before_id": before_id, "after_id": after_id}
        return [{"id": "task_1", "status": "SUCCESS"}]

    async def retry_task(self, task_id):
        return {"id": task_id, "status": "PENDING"}

    def absolute_url(self, path):
        return f"http://business.test/{path.lstrip('/')}"


def _run(coro):
    return asyncio.run(coro)


def test_start_pipeline_returns_task_id_and_uses_business_contract():
    api = FakeBusinessApi()
    tools = SubtitleMcpTools(api)

    result = _run(tools.start_subtitle_pipeline(
        "https://example.test/video",
        target_lang="ja",
        mode="bilingual",
        burn="soft",
    ))

    assert result["ok"] is True
    assert result["task_id"] == "task_1"
    assert api.created_payload == {
        "url": "https://example.test/video",
        "sourceLang": "en",
        "targetLang": "ja",
        "mode": "bilingual",
        "burn": "soft",
        "model": "local:tiny",
        "engine": DEFAULT_TRANSLATION_ENGINE_ID,
        "needSubtitle": True,
    }


def test_artifacts_are_returned_as_absolute_urls():
    tools = SubtitleMcpTools(FakeBusinessApi())

    result = _run(tools.get_task_artifacts("task_1"))

    assert result == {
        "ok": True,
        "task_id": "task_1",
        "artifacts": [
            {
                "type": "video",
                "filename": "task_1.mp4",
                "download_url": "http://business.test/api/tasks/task_1/download",
            },
            {
                "type": "subtitle",
                "filename": "task_1.srt",
                "download_url": "http://business.test/api/tasks/task_1/subtitle",
            },
        ],
    }


def test_list_tasks_accepts_limit_up_to_200_and_passes_pagination():
    api = FakeBusinessApi()
    tools = SubtitleMcpTools(api)

    res = _run(tools.list_tasks(limit=200, offset=10, before_id="task_b", after_id="task_a"))
    assert res["ok"] is True
    assert res["count"] == 1
    assert api.list_params == {
        "limit": 200,
        "offset": 10,
        "before_id": "task_b",
        "after_id": "task_a",
    }

    # limit > 200 或 offset < 0 返回 INVALID_ARGUMENT
    err_limit = _run(tools.list_tasks(limit=201))
    assert err_limit["ok"] is False
    assert err_limit["error_code"] == "INVALID_ARGUMENT"

    err_offset = _run(tools.list_tasks(offset=-1))
    assert err_offset["ok"] is False
    assert err_offset["error_code"] == "INVALID_ARGUMENT"


def test_start_pipeline_reports_initialization_failure():
    class NotReadyApi(FakeBusinessApi):
        async def readiness(self):
            return {
                "ok": False,
                "capabilities": {"download": False, "full_pipeline": False},
                "config_file": "/project/config.local.json",
                "missing": ["请先在业务设置/API 配置翻译引擎"],
            }

    result = _run(SubtitleMcpTools(NotReadyApi()).start_subtitle_pipeline(
        "https://example.test/video"
    ))

    assert result["ok"] is False
    assert result["error_code"] == "NOT_INITIALIZED"
    assert result["missing"] == ["请先在业务设置/API 配置翻译引擎"]


def test_start_pipeline_uses_default_translation_engine_from_readiness():
    class CloudReadyApi(FakeBusinessApi):
        async def readiness(self):
            return {
                "ok": True,
                "capabilities": {
                    "download": True,
                    "full_pipeline": True,
                    "hard_burn": True,
                    "default_translation_engine": "openai-main",
                },
            }

    api = CloudReadyApi()
    tools = SubtitleMcpTools(api)

    result = _run(tools.start_subtitle_pipeline("https://example.test/video"))

    assert result["ok"] is True
    assert api.created_payload["engine"] == "openai-main"


def test_start_pipeline_works_with_real_build_readiness_on_cloud_only_setup(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import src.handler.deps as deps
    import src.service.runtime_check as runtime_check
    from src.store import TranslationEngine

    current = SimpleNamespace(
        backend_dir=tmp_path,
        data_dir=tmp_path / "data",
        db_path=tmp_path / "state" / "app.db",
        ffmpeg_bin="ffmpeg",
        ffprobe_bin="ffprobe",
        deepseek_api_key=None,
        api_token=None,
        max_upload_mb=2048,
        max_video_minutes=180,
        pipeline_workers=2,
    )
    monkeypatch.setattr(runtime_check, "settings", current)
    local_rec = SimpleNamespace(id=DEFAULT_TRANSLATION_ENGINE_ID, api_type="local_ct2", enabled=1)
    cloud_rec = TranslationEngine(
        id="cloud-anthropic",
        name="Claude",
        api_type="anthropic_compatible",
        base_url="https://api.anthropic.com",
        model="claude-3-5-sonnet",
        api_key="sk-ant-test",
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
        lambda: SimpleNamespace(is_ready=lambda: False, dependency_status=lambda: {"ready": False, "missing": ["ctranslate2"]}),
    )
    monkeypatch.setattr(runtime_check.shutil, "which", lambda command: f"/usr/bin/{command}")
    monkeypatch.setattr(runtime_check.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(runtime_check, "has_subtitles_filter", lambda _: True)

    class RealReadinessApi(FakeBusinessApi):
        async def readiness(self):
            return runtime_check.build_readiness()

    api = RealReadinessApi()
    tools = SubtitleMcpTools(api)
    result = _run(tools.start_subtitle_pipeline("https://example.test/video"))

    assert result["ok"] is True
    assert api.created_payload["engine"] == "cloud-anthropic"
