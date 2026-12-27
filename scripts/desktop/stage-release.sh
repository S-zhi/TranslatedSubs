#!/usr/bin/env bash
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

[[ $# == 3 ]] || fail "Usage: stage-release.sh TAG SOURCE_DIR RELEASE_DIR"
tag=$1
source_dir=$2
release_dir=$3
[[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail "Invalid release tag"
[[ ${GITHUB_REPOSITORY:-} =~ ^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$ ]] || fail "Invalid GITHUB_REPOSITORY"
[[ -d $source_dir && ! -L $source_dir && -d $release_dir && ! -L $release_dir ]] || fail "Invalid release directories"

base="TranslateSub-${tag#v}-macos-arm64-dev"
dmg="$base.dmg"
checksum="$base.sha256"
shopt -s nullglob dotglob
entries=("$source_dir"/*)
[[ ${#entries[@]} == 2 ]] || fail "Expected exactly one DMG and checksum"
for file in "$source_dir/$dmg" "$source_dir/$checksum" "$release_dir/install.sh" "$release_dir/release-notes.md"; do
    [[ -f $file && ! -L $file && -s $file ]] || fail "Missing or invalid file: $file"
done
expected=$(cd "$source_dir" && shasum -a 256 "$dmg")
actual=$(cat "$source_dir/$checksum")
[[ $actual == "$expected" ]] || fail "Checksum or filename mismatch"
for file in "$release_dir/TranslateSub-macos-arm64.dmg" "$release_dir/TranslateSub-macos-arm64.sha256"; do
    [[ ! -e $file && ! -L $file ]] || fail "Release output already exists: $file"
done

mv "$source_dir/$dmg" "$release_dir/TranslateSub-macos-arm64.dmg"
(cd "$release_dir" && shasum -a 256 TranslateSub-macos-arm64.dmg > TranslateSub-macos-arm64.sha256)
cat >> "$release_dir/release-notes.md" <<NOTES

## macOS Apple Silicon

Built for macOS 14 on Apple Silicon. The app uses an ad-hoc signature and has not been signed with a Developer ID or notarized.

[Download DMG](https://github.com/${GITHUB_REPOSITORY}/releases/download/${tag}/TranslateSub-macos-arm64.dmg) · [SHA-256 checksum](https://github.com/${GITHUB_REPOSITORY}/releases/download/${tag}/TranslateSub-macos-arm64.sha256)

Verify the download in the directory containing both files

\`\`\`sh
shasum -a 256 -c TranslateSub-macos-arm64.sha256
\`\`\`

Only proceed if you trust the source and have verified the download. See [Apple's guidance on opening apps](https://support.apple.com/102445) for Gatekeeper information.

[Corresponding FFmpeg/FFprobe source](https://github.com/Vodes/ffmpeg-mt/releases/download/v9.0.2-r1/ffmpeg-9.0.2-corresponding-source.tar.zst)
NOTES
