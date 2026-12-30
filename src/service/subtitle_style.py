"""Derive the execution copy without changing the creation plan."""
from src.core.subtitle_fonts import available_fonts
from src.core.subtitle_style import effective


def render_slot(record, slot, mode, override=None, binary=None):
    config = dict(slot["config"], mode=mode)
    snapshot = effective(record, config, override) if mode == "hard" else None
    for key in ("style", "styleSnapshot", "styleFingerprint"):
        config.pop(key, None)
    if snapshot:
        chosen = snapshot["selection"]
        if chosen["kind"] == "preset" and (
            override or record.subtitle_style or record.subtitle_style_json
            or slot["config"].get("style") or slot["config"].get("styleSnapshot")
        ):
            config["style"] = chosen["preset"]
        if slot["plugin_id"] == "builtin.ffmpeg_render":
            fonts = available_fonts(binary)
            config["styleSnapshot"] = snapshot
            config["styleFingerprint"] = "ass-v1:" + ",".join(fonts.values())
        elif chosen["kind"] == "custom":
            raise ValueError("渲染插件不支持自定义字幕样式")
    return {**slot, "config": config}
