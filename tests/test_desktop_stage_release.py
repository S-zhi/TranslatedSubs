import hashlib
import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/desktop/stage-release.sh"
BASE = "TranslateSub-1.2.3-macos-arm64-dev"


@pytest.fixture
def staging(tmp_path):
    source = tmp_path / "macos"
    release = tmp_path / "release"
    source.mkdir()
    release.mkdir()
    dmg = source / f"{BASE}.dmg"
    dmg.write_bytes(b"fixture disk image")
    checksum = source / f"{BASE}.sha256"
    checksum.write_text(f"{hashlib.sha256(dmg.read_bytes()).hexdigest()}  {dmg.name}\n")
    (release / "install.sh").write_text("#!/bin/sh\n")
    (release / "release-notes.md").write_text("# Release\n")
    return source, release, dmg, checksum


def stage(source, release, tag="v1.2.3"):
    return subprocess.run(
        ["bash", str(SCRIPT), tag, str(source), str(release)],
        env={**os.environ, "GITHUB_REPOSITORY": "owner/repo"},
        capture_output=True, text=True,
    )


def test_stage_release(staging):
    source, release, dmg, checksum = staging
    result = stage(source, release)
    assert result.returncode == 0, result.stderr
    assert not dmg.exists()
    output = release / "TranslateSub-macos-arm64.dmg"
    assert output.read_bytes() == b"fixture disk image"
    assert (release / "TranslateSub-macos-arm64.sha256").read_text() == (
        f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}\n"
    )
    notes = (release / "release-notes.md").read_text()
    assert "https://github.com/owner/repo/releases/download/v1.2.3/TranslateSub-macos-arm64.dmg" in notes
    assert "https://support.apple.com/102445" in notes
    assert "shasum -a 256 -c TranslateSub-macos-arm64.sha256" in notes


@pytest.mark.parametrize("tag", ["v01.2.3", "v1.2.03", "v1.2.3-rc1", "v1.2.3;echo bad", "1.2.3"])
def test_stage_rejects_invalid_tag(staging, tag):
    source, release, dmg, _ = staging
    assert stage(source, release, tag).returncode != 0
    assert dmg.exists()


@pytest.mark.parametrize("problem", ["missing", "empty", "link", "tampered", "wrong_name", "extra"])
def test_stage_rejects_invalid_artifacts(staging, problem):
    source, release, dmg, checksum = staging
    if problem == "missing":
        checksum.unlink()
    elif problem == "empty":
        dmg.write_bytes(b"")
    elif problem == "link":
        target = source.parent / "other"
        dmg.rename(target)
        dmg.symlink_to(target)
    elif problem == "tampered":
        dmg.write_bytes(b"altered")
    elif problem == "wrong_name":
        checksum.write_text(checksum.read_text().replace(dmg.name, "other.dmg"))
    elif problem == "extra":
        (source / ".extra").write_text("unexpected")
    assert stage(source, release).returncode != 0
    assert not (release / "TranslateSub-macos-arm64.dmg").exists()
