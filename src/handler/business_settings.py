"""Shared business configuration API backed by the Redis aggregate store."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import RootModel

from src.config.config import _validate_business_patch
from src.config.config_repository import get_config_provider
from src.config.redis_store import ConfigUnavailable, RevisionConflict
from src.config.schema import BUSINESS_DEFAULTS, SECRET_KEYS, effective_business_values
from src.handler.deps import require_api_token

router = APIRouter(prefix="/api/settings", tags=["runtime-settings"])


class RuntimeSettingsPayload(RootModel[dict[str, Any]]):
    pass


def _public(snapshot) -> dict[str, Any]:
    business = effective_business_values(snapshot.values["business"])
    values = {
        key: value for key, value in business.items()
        if key in BUSINESS_DEFAULTS and key not in SECRET_KEYS
    }
    return {
        "schema": snapshot.schema,
        "revision": snapshot.revision,
        "updatedAt": snapshot.updated_at,
        "values": values,
        "hasSecrets": {
            key: bool(business.get(key))
            for key in sorted(SECRET_KEYS - {"api_token"})
        },
    }


def _save(values: dict[str, Any], expected_revision: int | None, *, replace: bool = False):
    try:
        if "api_token" in values:
            raise ValueError("api_token 由试用服务管理")
        clean = _validate_business_patch(values)
        if clean.get("default_subtitle_style") is not None:
            from src.core.subtitle_fonts import check_font
            from src.core.subtitle_style import selection
            clean["default_subtitle_style"] = selection(clean["default_subtitle_style"])
            check_font(clean["default_subtitle_style"])

        def apply(document: dict[str, Any]) -> dict[str, Any]:
            business = document["business"]
            if replace:
                secrets = {key: business[key] for key in SECRET_KEYS if key in business}
                if "default_subtitle_style" in business:
                    secrets["default_subtitle_style"] = business["default_subtitle_style"]
                business.clear()
                business.update(BUSINESS_DEFAULTS)
                business.update(secrets)
            for key, value in clean.items():
                if value is None:
                    business.pop(key, None)
                else:
                    business[key] = value
            return document

        return _public(get_config_provider().mutate(apply, expected_revision=expected_revision))
    except RevisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConfigUnavailable as exc:
        raise HTTPException(status_code=503, detail="Redis 配置存储不可用") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    raw = if_match.strip().strip('"')
    try:
        return int(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="If-Match 必须是配置 revision") from exc


@router.get("/runtime", dependencies=[Depends(require_api_token)])
def get_runtime_settings() -> dict[str, Any]:
    try:
        return _public(get_config_provider().read())
    except ConfigUnavailable as exc:
        raise HTTPException(status_code=503, detail="Redis 配置存储不可用") from exc


@router.patch("/runtime", dependencies=[Depends(require_api_token)])
def patch_runtime_settings(
    body: RuntimeSettingsPayload,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> dict[str, Any]:
    return _save(body.root, _revision(if_match))


@router.put("/runtime", dependencies=[Depends(require_api_token)])
def put_runtime_settings(
    body: RuntimeSettingsPayload,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> dict[str, Any]:
    return _save(body.root, _revision(if_match), replace=True)


@router.get("/subtitle-styles", dependencies=[Depends(require_api_token)])
def subtitle_styles():
    from src.core.subtitle_fonts import available_fonts, font_status
    from src.core.subtitle_style import ASS_STYLES, FONT_FAMILIES, LIMITS, preset, template

    runtime = get_runtime_settings()
    chosen = runtime["values"].get("default_subtitle_style") or preset()
    fonts = available_fonts()
    return {
        "revision": runtime["revision"], "defaultSelection": chosen, "limits": LIMITS,
        "templates": [{"preset": key, "label": spec["label"], "style": template(key),
                       "metrics": spec} for key, spec in ASS_STYLES.items()],
        "fonts": [{"id": key, "name": FONT_FAMILIES[key], "preview": "opentype", "fingerprint": fonts[key]} for key in fonts],
        **font_status(chosen, fonts),
    }


@router.get("/subtitle-styles/fonts/{font_id}/{weight}", dependencies=[Depends(require_api_token)])
def subtitle_font(font_id: str, weight: int):
    from fastapi import Response
    from src.core.subtitle_fonts import preview_face

    if weight not in (400, 700):
        raise HTTPException(404)
    try:
        data = preview_face(font_id, weight == 700)
    except (KeyError, OSError) as exc:
        raise HTTPException(404) from exc
    return Response(data, media_type="font/otf", headers={"Cache-Control": "private, max-age=3600"})
