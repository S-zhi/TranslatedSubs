"""云端试用仅允许浏览器直接加载的任务 URL 使用查询 Token（#309）。"""

import pytest

from src.config.config_repository import get_config_provider
from test_api import _payload, client, creation_plugins  # noqa: F401


TOKEN = "trial-token"


@pytest.fixture
def trial_client(client, monkeypatch):
    monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", "1")
    get_config_provider().mutate(
        lambda document: document["business"].update({"api_token": TOKEN})
    )
    return client


def test_task_list_requires_header(trial_client):
    for headers in ({"Authorization": f"Bearer {TOKEN}"}, {"X-API-Token": TOKEN}):
        assert trial_client.get("/api/tasks", headers=headers).status_code == 200

    for params in ({}, {"token": TOKEN}, {"api_token": TOKEN}):
        assert trial_client.get("/api/tasks", params=params).status_code == 401
    assert trial_client.get("/api/tasks", headers={"X-API-Token": "wrong"}).status_code == 401


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/tasks/task_example"),
    ("GET", "/api/storage/stats"),
    ("DELETE", "/api/tasks/task_example"),
    ("GET", "/api/tasks/task_example/subtitles"),
    ("GET", "/api/tasks/task_example/files"),
])
def test_query_token_rejected_on_other_routes(trial_client, method, path):
    assert trial_client.request(method, path, params={"token": TOKEN}).status_code == 401


def test_browser_task_urls(trial_client):
    created = trial_client.post("/api/tasks", json=_payload(), headers={"X-API-Token": TOKEN})
    assert created.status_code == 201
    task_id = created.json()["id"]
    trial_client._store.update(task_id, status="SUCCESS", progress=100, tts_status="SUCCESS")
    directory = trial_client._tmp / task_id
    directory.mkdir(exist_ok=True)
    for name in ("source.mp4", "output.mp4", "output_dubbed.mp4"):
        (directory / name).write_bytes(b"video")
    (directory / "translated.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    base = f"/api/tasks/{task_id}"
    params = {"token": TOKEN}
    for route in ("source", "download", "dubbed"):
        assert trial_client.head(f"{base}/{route}", params=params).status_code == 204
        assert trial_client.get(f"{base}/{route}", params=params).status_code == 200
    for route in ("stream", "subtitle"):
        assert trial_client.get(f"{base}/{route}", params=params).status_code == 200
    assert trial_client.get(f"{base}/file", params={**params, "path": "output.mp4"}).status_code == 200

    for invalid in ({"api_token": TOKEN}, {"token": "wrong"}):
        assert trial_client.get(f"{base}/download", params=invalid).status_code == 401
    assert trial_client.get(
        f"{base}/download", params=params, headers={"X-API-Token": "wrong"}
    ).status_code == 401


@pytest.mark.parametrize("trial_auth", [None, "0"])
def test_self_hosted_without_token(client, monkeypatch, trial_auth):
    if trial_auth is None:
        monkeypatch.delenv("SUBTRANS_TRIAL_AUTH", raising=False)
    else:
        monkeypatch.setenv("SUBTRANS_TRIAL_AUTH", trial_auth)
    assert client.get("/api/tasks").status_code == 200
