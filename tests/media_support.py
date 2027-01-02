import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.media_cli.__main__ import main
from src.media_cli.contracts import read
from src.media_cli.fingerprints import sha

FIX = Path(__file__).parent / "fixtures/media_cli"


def call(capsys, root, stage, *args, code=0):
    capsys.readouterr()
    actual = main([stage, "-w", str(root), "--offline", "--json", *map(str, args)])
    output = capsys.readouterr()
    data = json.loads(output.out)
    assert actual == code, (output, data)
    assert data["ok"] == (not code)
    return data


def generate(path, source="color=red:size=320x180:rate=12:duration=2", audio=False):
    if not all(shutil.which(s) for s in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg required")
    args = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source]
    if "select=" in source:
        args += ["-vsync", "vfr"]
    if audio:
        args += ["-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=2", "-c:a", "aac"]
    subprocess.run([*args, "-c:v", "mpeg4", "-pix_fmt", "yuv420p", path], check=True)
    return path


def example(root):
    bundle = read(FIX / "render/bundle.example.json")
    m = read(root / "media.json")
    for key in bundle["video"]:
        if key != "title":
            bundle["video"][key] = m[key]
    for name in ("transcript", "vision_candidates"):
        bundle["inputs"][name + "_sha256"] = sha(root / (name + ".json"))
    f = read(root / "vision_candidates.json")["frames"][0]
    for k in ("path", "id", "scene_id", "time_ms", "sha256"):
        bundle["frames"][0][k] = f[k]
    return bundle


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "src.media_cli", *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )
