"""Desktop routes when the optional Web workbench is absent."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.desktop.api import create_desktop_router


def test_missing_web_directory_does_not_register_config_route(tmp_path):
    app = FastAPI()
    app.include_router(create_desktop_router(tmp_path / "missing-web"))
    with TestClient(app) as client:
        assert client.get("/config.js").status_code == 404
        assert client.get("/").status_code == 404
        assert "/api/desktop/status" in app.openapi()["paths"]


def test_existing_web_directory_keeps_desktop_config(tmp_path):
    (tmp_path / "config.js").write_text("window.APP_CONFIG = {};", encoding="utf-8")
    app = FastAPI()
    app.include_router(create_desktop_router(tmp_path))
    with TestClient(app) as client:
        response = client.get("/config.js")
    assert response.status_code == 200
    assert response.text.startswith("window.APP_CONFIG = {};")
