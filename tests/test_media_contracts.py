import pytest
from media_support import FIX, call, read

from src.media_cli.contracts import loads, schema, validate
from src.media_cli.errors import MediaError
from src.media_cli.workspace import begin_bundle, publish_bundle

pytest_plugins = ["media_fixtures"]


def test_all_examples_validate():
    for path in (FIX / "contracts/valid").glob("*.json"):
        validate(path.stem, read(path))
    with pytest.raises(MediaError):
        validate("bundle", read(FIX / "contracts/invalid/bundle.json"))


def test_schema_definitions():
    validator = pytest.importorskip("jsonschema").Draft202012Validator
    from referencing import Registry, Resource

    common = schema("common")
    validator.check_schema(common)
    registry = Registry().with_resource(common["$id"], Resource.from_contents(common))
    for path in (FIX / "contracts/valid").glob("*.json"):
        definition = schema(path.stem)
        validator.check_schema(definition)
        validator(definition, registry=registry).validate(read(path))


@pytest.mark.parametrize(
    "field,value",
    [
        ("bbox", [101, 0, 10, 10]),
        ("bbox", [95, 20, 10, 5]),
        ("bbox", [0, 0, 0, 5]),
        ("bbox", [0, 10, 1280, 720]),
        ("frame_ids", ["bad"]),
        ("scene_id", "bad"),
        ("start_ms", 2000),
        ("end_ms", 2001),
        ("dynamic_kind", "ticker"),
        ("translation", ""),
        ("type", "ticker"),
    ],
)
def test_rejects_invalid_bbox_and_reference(field, value):
    d = read(FIX / "render/bundle.example.json")
    d["elements"][0][field] = value
    with pytest.raises(MediaError):
        validate("bundle", d)


def test_bundle_requires_preserve_reason():
    d = read(FIX / "render/bundle.example.json")
    d["elements"][0].update(disposition="preserved", translation=None)
    with pytest.raises(MediaError):
        validate("bundle", d)


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', "[NaN]", "[Infinity]", "[1e999]"])
def test_strict_json(raw):
    with pytest.raises(MediaError):
        loads(raw)


def test_duplicates_version_and_paths():
    for changes in [
        dict(schema_version="9"),
        dict(video=dict(path="../test")),
        dict(video=dict(path="/file")),
    ]:
        d = read(FIX / "render/bundle.example.json")
        if "video" in changes:
            d["video"].update(changes["video"])
        else:
            d.update(changes)
        with pytest.raises(MediaError):
            validate("bundle", d)
    d = read(FIX / "render/bundle.example.json")
    d["elements"] *= 2
    with pytest.raises(MediaError):
        validate("bundle", d)


def test_visual_element_without_time_evidence_panel_only(work, capsys):
    expected = begin_bundle(work)
    d = read(work / "bundle.json")
    d["elements"][0]["placement"] = "overlay"
    with pytest.raises(MediaError) as exc:
        publish_bundle(work, expected, d)
    assert exc.value.exit_code == 8
    call(capsys, work, "render")
    assert "Hello" in (work / "index.html").read_text()
    d["review"]["notes"] = ["time:title:0-2000:checked adjacent frames"]
    publish_bundle(work, expected, d)


def test_probability_cannot_be_assigned_twice(work, capsys, monkeypatch):
    from src.media_cli.vision import ocr

    class Table:
        def recognize(self, path, width, height):
            if path.name == "retry.png":
                return []
            return [
                (
                    [[x * width / 1280, y * height / 720] for x, y in r["quad"]],
                    r["text"],
                    r["score"],
                )
                for r in read(FIX / "ocr/recap.json")
            ]

    monkeypatch.setattr(ocr, "RapidBackend", Table)
    call(capsys, work, "vision", "--ocr", "rapidocr")
    data = read(work / "vision_candidates.json")
    rows = [c for c in data["candidates"] if c["table"]]
    assert len(rows) == 18
    assert rows[14]["table"]["value_text"] is None
    assert "missing_value" in rows[14]["review_flags"]
    duplicate = dict(rows[0], id="duplicate_row")
    data["candidates"].append(duplicate)
    with pytest.raises(MediaError):
        validate("vision_candidates", data)
