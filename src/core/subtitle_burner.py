"""流水线第⑤步：把字幕烧录 / 内封到视频。

输入：source.mp4 + 字幕（通常是 translated.srt） + 任务 ID
输出：BurnResult（其中 output_path 指向 data/{task_id}/output.mp4）

两种模式：
  - hard（硬烧录）：subtitles 滤镜把字幕烧进画面，重编码视频，不可关闭。
  - soft（软字幕）：以 mov_text 内封为可开关的字幕轨，复制音视频流，速度快。

进度通过 on_progress 回调透传（复用 ffmpeg_utils 解析 -progress）。

依赖：ffmpeg（硬烧录需 libass 支持 subtitles 滤镜）。
"""

from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from src.config import settings, ensure_task_dir, output_video_filename
from src.core.ass_utils import DEFAULT_ASS_STYLE, build_ass, write_ass_artifact
from src.core.ffmpeg_utils import (
    cuda_driver_available,
    has_encoder,
    has_subtitles_filter,
    probe_duration,
    probe_resolution,
    run_ffmpeg,
)
from src.core.srt_utils import parse_srt
from src.service.asset_resolver import AssetResolver, ResourceState

logger = logging.getLogger(__name__)


class BurnError(RuntimeError):
    """烧录字幕阶段失败。"""


@dataclass
class BurnProgress:
    percent: Optional[float]
    processed_seconds: float
    total_seconds: Optional[float]


@dataclass
class BurnResult:
    output_path: Path
    mode: str           # "hard" | "soft"
    filesize: Optional[int]
    ass_text: str | None = None


ProgressHook = Callable[[BurnProgress], None]


def _is_task_cancelled(task_id: str) -> bool:
    """检查任务取消标记；按需导入避免 core 与 service 循环依赖。"""
    if not task_id:
        return False
    try:
        from src.service.orchestrator import is_cancelled_signal
        return bool(is_cancelled_signal(task_id))
    except Exception:
        return False


def platform_hardware_burn_candidates(platform: Optional[str] = None) -> tuple[str, ...]:
    """Return preferred H.264 hardware encoders for the current OS."""
    plat = platform or sys.platform
    if plat == "darwin":
        return ("h264_videotoolbox",)
    return ("h264_nvenc",)


def hardware_encoder_usable(
    ffmpeg_bin: str,
    encoder: str,
    *,
    platform: Optional[str] = None,
) -> bool:
    """Return True when ffmpeg advertises *encoder* and the matching device works."""
    if not has_encoder(ffmpeg_bin, encoder):
        return False
    if encoder.endswith("_nvenc"):
        plat = platform or sys.platform
        if plat == "darwin":
            return False
        return cuda_driver_available()
    return True


def detect_hardware_burn_encoders(
    ffmpeg_bin: str = "ffmpeg",
    *,
    platform: Optional[str] = None,
) -> list[str]:
    """Return supported hardware encoders available in the given ffmpeg binary."""
    return [
        candidate
        for candidate in platform_hardware_burn_candidates(platform)
        if hardware_encoder_usable(ffmpeg_bin, candidate, platform=platform)
    ]


def resolve_burn_encoder(
    ffmpeg_bin: str = "ffmpeg",
    configured: Optional[str] = None,
    *,
    platform: Optional[str] = None,
) -> str:
    """Resolve the video encoder for hard subtitle burning."""
    policy = str(
        configured if configured is not None else getattr(settings, "burn_encoder", "auto") or "auto"
    ).strip()
    if not policy or policy.lower() == "auto":
        for candidate in platform_hardware_burn_candidates(platform):
            if hardware_encoder_usable(ffmpeg_bin, candidate, platform=platform):
                return candidate
        return "libx264"
    if policy.lower() == "cpu":
        return "libx264"
    return policy


def _hard_cmd(video: Path, subtitle_file: Path, out: Path, *, encoder: str = "libx264") -> list[str]:
    # subtitles 滤镜对路径里的 : ' \ 等极其敏感，转义很脆弱。
    # 改为：把样式化 ASS 写到任务目录下的 safe 临时文件名 tmp_burn.ass，
    # ffmpeg 以 out_dir 为 cwd，滤镜只引用 basename（纯 ASCII 无特殊字符/空格/中文），
    # 视频/输出走绝对路径（不经滤镜解析，不受影响）。
    return [
        settings.ffmpeg_bin, "-y",
        "-i", str(video.resolve()),
        "-vf", f"subtitles={subtitle_file.name}",
        "-c:v", encoder,
        "-c:a", "copy",           # 音频直接复制，只重编码视频
        "-progress", "pipe:1",
        "-nostats",
        "-loglevel", "error",
        str(out.resolve()),
    ]


def _soft_cmd(video: Path, srt: Path, out: Path) -> list[str]:
    return [
        settings.ffmpeg_bin, "-y",
        "-i", str(video),
        "-i", str(srt),
        "-map", "0", "-map", "1",
        "-c", "copy",             # 音视频流复制
        "-c:s", "mov_text",       # 字幕转 mp4 内封格式
        "-progress", "pipe:1",
        "-nostats",
        "-loglevel", "error",
        str(out),
    ]


