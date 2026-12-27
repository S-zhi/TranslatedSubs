#!/usr/bin/env python3
"""Prepare pinned macOS development assets for the desktop builder."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / ".ci/mac"
FF_URL = "https://github.com/Vodes/ffmpeg-mt/releases/download/v9.0.2-r1/ffmpeg-9.0.2-macos-arm64.tar.zst"
FF_HASH = "e7ed65ac085531e99e5421342bee50c9ca53b3bf10f54f5b024d7cd80ca17386"
FONT_BASE = "https://raw.githubusercontent.com/google/fonts/a85815a42757630ce188fdad368c2dfc444d4773/ofl/notosanssc/"
FONT_URL = FONT_BASE + "NotoSansSC%5Bwght%5D.ttf"
OFL_URL = FONT_BASE + "OFL.txt"
FONT_HASH = "a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da"
OFL_HASH = "1c05c68c34f9708415aada51f17e1b0092d2cea709bf4a94cd38114f9e73d7d9"


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def obtain(url: str, expected: str, cached: Path, destination: Path) -> None:
    if cached.is_symlink():
        raise ValueError(f"Symlink is not allowed: {cached}")
    if cached.is_file():
        shutil.copyfile(cached, destination)
    else:
        subprocess.run(
            ["/usr/bin/curl", "-fLsS", "--retry", "3", "--retry-all-errors",
             "--connect-timeout", "20", "--max-time", "300", "--retry-max-time", "600", "--proto", "=https",
             "--proto-redir", "=https", "-o", str(destination), url],
            check=True,
        )
    if digest(destination) != expected:
        raise ValueError(f"SHA-256 mismatch for {url}")


def write_inventory(directory: Path, kind: str, url: str, archive: Path,
                    license_name: str, roles: dict[str, str], **extra: object) -> None:
    files = [{"path": name, "role": role, "sha256": digest(directory / name)}
             for name, role in sorted(roles.items())]
    inventory = dict(schema=1, kind=kind, source_url=url, source_sha256=digest(archive),
                     license=license_name, development_only=True, files=files, **extra)
    (directory / "inventory.json").write_text(json.dumps(inventory, indent=2) + "\n")


def prepare(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name in ("ffmpeg", "fonts", "ffmpeg.archive", "fonts.archive"):
        if (output / name).exists() or (output / name).is_symlink():
            raise ValueError(f"Output already exists: {output / name}")
    with tempfile.TemporaryDirectory(prefix="desktop-assets-", dir=output) as temporary:
        stage = Path(temporary)
        ff_archive = stage / "ffmpeg.archive"
        font_archive = stage / "fonts.archive"
        ofl = stage / "OFL.txt"
        obtain(FF_URL, FF_HASH, CACHE / "vodes.tar.zst", ff_archive)
        obtain(FONT_URL, FONT_HASH, CACHE / "NotoSansSC%5Bwght%5D.ttf", font_archive)
        obtain(OFL_URL, OFL_HASH, CACHE / "OFL.txt", ofl)
        extracted = stage / "extracted"
        extracted.mkdir()
        subprocess.run(["/usr/bin/tar", "-xf", str(ff_archive.resolve()),
                        "-C", str(extracted.resolve())], check=True)
        if any(path.is_symlink() for path in extracted.rglob("*")):
            raise ValueError("Symlinks are forbidden in the FFmpeg archive")
        source = extracted / "ffmpeg-9.0.2-macos-arm64"
        ff = stage / "ffmpeg"
        (ff / "bin").mkdir(parents=True)
        roles = {}
        for binary in ("ffmpeg", "ffprobe"):
            shutil.copy2(source / "bin" / binary, ff / "bin" / binary)
            roles[f"bin/{binary}"] = binary
        shutil.copytree(source / "licenses", ff / "licenses")
        shutil.copy2(source / "build-info.json", ff / "licenses/build-info.json")
        for path in (ff / "licenses").rglob("*"):
            if path.is_file():
                roles[path.relative_to(ff).as_posix()] = "license"
        write_inventory(ff, "ffmpeg", FF_URL, ff_archive, "GPL-3.0-or-later", roles)
        fonts = stage / "fonts"
        fonts.mkdir()
        shutil.copy2(font_archive, fonts / "NotoSansSC.ttf")
        shutil.copy2(ofl, fonts / "OFL.txt")
        write_inventory(fonts, "fonts", FONT_URL, font_archive, "OFL-1.1",
                        {"NotoSansSC.ttf": "font", "OFL.txt": "license"},
                        languages=["en", "zh-CN"],
                        license_source_url=OFL_URL, license_source_sha256=OFL_HASH)
        for name in ("ffmpeg", "fonts", "ffmpeg.archive", "fonts.archive"):
            (stage / name).rename(output / name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.output)


if __name__ == "__main__":
    main()
