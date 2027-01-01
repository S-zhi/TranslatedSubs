import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import VERSION, fetch
from .contracts import read, validate
from .errors import MediaError, require, sanitize
from .fingerprints import digest, sha
from .workspace import atomic, safe

SUCCESS = ("succeeded", "degraded")
FILES = {"transcribe": "transcript", "vision": "vision_candidates"}


def now():
    return datetime.now(timezone.utc).isoformat()


def blank(stage):
    return dict(
        status="pending",
        attempt=0,
        algorithm_version=stage + "-1",
        input_hash=None,
        params_hash=None,
        params={},
        artifacts=[],
        warnings=[],
        error=None,
        started_at=None,
        finished_at=None,
    )


def load(root, create=False):
    path = safe(root, "manifest.json")
    if not path.exists() and create:
        return dict(
            schema_version="1.0",
            tool_version=VERSION,
            workspace_id="ws_" + uuid4().hex,
            created_at=now(),
            updated_at=now(),
            source=None,
            stages={
                k: blank(k) for k in ("fetch", "transcribe", "vision", "render_html")
            },
            bundle=None,
            exports=[],
        )
    return validate("manifest", read(path))


def save(root, m):
    m["updated_at"] = now()
    atomic(root, "manifest.json", validate("manifest", m))


def artifact(root, name):
    path = safe(root, name)
    require(path.is_file(), 3, "artifact_missing")
    return dict(path=name, sha256=sha(path), size_bytes=path.stat().st_size)


def check(root, record):
    require(record["status"] in SUCCESS and record["artifacts"], 3, "upstream_stale")
    for item in record["artifacts"]:
        require(artifact(root, item["path"]) == item, 3, "upstream_stale")


def current(root, m, stage):
    record = m["stages"][stage]
    try:
        check(root, record)
        paths = {x["path"]: x["sha256"] for x in record["artifacts"]}
        if stage == "fetch":
            d = read(safe(root, "media.json"))
            require(
                "media.json" in paths
                and d["media_sha256"] == paths[d["path"]] == m["source"]["media_sha256"]
            )
        else:
            name = FILES[stage]
            require(name + ".json" in paths)
            d = validate(name, read(safe(root, name + ".json")))
            require(
                d["media_sha256"] == m["source"]["media_sha256"]
                and d["duration_ms"] == read(safe(root, "media.json"))["duration_ms"]
            )
            if stage == "vision":
                for f in d["frames"]:
                    require(paths[f["path"]] == f["sha256"])
            else:
                require("original.srt" in paths)
        return d
    except (KeyError, TypeError, MediaError):
        raise MediaError(
            3, "upstream_stale", f"Check {stage} artifacts and rerun {stage}"
        ) from None


def verify_bundle(root, m, data):
    validate("bundle", data)
    media = current(root, m, "fetch")
    require(
        all(media[k] == v for k, v in data["video"].items() if k != "title"),
        3,
        "upstream_stale",
        "Check video metadata and media_sha256",
    )
    upstream = {}
    for stage, name in FILES.items():
        field = name + "_sha256"
        expected = data["inputs"][field]
        if expected:
            upstream[stage] = current(root, m, stage)
            require(
                sha(root / (name + ".json")) == expected,
                3,
                "upstream_stale",
                "Recheck " + field,
            )
    require(not data["frames"] or "vision" in upstream)
    for e in data["elements"]:
        require(not e["segment_ids"] or "transcribe" in upstream)
        require(not e["candidate_ids"] or "vision" in upstream)
    validate(
        "bundle", data, visual=upstream.get("vision"), speech=upstream.get("transcribe")
    )
    return upstream.get("vision", {})


def stale(record):
    if record["status"] in SUCCESS:
        record.update(status="stale", artifacts=[])


def invalidate(m, stage, value):
    if stage == "fetch":
        if m["source"] and m["source"]["media_sha256"] == value:
            return
        for k in FILES:
            stale(m["stages"][k])
    elif stage in FILES:
        field = FILES[stage] + "_sha256"
        if not m["bundle"] or m["bundle"][field] in (None, value):
            return
    stale(m["stages"]["render_html"])
    m["exports"] = []
    m["bundle"] = None


