"""Contracts for the automated desktop release workflows."""

import os
from pathlib import Path
import re
import subprocess
import textwrap

ROOT = Path(__file__).resolve().parents[1]


def job(workflow, name):
    """Read a top-level job from these consistently indented workflow files."""
    match = re.search(
        rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)",
        workflow,
        re.MULTILINE | re.DOTALL,
    )
    assert match, f"Missing job {name}"
    return match.group(1)


def step(job_text, name):
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |\Z)",
        job_text,
        re.MULTILINE | re.DOTALL,
    )
    assert match, f"Missing step {name}"
    return match.group(1)


def test_automated_release_dependencies():
    workflow = (ROOT / ".github/workflows/auto-release.yml").read_text()
    prepare = job(workflow, "prepare")
    macos = job(workflow, "macos")
    publish = job(workflow, "publish")

    assert "id: gate" in prepare
    for output in ("should_release", "next_tag"):
        assert f"steps.gate.outputs.{output}" in prepare
    assert "needs: prepare" in macos
    assert "if: needs.prepare.outputs.should_release == 'true'" in macos
    assert "uses: ./.github/workflows/macos-desktop.yml" in macos
    assert "release_tag: ${{ needs.prepare.outputs.next_tag }}" in macos
    assert "secrets" not in macos
    # The default success() condition requires both dependencies to succeed.
    assert "needs: [prepare, macos]" in publish
    assert not re.search(r"^    if:", publish, re.MULTILINE)
    assert "persist-credentials: false" in publish
    assert "ref: ${{ github.sha }}" in publish
    for artifact in ("release-files", "macos-arm64-dev"):
        assert f"name: {artifact}" in publish


def test_macos_build_defaults_and_signing():
    workflow = (ROOT / ".github/workflows/macos-desktop.yml").read_text()
    build = job(workflow, "build")
    development = step(build, "Build development app and DMG")
    signed = step(build, "Build signed and notarized release")

    assert "workflow_call:" in workflow
    assert "DESKTOP_MODE: ${{ inputs.mode || 'dev' }}" in build
    assert "DESKTOP_RELEASE_TAG: ${{ inputs.release_tag }}" in development
    assert "inputs.mode == 'release' && github.event_name == 'workflow_dispatch'" in signed
    assert "secrets.DESKTOP_" in signed


def test_publish_command_assets(tmp_path):
    workflow = (ROOT / ".github/workflows/auto-release.yml").read_text()
    publish = job(workflow, "publish")
    command_step = step(publish, "Publish GitHub release")
    command = textwrap.dedent(command_step.split("        run: |\n", 1)[1])
    fake_gh = tmp_path / "gh"
    fake_gh.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$CAPTURE"\n')
    fake_gh.chmod(0o755)
    capture = tmp_path / "args"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "CAPTURE": str(capture),
        "NEXT_TAG": "v1.2.3",
        "TARGET_SHA": "abc123",
        "GITHUB_REPOSITORY": "example/repo",
    }
    subprocess.run(["bash", "-eu", "-c", command], env=env, check=True)
    args = capture.read_text().splitlines()
    assert args[:3] == ["release", "create", "v1.2.3"]
    assert set(args[3:6]) == {
        "release/install.sh",
        "release/TranslateSub-macos-arm64.dmg",
        "release/TranslateSub-macos-arm64.sha256",
    }
    assert args[args.index("--notes-file") + 1] == "release/release-notes.md"
    assert args[args.index("--target") + 1] == "abc123"
    assert "--clobber" not in args
