"""Offline Draft 2020-12 subset used by the five packaged schemas, plus relations."""

import json
import math
import re
from functools import lru_cache
from importlib.resources import files

from .errors import MediaError, require


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def loads(data):
    try:
        value = json.loads(
            data, object_pairs_hook=unique, parse_constant=lambda _: require(False)
        )
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
        return value
    except (ValueError, RecursionError):
        raise MediaError(8, "schema_invalid") from None


def read(path):
    require(path.is_file(), 3, "artifact_missing")
    return loads(path.read_bytes())


@lru_cache(None)
def schema(name):
    return loads(
        files("src.media_cli").joinpath("schemas", name + ".schema.json").read_bytes()
    )


def structural(rule, x):
    if "$ref" in rule:
        key = rule["$ref"].split("/")[-1]
        structural(schema("common")["$defs"][key], x)
        if key == "bbox":
            require(x[0] + x[2] <= 100 and x[1] + x[3] <= 100, 8, "bbox_out_of_bounds")
        return
    if "anyOf" in rule:
        if x is not None:
            structural(rule["anyOf"][0], x)
        return
    if "const" in rule:
        require(
            x == rule["const"],
            8,
            "unsupported_schema_version"
            if rule["const"] == "1.0"
            else "schema_invalid",
        )
        return
    if "enum" in rule:
        require(x in rule["enum"])
        return
    kind = rule["type"]
    allowed = [kind] if isinstance(kind, str) else kind
    actual = {
        int: "integer",
        float: "number",
        bool: "boolean",
        list: "array",
        dict: "object",
        str: "string",
        type(None): "null",
    }.get(type(x))
    require(actual in allowed or (actual == "integer" and "number" in allowed))
    if actual == "object":
        require(set(rule.get("required", [])) <= x.keys() <= rule["properties"].keys())
        for k, v in x.items():
            structural(rule["properties"][k], v)
    elif actual == "array":
        require(rule.get("minItems", 0) <= len(x) <= rule.get("maxItems", len(x)))
        for j, v in enumerate(x):
            structural(
                rule["prefixItems"][j] if "prefixItems" in rule else rule["items"], v
            )
        if rule.get("uniqueItems"):
            require(len(set(x)) == len(x))
    elif actual == "string" and "pattern" in rule:
        require(
            re.search(rule["pattern"], x)
            and not (rule["pattern"].endswith("$") and x.endswith("\n"))
        )
    elif actual in ("number", "integer"):
        require(
            (actual == "integer" or math.isfinite(x))
            and rule.get("minimum", -math.inf) <= x <= rule.get("maximum", math.inf)
            and x > rule.get("exclusiveMinimum", -math.inf)
        )


def index(items):
    result = {x["id"]: x for x in items}
    require(len(result) == len(items))
    return result


def interval(item, duration, scene=None):
    require(0 <= item["start_ms"] < item["end_ms"] <= duration)
    if scene:
        require(
            scene["start_ms"] <= item["start_ms"] and item["end_ms"] <= scene["end_ms"]
        )


def contains(item, t):
    return item["start_ms"] <= t < item["end_ms"]


def transcript(d):
    words = index(d["words"])
    index(d["segments"])
    ok = d["status"] == "ok"
    require(ok == (d["reason"] is None) == bool(words) == bool(d["segments"]))
    for seq in (d["words"], d["segments"]):
        last = -1
        for item in seq:
            interval(item, d["duration_ms"])
            require(item["start_ms"] >= last)
            last = item["start_ms"]
    require([w for cue in d["segments"] for w in cue["word_ids"]] == list(words))
    for cue in d["segments"]:
        require(
            all(
                words[w]["source_segment"] == cue["source_segment"]
                for w in cue["word_ids"]
            )
        )


