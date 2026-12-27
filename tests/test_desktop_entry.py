"""Exercise desktop entry points without building or downloading assets."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path):
    scripts = tmp_path / "scripts/desktop"
    scripts.mkdir(parents=True)
    for name in ("build.sh", "ci-build.sh"):
        shutil.copy2(ROOT / "scripts/desktop" / name, scripts / name)
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("""#!/bin/bash
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$1" in
  *prepare_dev_assets.py)
    [[ ! -e "$2" ]] || exit 3
    mkdir -p "$2/ffmpeg" "$2/fonts"
    touch "$2/ffmpeg.archive" "$2/fonts.archive"
    ;;
  *build.py)
    while [[ $# -gt 0 ]]; do
      if [[ "$1" == --output ]]; then
        mkdir -p "$2"
        touch "$2/Example.dmg"
        break
      fi
      shift
    done
    ;;
  *verify_dmg.py) [[ -f "$2" ]] ;;
esac
""")
    python.chmod(0o755)
    return tmp_path


def run_entry(repo, *args, **extra_env):
    env = os.environ.copy()
    env.update(CALL_LOG=str(repo / "calls"), TMPDIR=str(repo), **extra_env)
    return subprocess.run(
        ["bash", str(repo / "scripts/desktop/build.sh"), *map(str, args)],
        cwd=repo, env=env, capture_output=True, text=True,
    )


def test_local_dev_build_and_verify(repo):
    result = run_entry(repo, "output")
    assert result.returncode == 0, result.stderr
    calls = (repo / "calls").read_text().splitlines()
    assert len(calls) == 3
    assert "prepare_dev_assets.py" in calls[0]
    assert "build.py --mode dev" in calls[1]
    for flag in ("--ffmpeg-dir", "--ffmpeg-archive", "--font-dir", "--font-archive", "--output"):
        assert flag in calls[1]
    assert "verify_dmg.py" in calls[2]
    assert (repo / "output/Example.dmg").exists()
    assert not list(repo.glob("translatesub-desktop.*"))


def test_default_output_and_no_overwrite(repo):
    assert run_entry(repo).returncode == 0
    assert (repo / "dist/desktop/Example.dmg").exists()
    (repo / "calls").unlink()
    assert run_entry(repo).returncode != 0
    assert not (repo / "calls").exists()


@pytest.mark.parametrize("args", [("--mode", "release"), ("--release",), ("a", "b")])
def test_local_entry_rejects_other_arguments(repo, args):
    assert run_entry(repo, *args).returncode == 2
    assert not (repo / "calls").exists()


def test_workflow_keeps_signing_secrets_out_of_dev_step():
    workflow = (ROOT / ".github/workflows/macos-desktop.yml").read_text()
    dev = workflow.split("- name: Build development app and DMG", 1)[1].split(
        "- name: Build signed and notarized release", 1
    )[0]
    assert "inputs.mode == 'dev'" in dev
    assert "secrets." not in dev
    assert "uv sync --frozen" in workflow
    assert "workflow_dispatch:" in workflow
    assert "required: false" in workflow.split("assets_json:", 1)[1].split("update_url:", 1)[0]


def test_failed_preparation_cleans_temporary_assets(repo):
    python = repo / ".venv/bin/python"
    python.write_text("""#!/bin/bash
mkdir -p "$2"
touch "$2/partial"
exit 1
""")
    assert run_entry(repo).returncode != 0
    assert not list(repo.glob("translatesub-desktop.*"))


def test_ci_dev_without_assets_uses_local_entry(repo):
    env = os.environ.copy()
    env.update(
        DESKTOP_MODE="dev", DESKTOP_ASSETS_JSON="", RUNNER_TEMP=str(repo),
        CALL_LOG=str(repo / "calls"), TMPDIR=str(repo),
    )
    result = subprocess.run(
        ["bash", "scripts/desktop/ci-build.sh"], cwd=repo, env=env,
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "prepare_dev_assets.py" in (repo / "calls").read_text()


def test_ci_release_requires_explicit_assets(repo):
    env = os.environ.copy()
    env.update(DESKTOP_MODE="release", DESKTOP_ASSETS_JSON="", RUNNER_TEMP=str(repo))
    result = subprocess.run(
        ["bash", "scripts/desktop/ci-build.sh"], cwd=repo, env=env,
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "assets" in result.stderr.lower()
