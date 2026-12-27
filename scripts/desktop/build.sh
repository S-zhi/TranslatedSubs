#!/bin/bash
set -euo pipefail

# Local development builds only. Dependencies must already be installed.
if [[ $# -gt 1 || ( $# -eq 1 && "$1" == -* ) ]]; then
  echo "Usage: bash scripts/desktop/build.sh [output-directory]" >&2
  exit 2
fi
root="$(cd "$(dirname "$0")/../.." && pwd)"
python="$root/.venv/bin/python"
output="${1:-$root/dist/desktop}"
if [[ ! -x "$python" ]]; then
  echo "Missing repository .venv/bin/python; install project dependencies first." >&2
  exit 1
fi
# Resolve relative output before changing directory.
case "$output" in
  /*) ;;
  *) output="$PWD/$output" ;;
esac
mkdir -p "$output"
shopt -s nullglob
for entry in "$output"/* "$output"/.[!.]* "$output"/..?*; do
  if [[ -e "$entry" || -L "$entry" ]]; then
    echo "Output must be empty; choose a fresh output directory." >&2
    exit 1
  fi
done
temporary="$(mktemp -d "${TMPDIR:-/tmp}/translatesub-desktop.XXXXXX")"
trap 'rm -rf "$temporary"' EXIT
trap 'exit 1' HUP INT TERM
cd "$root"
assets="$temporary/assets"
"$python" scripts/desktop/prepare_dev_assets.py "$assets"
"$python" scripts/desktop/build.py --mode dev \
  --ffmpeg-dir "$assets/ffmpeg" --ffmpeg-archive "$assets/ffmpeg.archive" \
  --font-dir "$assets/fonts" --font-archive "$assets/fonts.archive" \
  --output "$output"
dmgs=("$output"/*.dmg)
if [[ ! -f "${dmgs[0]:-}" || -n "${dmgs[1]:-}" ]]; then
  echo "Expected exactly one generated DMG." >&2
  exit 1
fi
"$python" scripts/desktop/verify_dmg.py "${dmgs[0]}"
