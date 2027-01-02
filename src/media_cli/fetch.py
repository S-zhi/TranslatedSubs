import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .errors import MediaError, require
from .fingerprints import digest, encode, installed, sha


def run(args, code="media_invalid", number=6, **kwargs):
    if args[0] == "ffmpeg" and "-i" in args:
        i = args.index("-i")
        args = [*args[:i], "-protocol_whitelist", "file,pipe", *args[i:]]
    try:
        return subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            check=True,
            **kwargs,
        ).stdout
    except FileNotFoundError:
        raise MediaError(4, args[0] + "_missing") from None
    except subprocess.CalledProcessError:
        raise MediaError(number, code) from None


def probe(path):
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ]
        )
    )
    fmt = data["format"]
    require(
        fmt.get("format_name") not in ("hls", "concat", "dash", "image2"),
        6,
        "media_invalid",
    )
    video = next(
        (
            s
            for s in data["streams"]
            if s["codec_type"] == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    require(video or audio, 6, "media_invalid")
    duration = round(float(fmt.get("duration", 0)) * 1000)
    require(duration > 0, 6, "media_invalid")
    rotation = 0
    width = height = None
    if video:
        rotation = (
            int(
                next(
                    (
                        s["rotation"]
                        for s in video.get("side_data_list", [])
                        if "rotation" in s
                    ),
                    video.get("tags", {}).get("rotate", 0),
                )
            )
            % 360
        )
        width, height = video["width"], video["height"]
        require(width and height, 6, "media_invalid")
        if rotation in (90, 270):
            width, height = height, width
    ext = fmt["format_name"].split(",")[0]
    if ext == "mov":
        ext = "mp4" if video else "m4a"
    if ext == "matroska":
        ext = "mkv"
    require(ext.isalnum(), 6, "media_invalid")
    start = float(fmt.get("start_time", 0))
    return dict(
        schema_version="1.0",
        kind="video" if video else "audio",
        duration_ms=duration,
        width=width,
        height=height,
        has_audio=bool(audio),
        has_video=bool(video),
        rotation=rotation,
        start_ms=round(start * 1000),
        audio_offset_ms=round((float(audio.get("start_time", start)) - start) * 1000)
        if audio
        else 0,
        path="media/source." + ext,
    )


def download(a, tmp):
    from ._shared import download_policy as policy

    try:
        from yt_dlp import YoutubeDL
    except ImportError:
        raise MediaError(4, "yt_dlp_missing") from None
    quality = a.quality
    selector = {"best": "bv*+ba/b", "audio_only": "ba/b"}.get(
        quality, f"bv*[height<={quality[:-1]}]+ba/b[height<={quality[:-1]}]"
    )

    def reject(info, *, incomplete=False):
        if info.get("is_live") or info.get("_type") in ("playlist", "multi_video"):
            return "Single recording required"

    opts = dict(
        outtmpl=str(tmp / "download.%(ext)s"),
        format=selector,
        noplaylist=True,
        playlistend=1,
        quiet=True,
        noprogress=True,
        logger=policy.SafeLogger(),
        socket_timeout=a.socket_timeout,
        match_filter=reject,
        cachedir=False,
    )
    try:
        with policy.pin_cookie(a.cookies_file, a.cookies_mode) as stream:
            info = policy.extract(
                YoutubeDL,
                opts,
                a.source,
                download=True,
                source=stream,
                mode=a.cookies_mode,
                resume_dir=tmp,
            )
    except policy.CookieFileError:
        raise MediaError(5, "credential_invalid") from None
    except Exception as exc:
        code = policy.failure_code(exc) or "download_failed"
        raise MediaError(
            5, "authentication_required" if code == "download_login_required" else code
        ) from None
    require(info and not reject(info) and "entries" not in info, 6, "media_invalid")
    paths = list(tmp.glob("download.*"))
    require(
        len(paths) == 1 and paths[0].is_file() and not paths[0].is_symlink(),
        5,
        "download_failed",
    )
    return paths[0]


def prepare(a):
    if a.remote:
        u = urlsplit(a.source)
        return digest([u.scheme, u.netloc.lower(), u.path, u.query]), dict(
            quality=a.quality, version=installed("yt-dlp")
        )
    path = Path(a.source)
    require(path.is_file(), 3, "input_missing")
    try:
        return sha(path), {}
    except OSError:
        raise MediaError(3, "input_missing") from None


def build(a, tmp):
    if a.remote:
        require(not a.offline, 5, "offline_cache_miss")
        path = download(a, tmp)
    else:
        path = tmp / "source"
        shutil.copyfile(a.source, path)
    media = probe(path)
    media["media_sha256"] = sha(path)
    if not a.remote:
        require(media["media_sha256"] == a.input_hash, 3, "upstream_stale")
    (tmp / "media").mkdir()
    path.replace(tmp / media["path"])
    (tmp / "media.json").write_bytes(encode(media))
    return ["media.json", media["path"]], []
