# macOS arm64 packaging

## Build and verify a local development DMG

Run these commands at the repository root on Apple Silicon with Swift 6,
macOS command-line tools and uv. The deployment target is macOS 14.0.
Compatibility on a clean Mac still requires separate testing.

```sh
uv sync --locked --python 3.12 --group desktop-build --extra local-translation
bash scripts/desktop/build.sh
```

The default output is `dist/desktop`. Pass an empty directory as the only argument
to build another copy. The script prepares pinned development inputs, builds an
ad-hoc signed app and DMG, and runs `scripts/desktop/verify_dmg.py` on the image.
To repeat just the installation check, run the following command.

```sh
.venv/bin/python scripts/desktop/verify_dmg.py dist/desktop/*-dev.dmg
```

The verifier mounts the DMG read-only, checks the Applications link, copies the
app to a path containing a space and unmounts the image. It checks the signature
and direct linkage to SwiftUI, AppKit and AVKit. It rejects WebKit and bundled
workbench files. The bundled media tools render and probe bilingual subtitles.
With an isolated home and system PATH, the verifier starts the bundled backend
and checks session authentication, task listing, version and graceful shutdown.
It also checks that `/` and `/config.js` return 404. Model requests use an
unavailable loopback endpoint. No model weights are required.

[`prepare_dev_assets.py`](../../scripts/desktop/prepare_dev_assets.py) pins
[FFmpeg and FFprobe 9.0.2](https://github.com/Vodes/ffmpeg-mt/releases/tag/v9.0.2-r1)
and [Noto Sans SC with its OFL notice](https://github.com/google/fonts/tree/a85815a42757630ce188fdad368c2dfc444d4773/ofl/notosanssc).
It uses system curl for HTTPS downloads and system tar for Zstandard extraction.
Each download is checked against a fixed SHA-256 before use. The app includes
the upstream license notices and build information. Both inventories carry
`development_only: true` and are rejected in release mode.

## Supply reviewed distribution assets

Supply two extracted, redistributable upstream distributions plus their original
source archives. Each extracted directory has an `inventory.json` sidecar. The
sidecar is created **outside** the archive (it cannot hash itself). It records:

```json
{
  "schema": 1,
  "kind": "ffmpeg",
  "source_url": "ACTUAL_HTTPS_ARCHIVE_URL",
  "source_sha256": "ACTUAL_64_CHARACTER_LOWERCASE_SHA256",
  "license": "ACTUAL_LICENSE_IDENTIFIER",
  "files": [
    {"path": "bin/ffmpeg", "role": "ffmpeg", "sha256": "ACTUAL_FILE_SHA256"},
    {"path": "bin/ffprobe", "role": "ffprobe", "sha256": "ACTUAL_FILE_SHA256"},
    {"path": "licenses/COPYING", "role": "license", "sha256": "ACTUAL_FILE_SHA256"}
  ]
}
```

FFmpeg needs arm64, libass `subtitles`, and the exact configure argument
`--enable-libfontconfig` (not `--enable-fontconfig`). Include every
non-system dylib explicitly as `role: library` below `lib/`, already relocated
with `@loader_path` / `@rpath`; include the actual distribution's license notices
and corresponding-source obligations. The builder never harvests Homebrew or
arbitrary host libraries. Explicit `--dev-ffmpeg` and `--dev-ffprobe` paths are
allowed only for a development build, and must still pass dependency auditing.

The font inventory uses `kind: fonts`, `languages: ["en", "zh-CN"]`, one or more
`.otf`, `.ttf`, or `.ttc` files with `role: font`, and actual license files with
`role: license`. Suggested upstream to evaluate is
[Noto CJK](https://github.com/notofonts/noto-cjk), which supplies Simplified Chinese
fonts and OFL notices. No unverified font binary, invented source hash, or host
system font is checked into this repository. Font coverage declarations and
source licensing must be reviewed; real CJK rendering is a release acceptance
gate. The runtime hook points libass/fontconfig to bundled `Resources/fonts`,
with cache outside the app. It does not write user configuration.

`source-inventory.json` includes FFmpeg/fonts provenance and installed Python
distribution license metadata (UNKNOWN means review is still needed). The locked
Python resolution and project license are included too. PyInstaller collects
dependency metadata/license assets, torch native libraries, Transformers Marian
conversion assets, CTranslate2, SentencePiece, Sacremoses, and Whisper. The
inventory is evidence for a license review, not an assertion of legal clearance.

## Build with custom assets

```sh
.venv/bin/python scripts/desktop/build.py --mode dev \
  --ffmpeg-dir /absolute/verified-ffmpeg --ffmpeg-archive /absolute/ffmpeg-source.zip \
  --font-dir /absolute/verified-fonts --font-archive /absolute/fonts-source.zip \
  --output dist/desktop-candidate
```

Use a fresh output directory. SwiftPM builds in a private scratch directory.
The native builder removes Xcode toolchain Swift search paths from its own
output and checks system linkage. An optional `--native-executable` must already
be relocatable. The bundle audit also checks the frozen backend and media tools.

Resource layout:

```text
TranslateSub.app/Contents/
  Info.plist
  MacOS/TranslateSub
  Resources/
    AppIcon.icns
    StudioCover.jpg
    backend/translatedsubs-backend
    backend/_internal/<Python, torch, libraries and metadata>
    bin/ffmpeg
    bin/ffprobe
    lib/<explicitly inventoried FFmpeg dylibs, if any>
    fonts/<licensed CJK font files, notices and fonts.conf>
    source-inventory.json
    dependency-audit.json
    python-dependencies.lock
```

The app icon and artwork come from `desktop/macos/Art`. To regenerate the
icon after changing the design, run `swift desktop/macos/Art/GenerateIcon.swift`
on macOS. The builder uses the checked-in artwork and icon directly.

The backend retains `--session-file ABSOLUTE_PATH` and requires the native
launcher's session environment. The native SwiftUI executable must not link WebKit.
The desktop build excludes the web workbench. The CLI is not the server `src.cli` entrypoint.
The frozen entry also has a packaging-only `--packaging-self-test`: it loads
torch/Whisper/Marian/converter native dependencies, performs a tiny CPU tensor
operation and rejects bundled web assets, without downloading any models. Every build
runs it with offline model settings after signing. No runtime CLI changes are
required in `src.desktop`.

## Signed release and manual CI

Add `--mode release`, `--identity 'Developer ID Application: …'`,
`--notary-profile PROFILE`, `--release-notes FILE`, `--update-url ACTUAL_HTTPS_URL`,
and `--download-url ACTUAL_HTTPS_DMG_URL`. The existing keychain profile must be
usable. Release forbids development FFmpeg paths. There is no ad-hoc fallback.

The pipeline audits each Mach-O with `lipo`/`otool`, rejects unresolved external
dependencies, higher deployment targets and escaping symlinks, signs nested code inside-out with hardened
runtime (without `codesign --deep` signing or disabled library validation), then
verifies the app. Release submits the app ZIP to Apple, requires `Accepted`,
staples/validates the app, creates/signs/submits/staples/validates the DMG, checks
Gatekeeper and `hdiutil verify`, and only then writes the release manifest. Thus
the manifest SHA-256 describes the final stapled DMG. Development builds are
explicitly ad-hoc and generate no public update manifest.

`macos-desktop.yml` accepts manual dispatch and reusable workflow calls on an arm64
[`macos-15` runner](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).
The official [runner image label table](https://github.com/actions/runner-images#available-images)
lists `macos-15` for ARM64 and `macos-15-intel` for Intel; `macos-15-arm64`
is an image name, not a listed workflow label. The workflow retains `macos-15`
and checks the host architecture before dependency installation.
Leave `assets_json` empty in dev mode to use the pinned inputs. Release mode
requires an explicit JSON object with `ffmpeg` and `fonts` entries, each
containing `url`, `sha256`, and the full `inventory` object above. The archive
layout must match inventory paths directly, with no top-level wrapper directory.
For custom inputs, CI downloads the specified archives, verifies hashes before extraction,
rejects unsafe members, and rechecks file hashes. It never downloads models.

Development dispatches need no signing secrets. Release dispatches require all
`DESKTOP_CERTIFICATE_BASE64`, `DESKTOP_CERTIFICATE_PASSWORD`,
`DESKTOP_SIGNING_IDENTITY`, `DESKTOP_APPLE_ID`, `DESKTOP_APPLE_PASSWORD` (an
app-specific password), and `DESKTOP_TEAM_ID` secrets, plus real update/download
URLs and notes. Credentials are imported into a temporary runner keychain and
removed on exit. No Developer ID signing or notarization/upload has been performed
for this candidate; PyInstaller's local ad-hoc signing is not release signing.
Manual release mode submits the signed build to Apple for notarization.
Manual builds upload artifacts to their workflow run without publishing a GitHub Release.

## Automated community previews

After the patch release gate and tests pass, `auto-release.yml` calls the
read-only macOS workflow with the next tag. The dev build uses
`DESKTOP_RELEASE_TAG=vX.Y.Z` to set the bundle version to `X.Y.Z`.
Local builds default to the project version. Leave this variable unset when
running tests or building outside an automated release.

The publish job checks the versioned DMG against its checksum with
[`stage-release.sh`](../../scripts/desktop/stage-release.sh) and prepares
`TranslateSub-macos-arm64.dmg` and `TranslateSub-macos-arm64.sha256`.
Both files accompany `install.sh` on the same GitHub Release. The release
notes identify the unnotarized preview and link to the corresponding
[FFmpeg and FFprobe sources](https://github.com/Vodes/ffmpeg-mt/releases/download/v9.0.2-r1/ffmpeg-9.0.2-corresponding-source.tar.zst).
When updating the pinned FFmpeg build, update this link in the staging script
and documentation as well. A failed macOS build or mismatched checksum stops publication.

## Release checks

CI runs the same DMG installation check before uploading workflow artifacts.
The [release checklist](../../docs/macos-desktop-release.md) covers remaining
requirements including distribution review, clean-device installation, model
conversion, real media processing, Gatekeeper and the update channel. Local
ad-hoc builds do not establish any of those results.
