from base64 import b64encode
from pathlib import Path

from ..errors import MediaError
from ..fingerprints import encode
from .layout import plan


def base64_file(path):
    return b64encode(path.read_bytes()).decode("ascii")


def compile_html(a, path):
    frames = []
    for frame in a.data["frames"]:
        frames.append(
            dict(
                time=frame["time_ms"],
                title=frame["title"],
                image="data:image/jpeg;base64," + base64_file(a.root / frame["path"]),
                items=plan(a, frame),
            )
        )
    speech = [e for e in a.data["elements"] if e["type"] == "speech"]
    data = dict(
        duration=a.data["video"]["duration_ms"],
        title=a.data["video"]["title"],
        frames=frames,
        speech=speech,
        notes=a.data["review"]["notes"],
    )
    payload = (
        encode(data)
        .decode()
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    font = ""
    if a.font_file:
        font = (
            "@font-face{font-family:Review;src:url(data:font/ttf;base64,"
            + base64_file(Path(a.font_file))
            + ")}"
        )
    html = a.template.replace("/*FONT*/", font).replace("/*DATA*/", payload)
    if not frames and not speech:
        raise MediaError(10, "html_render_failed", "Supply frames or speech")
    path.write_text(html, encoding="utf8")
