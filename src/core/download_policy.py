"""Credential isolation and bounded retry policy shared by probes and downloads."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)
MESSAGES = {
    "download_login_required": "此链接需要登录或身份验证，请检查 Cookie 设置",
    "download_forbidden": "站点拒绝访问（403），请检查访问权限、地区或网络设置",
    "download_rate_limited": "请求过于频繁（429），请等待后再试",
    "download_network": "网络连接失败，请检查网络或代理设置",
}


def failure_code(message):
    text = str(message).lower()
    if re.search(r"\b429\b", text) or "too many requests" in text:
        return "download_rate_limited"
    if re.search(r"\b403\b", text) or "forbidden" in text:
        return "download_forbidden"
    if re.search(r"timed? ?out|connection|network|resolve|name resolution|unreachable", text):
        return "download_network"
    if re.search(r"sign[ _-]?in|log[ _-]?in|private|cookies?|auth.required|authentication required|"
                 r"\b401\b|age[ _-]?limit|"
                 r"bot.check|not a bot|captcha|age[ _-]?(restricted|verification)|confirm your age|"
                 r"members?[ _-]only|membership|join this channel", text):
        return "download_login_required"
    return None


class SafeLogger:
    """yt-dlp may print raw cookie rows, paths or proxy URLs, even on success."""

    def __init__(self, task_id=None):
        self.task_id = task_id

    def debug(self, message, *args, **kwargs):
        if "unable to resume" in str(message).lower():
            logger.info("task=%s 站点不支持续传，已重新下载", self.task_id)

    info = error = debug

    def warning(self, message, **kwargs):
        if "Restarting from the beginning" in message:
            logger.info("task=%s 分片状态异常，已重新下载", self.task_id)
        if "JavaScript challenge solving failed" in message:
            logging.getLogger("src.core.downloader").warning("[youtube] JavaScript challenge solving failed")


class CookieFileError(Exception):
    code = "credential_missing"


@contextmanager
def pin_cookie(path, mode):
    """Hold the original inode across queueing, replacement and deletion."""
    if mode == "off" or not path:
        yield None
        return
    try:
        stream = Path(path).open("rb")
    except FileNotFoundError:
        logger.info("原 Cookie 已删除/停用，本次未使用")
        yield None
        return
    except (OSError, ValueError):
        raise CookieFileError("Cookie 文件不可读，请检查权限") from None
    with stream:
        yield stream


def _copy_cookie(source, target):
    # yt-dlp prints malformed rows directly to stderr, bypassing its logger.
    # Validate external files too, and normalize Netscape domain/expiry flags.
    try:
        first = True
        for line in source:
            if first:
                line = line.removeprefix(b"\xef\xbb\xbf")
                if not line.strip():
                    continue
                first = False
            row = line.removeprefix(b"#HttpOnly_")
            if row.strip() and not row.startswith(b"#"):
                fields = row.split(b"\t")
                if len(fields) != 7 or not re.fullmatch(rb"-?\d*(?:\.\d+)?", fields[4]):
                    raise ValueError
                if fields[4].startswith(b"-"):
                    fields[4] = b"1"
                if fields[1] == b"TRUE":
                    fields[0] = b"." + fields[0].lstrip(b".")
                else:
                    fields[0] = fields[0].lstrip(b".")
                line = (b"#HttpOnly_" if line.startswith(b"#HttpOnly_") else b"") + b"\t".join(fields)
            target.write(line)
        target.flush()
    except (OSError, ValueError):
        raise CookieFileError("Cookie 文件不可读或格式无效") from None


def extract(factory, options, url, *, download, source, mode, cancel=None, task_id=None, resume_dir=None):
    def attempt(opts):
        nonlocal resume_dir
        while True:
            if cancel:
                cancel()
            try:
                with factory(dict(opts)) as ydl:
                    return ydl.extract_info(url, download=download)
            except Exception as exc:
                if cancel:
                    cancel()
                if not resume_dir or not re.search(
                    r"\b416\b|unable to resume|cannot resume|range not satisfiable|"
                    r"corrupt|invalid fragment|fragment error|invalid data|\.ytdl file", str(exc), re.I
                ):
                    raise
                discard(resume_dir, "分片损坏或站点不支持续传")
                resume_dir = None

    if source is None:
        return attempt(options)
    if mode == "when_needed":
        try:
            return attempt(options)
        except Exception as exc:
            # A cookie parser warning by itself is not an authentication challenge.
            reason = str(exc).lower()
            if failure_code(reason) != "download_login_required" or not re.search(
                r"sign[ _-]?in|log[ _-]?in|private|auth|\b401\b|bot|captcha|age|member|"
                r"join this channel|use --cookies|cookies? (?:are )?required|requires? cookies?", reason
            ):
                raise
        logger.info("匿名请求触发登录校验，已按 when_needed 策略携带 Cookie 重试 task=%s", task_id)
    # Outside the artifact tree so neither Drive nor task cleanup sees it.
    with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt") as tmp:
        _copy_cookie(source, tmp)
        return attempt(dict(options, cookiefile=tmp.name))


def fragments(directory):
    return [p for pattern in ("*.part", "*.ytdl") for p in directory.glob(pattern)]


def discard(directory, reason):
    for path in fragments(directory):
        path.unlink(missing_ok=True)
    logger.info("task=%s %s，已丢弃分片并重新下载", directory.name, reason)


def prepare_resume(directory, url, selector, quality):
    record = directory / "download-partial.json"
    expected = dict(url_hash=hashlib.sha256(url.encode()).hexdigest(),
                    format_selector=selector, quality=quality)
    resume = False
    parts = fragments(directory)
    if parts:
        try:
            resume = (json.loads(record.read_text()) == expected
                      and all(not p.is_symlink() and p.is_file() and p.stat().st_size for p in parts))
        except (OSError, ValueError):
            pass
        if resume:
            logger.info("task=%s 从已保留分片继续下载", directory.name)
        else:
            discard(directory, "下载记录缺失、分片损坏或视频格式变化")
    record.write_text(json.dumps(expected))
    return resume
