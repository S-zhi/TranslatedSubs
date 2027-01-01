"""Workspace paths, advisory locking, atomic writes and Skill publication."""

import fcntl
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .contracts import read, validate
from .errors import MediaError, require
from .fingerprints import encode, sha


def safe(root, name):
    require(
        isinstance(name, str)
        and not any(c in name for c in ("\\", ":", "\0"))
        and all(p not in ("", ".", "..") for p in name.split("/")),
        3,
        "workspace_invalid",
    )
    target = root
    for part in name.split("/"):
        target = target / part
        require(not target.is_symlink(), 3, "workspace_invalid")
    return target


@contextmanager
def locked(workspace, create=False):
    root = Path(workspace).resolve()
    require(not root.exists() or root.is_dir(), 3, "workspace_invalid")
    if create:
        root.mkdir(parents=True, exist_ok=True)
    require(root.is_dir(), 3, "workspace_invalid")
    lock = safe(root, ".state/workspace.lock")
    lock.parent.mkdir(exist_ok=True)
    with lock.open("a+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise MediaError(11, "workspace_busy") from None
        safe(root, ".state/tmp").mkdir(exist_ok=True)
        yield root


def atomic(root, name, data):
    path = safe(root, name)
    with tempfile.TemporaryDirectory(dir=safe(root, ".state/tmp")) as directory:
        tmp = Path(directory) / "new"
        tmp.write_bytes(encode(data))
        os.replace(tmp, path)


def snapshot(root, manifest):
    from .manifest import current

    result = dict(workspace=str(root), workspace_id=manifest["workspace_id"])
    for stage, name in [
        ("fetch", "media.json"),
        ("transcribe", "transcript.json"),
        ("vision", "vision_candidates.json"),
    ]:
        record = manifest["stages"][stage]
        if (
            stage != "fetch"
            and record["status"] == "pending"
            and not safe(root, name).exists()
        ):
            result[stage] = None
        else:
            current(root, manifest, stage)
            result[stage] = sha(safe(root, name))
    path = safe(root, "bundle.json")
    require(not path.exists() or path.is_file(), 3, "workspace_invalid")
    result["bundle"] = sha(path) if path.is_file() else None
    result["media"] = manifest["source"]["media_sha256"]
    return result


def begin_bundle(workspace):
    from .manifest import load

    with locked(workspace) as root:
        return snapshot(root, load(root))


def publish_bundle(workspace, expected, data):
    from .manifest import load, verify_bundle

    with locked(workspace) as root:
        manifest = load(root)
        actual = snapshot(root, manifest)
        require(actual.pop("bundle") == expected.get("bundle"), 11, "workspace_busy")
        require(
            actual == {k: v for k, v in expected.items() if k != "bundle"},
            3,
            "upstream_stale",
        )
        with tempfile.TemporaryDirectory(dir=safe(root, ".state/tmp")) as directory:
            tmp = Path(directory) / "bundle.json"
            validate("bundle", data)
            tmp.write_bytes(encode(data))
            verify_bundle(root, manifest, read(tmp))
            os.replace(tmp, safe(root, "bundle.json"))