def burn_subtitles(
    video_path: Path | str,
    srt_path: Path | str,
    task_id: str,
    on_progress: Optional[ProgressHook] = None,
    *,
    mode: str = "hard",
    output_path: Path | str | None = None,
    cancel_check: Optional[Callable[[], None]] = None,
    style: Optional[str] = None,
    style_snapshot: dict | None = None,
    verify_output: bool = False,
    bilingual: Optional[bool] = None,
    persist_ass: Optional[bool] = None,
) -> BurnResult:
    """把字幕烧录 / 内封到视频，默认输出任务目录的模式化成品。

    Args:
        mode: "hard" 硬烧录（重编码）；"soft" 软字幕（内封可开关）。
        output_path: 可选的任务目录内 MP4 路径，供宿主先生成临时成品。
        style: 硬烧录模式下的 ASS 样式预设名称，默认 classic_bilingual。
        bilingual: 显式指定是否为双语字幕；False 时保持单语多行顺序，不拆分为主副行。
        persist_ass: 硬烧录成功后是否持久化任务目录下的 subtitles.ass。
            默认在输出路径为最终成品文件名（output_hard.mp4）时持久化，临时重烧路径跳过。

    Raises:
        BurnError: 输入缺失、模式非法、ffmpeg 失败或产物缺失。
    """
    video_path = Path(video_path)
    srt_path = Path(srt_path)

    video_state = AssetResolver.check_file_state(video_path)
    if video_state == ResourceState.DELETED:
        raise BurnError(f"输入视频不存在: {video_path}")
    elif video_state == ResourceState.UNREADABLE:
        raise BurnError(f"输入视频损坏或不可读: {video_path}")

    srt_state = AssetResolver.check_file_state(srt_path)
    if srt_state == ResourceState.DELETED:
        raise BurnError(f"输入字幕不存在: {srt_path}")
    elif srt_state == ResourceState.UNREADABLE:
        raise BurnError(f"输入字幕损坏或不可读: {srt_path}")

    out_dir = ensure_task_dir(task_id)
    if mode not in ("hard", "soft"):
        raise BurnError(f"未知烧录模式: {mode}")
    out_path = Path(output_path) if output_path is not None else out_dir / output_video_filename(mode)
    try:
        if (
            out_path.is_symlink()
            or out_path.suffix.lower() != ".mp4"
            or out_path.resolve().parent != out_dir.resolve()
            or (out_path.exists() and not out_path.is_file())
        ):
            raise BurnError("输出路径必须是任务目录内的普通 MP4 文件")
        for source in (video_path, srt_path):
            if out_path.resolve() == source.resolve() or (
                out_path.exists() and out_path.samefile(source)
            ):
                raise BurnError("输出路径不能覆盖输入视频或字幕")
    except (OSError, ValueError, RuntimeError) as exc:
        if isinstance(exc, BurnError):
            raise
        raise BurnError("输出路径无效或超出任务目录") from exc

    tmp_burn_path = out_dir / "tmp_burn.ass"
    ass_text: Optional[str] = None
    cwd: Optional[str] = None
    selected_encoder = "libx264"
    if mode == "hard":
        if tmp_burn_path.is_symlink():
            raise BurnError("临时字幕路径不能是符号链接")
        if not has_subtitles_filter(settings.ffmpeg_bin):
            raise BurnError(
                "当前 ffmpeg 未编译 libass，硬烧录所需的 subtitles 滤镜不可用。"
                "请安装带 libass 的 ffmpeg（如 `brew reinstall ffmpeg`），"
                "或改用软字幕模式（mode='soft'）。"
            )
        resolution = probe_resolution(video_path, settings.ffprobe_bin)
        play_res_x, play_res_y = resolution if resolution else (1280, 720)
        subs = parse_srt(srt_path)
        font_id = None
        coverage = None
        if style_snapshot:
            from src.core.subtitle_fonts import available_fonts, font_status, glyph_coverage
            fonts = available_fonts(settings.ffmpeg_bin)
            if not fonts:
                raise BurnError("请安装 Noto CJK 字体并检查 FFmpeg/libass")
            font_id = font_status(style_snapshot["selection"], fonts)["resolvedFontId"]
            coverage = glyph_coverage(fonts, font_id)
            if style_snapshot["selection"]["kind"] == "preset":
                from src.core.subtitle_fonts import check_glyphs
                check_glyphs(subs, coverage)
        ass_text = build_ass(
            subs,
            style=style or DEFAULT_ASS_STYLE, style_snapshot=style_snapshot, font_id=font_id, coverage=coverage,
            play_res_x=play_res_x,
            play_res_y=play_res_y,
            bilingual=bilingual,
        )
        tmp_burn_path.write_text(ass_text, encoding="utf-8")
        selected_encoder = resolve_burn_encoder(settings.ffmpeg_bin)
        cmd = _hard_cmd(video_path, tmp_burn_path, out_path, encoder=selected_encoder)
        cwd = str(out_dir.resolve())  # 让滤镜引用 safe basename tmp_burn.ass
    elif mode == "soft":
        cmd = _soft_cmd(video_path, srt_path, out_path)

    total = probe_duration(video_path, settings.ffprobe_bin)

    def _tick(processed: float) -> None:
        if on_progress is None:
            return
        pct = max(0.0, min(100.0, processed / total * 100.0)) if total else None
        on_progress(BurnProgress(
            percent=round(pct, 1) if pct is not None else None,
            processed_seconds=processed,
            total_seconds=total,
        ))

    logger.info("开始烧录字幕: task=%s mode=%s encoder=%s", task_id, mode, selected_encoder if mode == "hard" else "copy")
    try:
        if cancel_check is not None:
            cancel_check()
        if _is_task_cancelled(task_id):
            raise BurnError("字幕烧录已取消")
        try:
            run_ffmpeg(
                cmd, _tick,
                error_cls=BurnError,
                not_found_msg=f"找不到 ffmpeg（{settings.ffmpeg_bin}）。请在业务设置/API 配置 FFmpeg 可执行文件，或安装 ffmpeg。",
                cwd=cwd,
                task_id=task_id,
            )
        except BurnError as exc:
            if cancel_check is not None:
                cancel_check()
            if _is_task_cancelled(task_id):
                raise
            if (
                mode == "hard"
                and selected_encoder != "libx264"
                and not isinstance(exc.__cause__, FileNotFoundError)
            ):
                logger.warning(
                    "硬字幕编码器 %s 执行失败，回退到 libx264 重试: task=%s error=%s",
                    selected_encoder, task_id, exc,
                )
                if out_path.exists():
                    try:
                        out_path.unlink()
                    except OSError:
                        pass
                fallback_cmd = _hard_cmd(video_path, tmp_burn_path, out_path, encoder="libx264")
                run_ffmpeg(
                    fallback_cmd, _tick,
                    error_cls=BurnError,
                    not_found_msg=f"找不到 ffmpeg（{settings.ffmpeg_bin}）。请在业务设置/API 配置 FFmpeg 可执行文件，或安装 ffmpeg。",
                    cwd=cwd,
                    task_id=task_id,
                )
            else:
                raise
    finally:
        if tmp_burn_path.exists():
            try:
                tmp_burn_path.unlink()
            except OSError:
                pass

    if not out_path.exists() or out_path.stat().st_size == 0:
        raise BurnError("ffmpeg 执行完成但未生成有效输出文件")

    if cancel_check is not None:
        cancel_check()
    if _is_task_cancelled(task_id):
        raise BurnError("字幕烧录已取消")

    if verify_output:
        try:
            result = subprocess.run([
                settings.ffmpeg_bin, "-nostdin", "-v", "error", "-xerror", "-i", str(out_path),
                "-map", "0:v:0", "-frames:v", "1", "-f", "framemd5", "-",
            ], capture_output=True, timeout=30, check=True)
            if not any(line.startswith(b"0,") for line in result.stdout.splitlines()):
                raise BurnError("重烧视频无法解码")
        except (OSError, subprocess.SubprocessError) as exc:
            raise BurnError("重烧视频无法解码") from exc

    should_persist_ass = (
        bool(persist_ass)
        if persist_ass is not None
        else (out_path.name == output_video_filename(mode))
    )
    if mode == "hard" and should_persist_ass and ass_text is not None:
        write_ass_artifact(out_dir, ass_text)

    if on_progress is not None and total:
        on_progress(BurnProgress(percent=100.0, processed_seconds=total, total_seconds=total))

    result = BurnResult(
        output_path=out_path,
        mode=mode,
        filesize=out_path.stat().st_size, ass_text=ass_text,
    )
    logger.info(
        "烧录完成: task=%s file=%s (%.1f MB)",
        task_id, out_path.name, (result.filesize or 0) / 1024 / 1024,
    )
    return result


if __name__ == "__main__":
    # 独立测试入口：python -m src.core.subtitle_burner <video> <srt> [task_id] [mode]
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if len(sys.argv) < 3:
        print("用法: python -m src.core.subtitle_burner <video> <srt> [task_id] [hard|soft]")
        raise SystemExit(1)

    video = sys.argv[1]
    srt = sys.argv[2]
    task = sys.argv[3] if len(sys.argv) > 3 else "manual_test"
    m = sys.argv[4] if len(sys.argv) > 4 else "hard"

    def _p(p: BurnProgress) -> None:
        if p.percent is not None:
            print(f"\r烧录中 {p.percent:5.1f}%", end="", flush=True)

    res = burn_subtitles(video, srt, task, on_progress=_p, mode=m)
    print(f"\n烧录完成: {res.output_path}（{res.mode}, {(res.filesize or 0)/1024/1024:.1f} MB）")
