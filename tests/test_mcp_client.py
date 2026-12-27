import asyncio

import httpx
import pytest

from src.mcp_server.business_client import (
    BusinessApiClient,
    BusinessApiConfig,
    BusinessApiError,
)


def _run(coro):
    return asyncio.run(coro)


def test_business_client_posts_task_payload():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/tasks"
        assert request.headers["accept"] == "application/json"
        assert request.read()  # request body is present
        return httpx.Response(201, json={"id": "task_1", "status": "PENDING"})

    client = BusinessApiClient(
        BusinessApiConfig(base_url="http://business.test"),
        transport=httpx.MockTransport(handler),
    )

    result = _run(client.create_task({"url": "https://example.test/video"}))

    assert result == {"id": "task_1", "status": "PENDING"}


def test_business_client_list_tasks_passes_pagination_query_params():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/tasks"
        assert request.url.params["limit"] == "100"
        assert request.url.params["offset"] == "20"
        assert request.url.params["before_id"] == "task_before"
        assert request.url.params["after_id"] == "task_after"
        return httpx.Response(200, json=[{"id": "task_1", "status": "SUCCESS"}])

    client = BusinessApiClient(
        BusinessApiConfig(base_url="http://business.test"),
        transport=httpx.MockTransport(handler),
    )

    result = _run(client.list_tasks(limit=100, offset=20, before_id="task_before", after_id="task_after"))

    assert result == [{"id": "task_1", "status": "SUCCESS"}]


def test_business_client_maps_missing_task():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "任务不存在"})

    client = BusinessApiClient(
        BusinessApiConfig(base_url="http://business.test"),
        transport=httpx.MockTransport(handler),
    )

    async def call():
        with pytest.raises(BusinessApiError) as exc_info:
            await client.get_task("missing")
        return exc_info

    exc_info = _run(call())

    assert exc_info.value.code == "TASK_NOT_FOUND"
    assert exc_info.value.message == "任务不存在"


def test_business_client_get_task_subtitles_and_error_mapping():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        if request.url.path == "/api/tasks/task_1/subtitles":
            return httpx.Response(
                200,
                json={
                    "taskId": "task_1",
                    "title": "Demo",
                    "burn": "hard",
                    "hasOriginal": True,
                    "hasTranslated": True,
                    "original": [{"index": 1, "start": 0.0, "end": 1.0, "text": "Hello"}],
                    "translated": [{"index": 1, "start": 0.0, "end": 1.0, "text": "你好"}],
                },
            )
        if request.url.path == "/api/tasks/pending_1/subtitles":
            return httpx.Response(409, json={"detail": "该任务尚未生成字幕，请先运行一次完整流水线"})
        return httpx.Response(404, json={"detail": "任务不存在"})

    client = BusinessApiClient(
        BusinessApiConfig(base_url="http://business.test"),
        transport=httpx.MockTransport(handler),
    )

    data = _run(client.get_task_subtitles("task_1"))
    assert data["taskId"] == "task_1"
    assert len(data["translated"]) == 1

    async def call_conflict():
        with pytest.raises(BusinessApiError) as exc_info:
            await client.get_task_subtitles("pending_1")
        return exc_info.value

    conflict_err = _run(call_conflict())
    assert conflict_err.code == "TASK_NOT_READY"
    assert "尚未生成字幕" in conflict_err.message

    async def call_missing():
        with pytest.raises(BusinessApiError) as exc_info:
            await client.get_task_subtitles("missing")
        return exc_info.value

    missing_err = _run(call_missing())
    assert missing_err.code == "TASK_NOT_FOUND"


def test_business_client_cancel_task_and_structured_422_error():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/api/tasks/task_1/cancel":
            return httpx.Response(200, json={"id": "task_1", "status": "CANCELLED"})
        if request.method == "POST" and request.url.path == "/api/tasks/done_1/cancel":
            return httpx.Response(409, json={"detail": "任务非运行状态，无法取消"})
        if request.method == "POST" and request.url.path == "/api/tasks":
            return httpx.Response(
                422,
                json={
                    "detail": {
                        "code": "UNSUPPORTED_TRANSLATION_LANGUAGE",
                        "message": "当前本地引擎仅支持英译中",
                    }
                },
            )
        return httpx.Response(404, json={"detail": "not found"})

    client = BusinessApiClient(
        BusinessApiConfig(base_url="http://business.test"),
        transport=httpx.MockTransport(handler),
    )

    cancelled = _run(client.cancel_task("task_1"))
    assert cancelled == {"id": "task_1", "status": "CANCELLED"}

    async def call_conflict():
        with pytest.raises(BusinessApiError) as exc_info:
            await client.cancel_task("done_1")
        return exc_info.value

    conflict_err = _run(call_conflict())
    assert conflict_err.code == "TASK_NOT_READY"
    assert "无法取消" in conflict_err.message

    async def call_422():
        with pytest.raises(BusinessApiError) as exc_info:
            await client.create_task({"url": "https://example.test/v"})
        return exc_info.value

    err_422 = _run(call_422())
    assert err_422.code == "UNSUPPORTED_TRANSLATION_LANGUAGE"
    assert err_422.message == "当前本地引擎仅支持英译中"


def test_business_client_does_not_forward_workbench_credentials(monkeypatch, memory_config_provider):
    import src.mcp_server.business_client as business_client

    memory_config_provider.mutate(
        lambda document: document["business"].update({"api_token": "obsolete-secret"})
    )
    monkeypatch.setattr(
        business_client, "load_bootstrap",
        lambda: {"mcp": {"baseUrl": "http://business.test", "timeout": 15}},
    )
    async def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert "x-api-token" not in request.headers
        assert request.headers["x-task-origin"] == "mcp"
        return httpx.Response(201, json={"id": "task_1"})

    client = BusinessApiClient(transport=httpx.MockTransport(handler))
    assert _run(client.create_task({"url": "https://example.test/video"})) == {"id": "task_1"}
