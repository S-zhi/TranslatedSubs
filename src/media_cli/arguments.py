import argparse
import re
from decimal import Decimal
from urllib.parse import urlsplit

from . import VERSION
from .errors import MediaError, require


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise MediaError(2, "invalid_argument", "Check command options with --help")


def seconds(value):
    if not re.fullmatch(r"\d+(?:\.\d{1,3})?", value):
        raise MediaError(2, "invalid_clip_range")
    return int(Decimal(value) * 1000)


def parse(argv):
    parser = Parser(prog="subtrans-media", allow_abbrev=False)
    parser.add_argument(
        "--version", action="version", version=f"subtrans-media {VERSION} (schema 1.0)"
    )
    subs = parser.add_subparsers(dest="stage", required=True)

    def command(name, help):
        p = subs.add_parser(name, help=help, allow_abbrev=False)
        p.add_argument("-w", "--workspace", required=True)
        for key in ("force", "json", "quiet", "offline"):
            p.add_argument("--" + key, action="store_true")
        return p

    def choice(name, values):
        p.add_argument("--" + name, choices=values.split(), default=values.split()[0])

    def number(name, default, lo, hi, cast=int):
        def bounded(s):
            value = cast(s)
            require(
                lo <= value <= hi,
                2,
                "invalid_argument",
                f"--{name} must be in [{lo}, {hi}]",
            )
            return value

        p.add_argument("--" + name, type=bounded, default=default)

    p = command("fetch", "Copy a local file or download one HTTP(S) media source")
    p.add_argument("source")
    choice("quality", "best 1080p 720p 480p 360p audio_only")
    p.add_argument("--cookies-file")
    choice("cookies-mode", "when_needed off")
    number("socket-timeout", 30, 1, 300)
    p = command("transcribe", "Generate word timestamps and original SRT")
    p.add_argument("--model")
    p.add_argument("--language", default="auto")
    choice("device", "auto cpu cuda")
    choice("compute-type", "auto int8 float16 float32")
    number("beam-size", 5, 1, 20)
    choice("segment", "rules original")
    p = command("vision", "Select stable frames and extract OCR candidates")
    choice("ocr", "auto macos rapidocr none")
    p.add_argument("--ocr-language", default="auto")
    p.add_argument("--require-ocr", action="store_true")
    number("scene-threshold", 10.0, 0, 100, float)
    number("analysis-fps", 6, 2, 12)
    number("stable-ms", 500, 250, 3000)
    number("cut-guard-ms", 250, 0, 1500)
    number("max-gap-ms", 5000, 1000, 60000)
    number("min-confidence", 0.5, 0, 1, float)
    number("frame-quality", 2, 1, 10)
    p = command("render", "Build HTML or export an explicitly confirmed video")
    choice("format", "html mp4 clip")
    p.add_argument("--bundle", default="bundle.json")
    for arg in ("output", "confirm", "font-file"):
        p.add_argument("--" + arg)
    for arg in ("start", "end"):
        p.add_argument("--" + arg, type=seconds)
    p.add_argument("--layers", choices=["both", "speech", "visual"])
    number("font-index", 0, 0, 2**31 - 1)
    number("crf", 20, 0, 51)
    a = parser.parse_args(argv)
    require(a.workspace.strip(), 2, "invalid_argument")
    if a.stage == "fetch":
        try:
            u = urlsplit(a.source)
        except ValueError:
            parser.error("")
        a.remote = u.scheme in ("http", "https")
        if a.remote:
            require(u.hostname and not u.username, 2, "invalid_argument")
        else:
            require(
                not u.scheme
                and a.quality == "best"
                and a.cookies_file is None
                and a.cookies_mode == "when_needed"
                and a.socket_timeout == 30,
                2,
                "invalid_argument",
            )
    if a.stage == "transcribe":
        require(
            re.fullmatch("[a-zA-Z-]{2,12}", a.language)
            and (a.device, a.compute_type) != ("cpu", "float16"),
            2,
            "invalid_argument",
        )
    if a.stage == "vision":
        require(
            not (a.ocr == "none" and a.require_ocr)
            and re.fullmatch("[a-zA-Z0-9,-]{2,40}", a.ocr_language),
            2,
            "invalid_argument",
        )
    if a.stage == "render":
        if a.format == "clip":
            require(
                a.start is not None and a.end is not None and a.start < a.end,
                2,
                "invalid_clip_range",
            )
        else:
            require(a.start is None and a.end is None, 2, "invalid_clip_range")
        if a.format == "html":
            require(
                a.layers is None
                and a.confirm is None
                and not any(v.split("=")[0] == "--crf" for v in argv),
                2,
                "invalid_argument",
            )
        else:
            require(
                a.confirm,
                9,
                "confirmation_required",
                "Review HTML and pass --confirm TOKEN",
            )
        a.layers = a.layers or "both"
        if a.output is None:
            a.output = {
                "html": "index.html",
                "mp4": "exports/translated.mp4",
                "clip": f"exports/clip_{a.start}_{a.end}.mp4",
            }[a.format]
    return a
