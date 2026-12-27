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


def test_public_download_verification(tmp_path):
    import hashlib
    import sys

    workflow = (ROOT / ".github/workflows/auto-release.yml").read_text()
    publish = job(workflow, "publish")
    verify = job(workflow, "verify-download")
    assert "needs: [prepare, publish]" in verify
    assert "if: github.event.repository.private == false" in verify
    assert "permissions: {}" in verify
    assert "dmg_sha256: ${{ steps.digest.outputs.sha256 }}" in publish
    assert "EXPECTED_SHA256: ${{ needs.publish.outputs.dmg_sha256 }}" in verify

    def shell_block(block):
        return textwrap.dedent(block.split("        run: |\n", 1)[1])

    digest_script = shell_block(step(publish, "Record verified DMG hash"))
    verify_script = shell_block(step(verify, "Verify public macOS downloads"))
    dmg = "TranslateSub-macos-arm64.dmg"
    checksum = "TranslateSub-macos-arm64.sha256"
    content = b"example disk image"
    expected = hashlib.sha256(content).hexdigest()
    release = tmp_path / "release"
    release.mkdir()
    (release / dmg).write_bytes(content)
    output = tmp_path / "output"
    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_REPOSITORY": "example/repo",
        "NEXT_TAG": "v1.2.3",
        "EXPECTED_SHA256": expected,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
    }
    subprocess.run(["bash", "-c", digest_script], cwd=tmp_path, env=env, check=True)
    assert output.read_text().strip() == f"sha256={expected}"

    # Simulate public HTTPS downloads without contacting GitHub.
    curl = tmp_path / "curl"
    curl.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, shutil, sys\n"
        "args = sys.argv[1:]\n"
        "url = args[-1]\n"
        "prefix = 'https://github.com/example/repo/releases/download/v1.2.3/'\n"
        "if not url.startswith(prefix) or os.environ.get('OFFLINE'):\n"
        "    sys.exit(22)\n"
        "name = url[len(prefix):]\n"
        "if name not in ('TranslateSub-macos-arm64.dmg', 'TranslateSub-macos-arm64.sha256'):\n"
        "    sys.exit(22)\n"
        "shutil.copyfile(pathlib.Path(os.environ['FIXTURES']) / name, args[args.index('--output') + 1])\n"
    )
    curl.chmod(0o755)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    env["FIXTURES"] = str(fixtures)
    canonical = f"{expected}  {dmg}\n"
    cases = [
        (content, canonical, False, True),
        (content, f"{expected}  wrong.dmg\n", False, False),
        (b"tampered", canonical, False, False),
        (b"tampered", f"{hashlib.sha256(b'tampered').hexdigest()}  {dmg}\n", False, False),
        (content, canonical, True, False),
    ]
    for image, hash_file, offline, success in cases:
        (fixtures / dmg).write_bytes(image)
        (fixtures / checksum).write_text(hash_file)
        case_env = {**env, "OFFLINE": "1" if offline else ""}
        summary = Path(env["GITHUB_STEP_SUMMARY"])
        summary.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-c", verify_script], env=case_env, capture_output=True
        )
        assert (result.returncode == 0) == success, result.stderr.decode()
        if success:
            assert expected in summary.read_text()
            assert str(len(content)) in summary.read_text()
        else:
            assert not summary.exists()
