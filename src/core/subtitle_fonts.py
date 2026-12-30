"""Probe the renderer itself (including a desktop bundle's Fontconfig)."""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from fontTools.ttLib import TTFont, TTLibError

from src.core.ass_utils import build_ass
from src.core.srt_utils import Subtitle
from src.core.subtitle_style import FONT_FAMILIES

_lock = threading.Lock()
_cache = {}
logger = logging.getLogger(__name__)


def _stamp(path):
    try:
        stat = Path(path).stat()
        return stat.st_size, stat.st_mtime_ns, stat.st_ino
    except OSError:
        return None


def _supports_weight(face, weight):
    if "fvar" in face:
        return any(axis.axisTag == "wght" and axis.minValue <= weight <= axis.maxValue
                   for axis in face["fvar"].axes)
    return (face["OS/2"].usWeightClass >= 600) == (weight == 700)


def _probe(binary, family):
    sample = "中文测试，你好！English 0123456789."
    ass = build_ass([Subtitle(1, 0, 1, sample + "\n" + sample)]).replace(",Sans,", f",{family},")
    with tempfile.TemporaryDirectory() as root:
        Path(root, "probe.ass").write_text(ass, encoding="utf-8")
        result = subprocess.run([
            binary, "-nostdin", "-loglevel", "verbose", "-f", "lavfi", "-i",
            "color=s=640x360", "-vf", "subtitles=probe.ass", "-frames:v", "1",
            "-pix_fmt", "yuv420p", "-f", "rawvideo", "-",
        ], cwd=root, capture_output=True, timeout=5)
    log = result.stderr.decode(errors="replace")
    if result.returncode or "Glyph " in log or "failed to find" in log:
        return ()
    # Check ink in each line independently, as well as libass's actual face.
    if not all(max(result.stdout[y*640:(y+13)*640], default=0) > 100 for y in (311, 330)):
        return ()
    files = []
    for weight in (400, 700):
        match = re.search(rf"fontselect: \({family}, {weight}, 0\) -> (.+), (\d+), (.+)", log)
        if not match or not match[3].lower().startswith(family.replace(" ", "").lower()):
            return ()
        if not Path(match[1]).is_file():
            return ()
        # FreeType encodes the named variation in the high bits of face_index.
        # fontTools opens the collection face. FontFace selects the wght axis.
        path, index = match[1], int(match[2]) & 0xffff
        with TTFont(path, fontNumber=index, lazy=True) as face:
            names = face["name"]
            if (names.getBestFamilyName() != family
                    or "Open Font License" not in (names.getDebugName(13) or "")
                    or not _supports_weight(face, weight)):
                return ()
            coverage = frozenset(face.getBestCmap())
            if not all(ord(c) in coverage for c in sample):
                return ()
        files.append((path, index, coverage))
    return tuple(files)


def available_fonts(binary=None):
    if binary is None:
        from src.config import settings
        binary = settings.ffmpeg_bin
    binary = shutil.which(binary)
    if not binary:
        return {}
    conf = os.getenv("FONTCONFIG_FILE", "/etc/fonts/fonts.conf")
    key = binary, _stamp(binary), conf, _stamp(conf), os.getenv("FONTCONFIG_PATH")
    with _lock:
        now = time.monotonic()
        if _cache.get("key") == key and now < _cache["expires"] and all(
            _stamp(file) == stamp for file, stamp in _cache["files"].items()
        ):
            return _cache["fonts"].copy()
        files, fonts, faces = {}, {}, {}
        for ident, family in FONT_FAMILIES.items():
            try:
                paths = _probe(binary, family)
            except (OSError, subprocess.SubprocessError, TTLibError, KeyError, ValueError):
                continue
            if paths:
                faces[ident] = paths
                stamps = {p: _stamp(p) for p, _, _ in paths}
                files.update(stamps)
                fonts[ident] = hashlib.sha256(repr((key, stamps)).encode()).hexdigest()
        _cache.update(key=key, expires=now+60, files=files, fonts=fonts, faces=faces)
        return fonts


def check_font(chosen):
    if chosen["kind"] == "custom" and chosen["style"]["fontId"] not in available_fonts():
        raise ValueError("字幕字体不可用")


def font_status(chosen, fonts):
    wanted = chosen.get("style", {}).get("fontId")
    fallback = next(iter(fonts), None)
    warnings = [] if fonts else ["no_fonts"]
    if wanted and wanted not in fonts:
        warnings.append("font_unavailable")
    return dict(fallbackFontId=fallback, resolvedFontId=wanted if wanted in fonts else fallback,
                warnings=warnings)


def preview_face(font_id, bold):
    fonts = available_fonts()
    with _lock:
        if font_id not in fonts or fonts != _cache.get("fonts"):
            raise KeyError(font_id)
        path, index, _ = _cache["faces"][font_id][int(bold)]
        if _stamp(path) != _cache["files"][path]:
            raise KeyError(font_id)
        # A TTC may contain many unrelated faces. Export only the tested SC face.
        data = io.BytesIO()
        with TTFont(path, fontNumber=index, lazy=True, recalcTimestamp=False) as face:
            face.save(data, reorderTables=False)
        return data.getvalue()


def glyph_coverage(fonts, wanted):
    with _lock:
        if fonts != _cache.get("fonts"):
            raise ValueError("字幕字体不可用")
        keys = dict.fromkeys([wanted, *fonts])
        return {FONT_FAMILIES[key]: _cache["faces"][key][0][2] & _cache["faces"][key][1][2]
                for key in keys}


def _face(cluster, coverage):
    import unicodedata

    required = {ord(c) for c in cluster if not c.isspace()
                and unicodedata.category(c) != "Cf" and c not in "\ufe0e\ufe0f"}
    for family, codes in coverage.items():
        if required <= codes:
            return family
    raise ValueError(f"字幕字体缺少字形 U+{ord(cluster[0]):04X}")


def check_glyphs(subs, coverage):
    import regex

    for sub in subs:
        for cluster in regex.findall(r"\X", sub.text):
            _face(cluster, coverage)


def apply_fallback(lines, coverage, escape):
    import regex

    parts = []
    default = current = next(iter(coverage))
    for cluster in regex.findall(r"\X", "\n".join(lines)):
        family = _face(cluster, coverage)
        if family != current:
            parts.append(r"{\fn" + family + "}")
            current = family
        parts.append(escape(cluster))
    if current != default:
        parts.append(r"{\fn" + default + "}")
    return "".join(parts)
