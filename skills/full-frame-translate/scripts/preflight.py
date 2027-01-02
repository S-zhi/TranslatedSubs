"""Check the local runtime without downloading models or transmitting content."""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent


def provider_settings():
    protocol, endpoint, model, key = [
        os.getenv("FFT_" + k, "").strip()
        for k in ("PROTOCOL", "ENDPOINT", "MODEL", "API_KEY")
    ]
    url = urlsplit(endpoint)
    if not (
        protocol in ("openai", "anthropic")
        and model
        and key
        and url.scheme == "https"
        and url.hostname
        and not (url.username or url.password or url.query or url.fragment)
    ):
        raise ValueError(
            "Set FFT_PROTOCOL, FFT_ENDPOINT (HTTPS), FFT_MODEL and FFT_API_KEY for an approved vision provider."
        )
    return protocol, endpoint, model, key


def output(*cmd):
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=20
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError(
            "Check FFmpeg/FFprobe and install TranslatedSubs #609 in this Python environment (python -m src.media_cli --help)."
        ) from None


def preflight(native=False, provider=False, model=None):
    python = [sys.executable]
    if sys.flags.no_site:
        python.append("-S")
    version = output(*python, "-m", "src.media_cli", "--version").strip()
    if "schema 1.0)" not in version or not (ROOT / "references/workflow.md").is_file():
        raise ValueError("Install #609 schema 1.0 and copy the full skill directory.")
    output(*python, "-m", "src.media_cli", "--help")
    if provider:
        provider_settings()
    elif not native:
        raise ValueError(
            "Cannot review full images. Use an image-capable Agent (--native-vision) or configure an approved multimodal provider. Keep upstream files and stop before publication."
        )
    output("ffprobe", "-version")
    output("ffmpeg", "-version")
    filters = output("ffmpeg", "-hide_banner", "-filters").split()
    encoders = output("ffmpeg", "-hide_banner", "-encoders").split()
    if "scdet" not in filters:
        raise ValueError("Install FFmpeg with scdet.")
    if model:
        if not all(
            (model / name).is_file()
            for name in ("model.bin", "config.json", "tokenizer.json")
        ):
            raise ValueError("Supply a complete local faster-whisper model directory.")
        output(*python, "-c", "import faster_whisper")
    return dict(
        cli=version,
        vision="provider_pending" if provider else "native",
        model_checked=bool(model),
        modules={
            name: importlib.util.find_spec(name) is not None
            for name in (
                "faster_whisper",
                "rapidocr_onnxruntime",
                "Vision",
                "Quartz",
                "PIL",
            )
        },
        missing_export_tools=sorted(
            ({"libx264", "aac"} - set(encoders))
            | ({"overlay", "trim", "atrim"} - set(filters))
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--native-vision", action="store_true")
    mode.add_argument("--provider", action="store_true")
    parser.add_argument("--model", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(preflight(args.native_vision, args.provider, args.model)))
    except ValueError as error:
        sys.exit(str(error))