def execute(root, a):
    m = load(root, a.stage == "fetch")
    a.root = root
    # Only private stage directories left by interrupted CLI attempts are removed.
    for orphan in safe(root, ".state/tmp").glob("stage-*"):
        if orphan.is_dir() and not orphan.is_symlink():
            shutil.rmtree(orphan)
    for r in [*m["stages"].values(), *m["exports"]]:
        if r["status"] == "running":
            r.update(
                status="failed",
                finished_at=now(),
                error=MediaError(130, "interrupted").payload(),
                artifacts=[],
            )
            save(root, m)
    stage = a.stage
    extra = {}
    if stage == "fetch":
        module = fetch
    else:
        a.media = current(root, m, "fetch")
        a.source = safe(root, a.media["path"])
        if stage == "vision":
            from . import vision as module
        elif stage == "transcribe":
            from . import transcribe as module
        else:
            from . import render as module

            stage = "render_html" if a.format == "html" else "export"
            module.review(a, m)
            if stage == "render_html":
                extra = a.review
    a.input_hash, a.params = module.prepare(a)
    if stage != "render_html":
        tools = (
            ["ffprobe"]
            if stage == "fetch"
            else ["ffmpeg", "ffprobe"]
            if stage in ("vision", "export")
            else ["ffmpeg"]
        )
        a.params["runtime"] = digest(
            [
                (name, Path(exe).stat().st_mtime_ns, Path(exe).stat().st_size)
                for name in tools
                if (exe := shutil.which(name))
            ]
        )
    algo = stage + "-1"
    ph = digest([algo, "1.0", a.params])
    if stage == "export":
        record = next((x for x in m["exports"] if x["params_hash"] == ph), None)
        if record is None:
            record = blank(stage)
            m["exports"].append(record)
    else:
        record = m["stages"][stage]

    def result(cached):
        return dict(
            status=record["status"],
            cached=cached,
            artifacts=[v["path"] for v in record["artifacts"]],
            warnings=record["warnings"],
            **extra,
        )

    a.repair = False
    if (
        not a.force
        and record["status"] in SUCCESS
        and record["input_hash"] == a.input_hash
        and record["params_hash"] == ph
    ):
        try:
            if stage in ("fetch", *FILES):
                current(root, m, stage)
            else:
                check(root, record)
                require(stage != "render_html" or a.review_valid)
            return result(True)
        except MediaError:
            if stage in FILES:
                first = record["artifacts"][:1]
                name = FILES[stage] + ".json"
                if (
                    first
                    and safe(root, name).is_file()
                    and artifact(root, name) == first[0]
                ):
                    validate(FILES[stage], read(root / name))
                    a.repair = True
    if stage == "fetch" and a.remote and a.offline:
        raise MediaError(5, "offline_cache_miss")
    record.update(
        status="running",
        algorithm_version=algo,
        input_hash=a.input_hash,
        params=a.params,
        params_hash=ph,
        attempt=record["attempt"] + 1,
        started_at=now(),
        finished_at=None,
        warnings=[],
        artifacts=[],
        error=None,
    )
    save(root, m)
    try:
        with tempfile.TemporaryDirectory(
            prefix="stage-", dir=safe(root, ".state/tmp")
        ) as folder:
            tmp = Path(folder)
            names, warnings = module.build(a, tmp)
            artifacts = [artifact(tmp, n) for n in names]
            targets = [safe(root, n) for n in names]
            if stage in FILES:
                data = validate(FILES[stage], read(tmp / names[0]))
                if stage == "vision":
                    require(
                        [(f["path"], f["sha256"]) for f in data["frames"]]
                        == [(art["path"], art["sha256"]) for art in artifacts[1:]]
                    )
            if stage == "fetch":
                data = read(tmp / "media.json")
                require(data["media_sha256"] == artifacts[1]["sha256"])
            for name, target in zip(names, targets):
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(tmp / name, target)
            if stage == "fetch":
                value = artifacts[1]["sha256"]
                invalidate(m, stage, value)
                m["source"] = dict(
                    kind="remote" if a.remote else "local", media_sha256=value
                )
            elif stage in FILES:
                invalidate(m, stage, artifacts[0]["sha256"])
            elif stage == "render_html":
                atomic(
                    root,
                    ".state/review.json",
                    dict(**extra, html_sha256=artifacts[0]["sha256"], path=a.output),
                )
            else:
                m["exports"] = [
                    r
                    for r in m["exports"]
                    if r is record or r["params"].get("output") != a.output
                ]
            status = (
                "degraded"
                if stage == "vision"
                and any(w in warnings for w in ("ocr_disabled", "ocr_unavailable"))
                else "succeeded"
            )
            record.update(
                status=status, artifacts=artifacts, warnings=warnings, finished_at=now()
            )
            save(root, m)
            return result(False)
    except (Exception, KeyboardInterrupt) as e:
        err = sanitize(e)
        record.update(
            status="failed", error=err.payload(), artifacts=[], finished_at=now()
        )
        save(root, m)
        raise err from None
