from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.config.config_repository import MemoryConfigProvider, set_config_provider
from src.config.redis_store import ConfigUnavailable
from src.handler.business_settings import router
from src.handler import deps


def _client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_runtime_settings_read_patch_and_secret_mask(memory_config_provider):
    provider = MemoryConfigProvider()
    set_config_provider(provider)
    provider.mutate(lambda document: document["business"].update({"api_token": "private-token"}))
    with _client() as client:
        initial = client.get("/api/settings/runtime")
        assert initial.status_code == 200
        revision = initial.json()["revision"]

        changed = client.patch(
            "/api/settings/runtime",
            headers={"If-Match": str(revision)},
            json={"pipeline_workers": 4, "transcriber_api_key": "private-key"},
        )
        assert changed.status_code == 200
        assert changed.json()["values"]["pipeline_workers"] == 4
        assert "api_token" not in changed.json()["values"]
        assert "api_token" not in changed.json()["hasSecrets"]
        assert "transcriber_api_key" not in changed.json()["values"]
        assert changed.json()["hasSecrets"]["transcriber_api_key"] is True
        assert "private-key" not in str(changed.json())
        for method in (client.patch, client.put):
            for value in ("new-token", None, ""):
                assert method("/api/settings/runtime", json={"api_token": value}).status_code == 422
        assert client.put("/api/settings/runtime", json={"pipeline_workers": 3}).status_code == 200
        assert provider.read().values["business"]["api_token"] == "private-token"


def test_runtime_settings_conflict_and_validation(memory_config_provider):
    provider = MemoryConfigProvider()
    set_config_provider(provider)
    with _client() as client:
        assert client.patch("/api/settings/runtime", headers={"If-Match": "0"}, json={"debug": True}).status_code == 409
        assert client.patch("/api/settings/runtime", json={"unknown": 1}).status_code == 422
        assert client.patch("/api/settings/runtime", json={"api_token": 2}).status_code == 422
        assert client.patch("/api/settings/runtime", json={"pipeline_workers": None}).status_code == 200
        assert provider.read().values["business"].get("pipeline_workers") is None
        for invalid in (
            {"pipeline_workers": 0},
            {"transcriber_timeout": -5},
            {"vocal_separation_model": "unsupported"},
        ):
            before = provider.read().revision
            assert client.patch("/api/settings/runtime", json=invalid).status_code == 422
            assert provider.read().revision == before


def test_runtime_settings_redis_down_returns_503(monkeypatch):
    class DownProvider:
        def read(self):
            raise ConfigUnavailable("redis down")
        def mutate(self, *_args, **_kwargs):
            raise ConfigUnavailable("redis down")
    set_config_provider(DownProvider())
    with _client() as client:
        assert client.get("/api/settings/runtime").status_code == 503
        assert client.patch("/api/settings/runtime", json={"debug": True}).status_code == 503


def test_style_catalog_and_default_revision(memory_config_provider, monkeypatch):
    from src.core import subtitle_fonts

    provider = MemoryConfigProvider()
    set_config_provider(provider)
    fonts = {"noto-sans-cjk-sc": "verified"}
    monkeypatch.setattr(subtitle_fonts, "available_fonts", lambda: fonts)
    with _client() as client:
        path = "/api/settings/runtime"
        catalog = client.get("/api/settings/subtitle-styles").json()
        assert len(catalog["templates"]) == 3
        assert catalog["defaultSelection"]["preset"] == "classic_bilingual"
        style = catalog["templates"][0]["style"]
        style["primary"]["size720"] = 55
        patch = {"default_subtitle_style": {"kind": "custom", "style": style}}
        headers = {"If-Match": str(catalog["revision"])}
        assert client.patch(path, headers=headers, json=patch).status_code == 200
        assert client.patch(path, headers=headers, json=patch).status_code == 409
        assert client.put(path, json={"pipeline_workers": 3}).status_code == 200
        fonts.clear()
        migrated = client.get("/api/settings/subtitle-styles").json()
        assert migrated["defaultSelection"] == patch["default_subtitle_style"]
        assert "font_unavailable" in migrated["warnings"]
        assert client.patch(path, json=patch).status_code == 422
        assert client.patch(path, json={"default_subtitle_style": None}).status_code == 200
        assert client.get("/api/settings/subtitle-styles").json()["defaultSelection"] == catalog["defaultSelection"]