def vision(d):
    scenes, frames, raw, candidates, dynamic, protected = [
        index(d[k])
        for k in (
            "scenes",
            "frames",
            "raw_boxes",
            "candidates",
            "dynamic_regions",
            "protected_regions",
        )
    ]
    if d["status"] == "empty":
        require(
            d["reason"] == "no_video_stream"
            and not any((scenes, frames, raw, candidates, dynamic, protected))
        )
        return
    require(scenes and frames)
    if d["status"] == "frames_only":
        require(
            d["reason"] in ("ocr_disabled", "ocr_unavailable")
            and d["ocr_backend"] == "none"
            and not raw
            and not candidates
        )
    else:
        require(d["reason"] is None and d["ocr_backend"] != "none")
    duration = d["duration_ms"]
    last = 0
    for s in scenes.values():
        interval(s, duration)
        require(s["start_ms"] >= last)
        last = s["end_ms"]
        require(
            set(s["frame_ids"])
            == {k for k, f in frames.items() if f["scene_id"] == s["id"]}
        )
    for f in frames.values():
        require(contains(scenes[f["scene_id"]], f["time_ms"]))
        for k in f["dynamic_region_ids"]:
            require(dynamic[k]["scene_id"] == f["scene_id"])
    for r in raw.values():
        require(r["frame_id"] in frames)
    used = set()
    for x in [*dynamic.values(), *protected.values(), *candidates.values()]:
        interval(x, duration, scenes[x["scene_id"]])
        for k in x.get("frame_ids", []):
            require(
                frames[k]["scene_id"] == x["scene_id"]
                and contains(x, frames[k]["time_ms"])
            )
        if "observations" not in x:
            continue
        require(x["dynamic"] == (x["dynamic_kind"] != "none"))
        require(set(x["frame_ids"]) == {o["frame_id"] for o in x["observations"]})
        require(
            set(x["raw_box_ids"])
            == {k for o in x["observations"] for k in o["raw_box_ids"]}
        )
        for o in x["observations"]:
            require(all(raw[k]["frame_id"] == o["frame_id"] for k in o["raw_box_ids"]))
        table = x["table"]
        require((table is not None) == (x["layout"] == "table_row"))
        if table:
            values = table["value_box_ids"]
            for k in values:
                box = raw[k]["bbox"]
                label_ids = table["label_box_ids"]
                if label_ids:
                    label = raw[label_ids[0]]["bbox"]
                    require(
                        abs(box[1] + box[3] / 2 - label[1] - label[3] / 2)
                        <= 0.45 * label[3] + 0.0001
                    )
            require(
                set(values + table["label_box_ids"] + table["text_box_ids"])
                <= set(x["raw_box_ids"])
            )
            require(not used.intersection(values))
            used.update(values)
            require(
                bool(values)
                == bool(table["value_text"])
                == ("missing_value" not in x["review_flags"])
            )


def evidence(element, notes):
    """Require an affirmative, element-specific attestation with exact bounds."""
    prefix = f"time:{element['id']}:{element['start_ms']}-{element['end_ms']}:"
    return any(n.startswith(prefix) and n[len(prefix) :].strip() for n in notes)


def bundle(d, visual=None, speech=None):
    duration = d["video"]["duration_ms"]
    require(any(d["inputs"].values()))
    frames = index(d["frames"])
    elements = index(d["elements"])
    scenes = index(visual["scenes"]) if visual else {}
    originals = index(visual["frames"]) if visual else {}
    candidates = index(visual["candidates"]) if visual else {}
    cues = index(speech["segments"]) if speech else {}
    for f in frames.values():
        require(f["time_ms"] < duration)
        require(
            set(f["element_ids"])
            == {k for k, e in elements.items() if f["id"] in e["frame_ids"]}
        )
        if visual:
            require(
                all(
                    originals[f["id"]][k] == f[k]
                    for k in ("time_ms", "path", "sha256", "scene_id")
                )
            )
    for r in index(d["protected_regions"]).values():
        interval(r, duration, scenes[r["scene_id"]] if visual else None)
    for e in elements.values():
        spoken = e["origin"] == "asr"
        require(spoken == (e["type"] == "speech"))
        interval(e, duration, scenes[e["scene_id"]] if visual and not spoken else None)
        require(e["dynamic"] == (e["dynamic_kind"] != "none"))
        require(e["type"] != "ticker" or e["dynamic"])
        source, translation, reason = [
            (e[k] or "").strip() for k in ("source", "translation", "reason")
        ]
        if e["disposition"] == "translated":
            require(source and translation)
        elif e["disposition"] == "preserved":
            require(source and reason and translation in ("", source))
        else:
            require(reason)
        if spoken:
            require(e["segment_ids"] and d["inputs"]["transcript_sha256"])
        else:
            require(
                e["frame_ids"]
                and e["scene_id"]
                and d["inputs"]["vision_candidates_sha256"]
            )
        if e["origin"] == "ocr":
            require(e["candidate_ids"])
        require(not e["candidate_ids"] or d["inputs"]["vision_candidates_sha256"])
        require(not e["segment_ids"] or d["inputs"]["transcript_sha256"])
        if speech:
            require(set(e["segment_ids"]) <= cues.keys())
        if visual:
            for k in e["candidate_ids"]:
                require(candidates[k]["scene_id"] == e["scene_id"])
        if e["origin"] == "visual":
            notes = d["review"]["notes"]
            if e["placement"] == "overlay":
                require(
                    evidence(e, notes),
                    8,
                    "schema_invalid",
                    "Record verified timing or use panel_only",
                )
            else:
                require(
                    any(
                        e["id"] in note and note.replace(e["id"], "").strip()
                        for note in notes
                    )
                )
        for k in e["frame_ids"]:
            require(
                contains(e, frames[k]["time_ms"])
                and (spoken or frames[k]["scene_id"] == e["scene_id"])
            )
        positions = [p["frame_id"] for p in e["positions"]]
        require(
            len(set(positions)) == len(positions)
            and set(positions) <= set(e["frame_ids"])
        )


def validate(name, data, **context):
    try:
        structural(schema(name), data)
        if name == "transcript":
            transcript(data)
        elif name == "vision_candidates":
            vision(data)
        elif name == "bundle":
            bundle(data, **context)
    except KeyError:
        raise MediaError(8, "broken_reference") from None
    return data
