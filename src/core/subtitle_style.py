"""Versioned, closed subtitle style contract. Never accept ASS or font families."""
from __future__ import annotations

import json
from copy import deepcopy
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from src.core.ass_utils import ASS_STYLES, DEFAULT_ASS_STYLE, resolve_ass_style

V1_METRICS = deepcopy(ASS_STYLES)
PresetName = Literal["classic_bilingual", "dark_box", "mobile_large"]
FONT_FAMILIES = {
    "noto-sans-cjk-sc": "Noto Sans CJK SC",
    "noto-serif-cjk-sc": "Noto Serif CJK SC",
    "noto-sans-sc": "Noto Sans SC",
}
LIMITS = {"size720": (16, 96, 1), "opacity": (0, 100, 1),
          "width720": (0, 12, 0.1), "bottomPercent": (0, 30, 0.1)}


def number(key):
    low, high, step = LIMITS[key]
    return Field(ge=low, le=high, multiple_of=step)


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Color(Closed):
    rgb: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    opacity: int = number("opacity")

    @field_validator("rgb")
    @classmethod
    def normalize(cls, value):
        return value.upper()


class Outline(Color):
    width720: float = number("width720")


class Box(Color):
    enabled: bool


class Role(Closed):
    size720: int = number("size720")
    text: Color
    outline: Outline


class SubtitleStyleV1(Closed):
    version: int = Field(ge=1, le=1)
    basePreset: PresetName
    fontId: str
    primary: Role
    secondary: Role
    box: Box
    bottomPercent: float = number("bottomPercent")
    order: Literal["translation_top", "original_top"]

    @field_validator("fontId")
    @classmethod
    def registered(cls, value):
        if value not in FONT_FAMILIES:
            raise ValueError("invalid fontId")
        return value


class Preset(Closed):
    kind: Literal["preset"]
    preset: PresetName


class Custom(Closed):
    kind: Literal["custom"]
    style: SubtitleStyleV1


Selection = Annotated[Preset | Custom, Field(discriminator="kind")]
selection_adapter = TypeAdapter(Selection)


def preset(name=DEFAULT_ASS_STYLE):
    return Preset(kind="preset", preset=name).model_dump()


def selection(value):
    return selection_adapter.validate_python(value).model_dump()


def _color(value):
    return dict(rgb="#" + value[8:10] + value[6:8] + value[4:6],
                opacity=round(100 - int(value[2:4], 16) * 100 / 255))


def template(name):
    base = V1_METRICS[name]

    def role(key):
        spec = base[key]
        return dict(size720=round(720 * spec["font_ratio"]),
                    text=_color(spec["primary_colour"]),
                    outline=dict(**_color(spec["outline_colour"]), width720=spec["outline"]))

    return SubtitleStyleV1(
        version=1, basePreset=name, fontId=next(iter(FONT_FAMILIES)),
        primary=role("primary"), secondary=role("secondary"),
        box=dict(**_color(base["primary"]["back_colour"]),
                 enabled=base["primary"]["border_style"] == 3),
        bottomPercent=round(base["margin_v_ratio"] * 100, 1), order="translation_top",
    ).model_dump()


def freeze(value):
    chosen = selection(value)
    name = chosen.get("preset") or chosen["style"]["basePreset"]
    return {"selection": chosen, "template": template(name), "metrics": deepcopy(V1_METRICS[name])}


def validate_snapshot(raw):
    # v1 preset definitions are immutable. Future presets need a new version.
    if not isinstance(raw, dict) or "selection" not in raw:
        raise ValueError("invalid style snapshot")
    expected = freeze(raw["selection"])
    if raw != expected or json.dumps(raw, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("invalid style snapshot")
    return expected


def effective(record, config=None, override=None):
    if override:
        return freeze(preset(override))
    raw = getattr(record, "subtitle_style_json", None)
    if raw is not None:
        return validate_snapshot(json.loads(raw))
    legacy = getattr(record, "subtitle_style", None)
    if not legacy:
        if config is None:
            plan = json.loads(getattr(record, "plugin_plan_json", None) or "{}")
            config = plan.get("slots", {}).get("render.subtitle", {}).get("config", {})
        if "styleSnapshot" in config:
            return validate_snapshot(config["styleSnapshot"])
        legacy = config.get("style")
    return freeze(preset(resolve_ass_style(legacy)[0]))


def summary(record):
    try:
        chosen = effective(record)["selection"]
    except (ValueError, TypeError, AttributeError):
        return None
    if chosen["kind"] == "preset":
        return ASS_STYLES[chosen["preset"]]["label"]
    style = chosen["style"]
    return f'{FONT_FAMILIES[style["fontId"]]} · {style["primary"]["size720"]} px'


def style_fields(snapshot):
    return dict(subtitle_style=snapshot["selection"].get("preset"),
                subtitle_style_json=json.dumps(snapshot, ensure_ascii=False))
