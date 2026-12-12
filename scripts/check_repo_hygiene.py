"""检查 Git 已追踪文件是否包含误提交的系统元数据、凭据或临时产物。"""

from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path
from typing import Iterable

_ALLOWED_ENV_NAMES = frozenset({
    ".env.example",
    ".env.sample",
    ".env.template",
})

_DISALLOWED_EXACT_NAMES = {
    ".ds_store": "macOS 系统元数据文件 (.DS_Store)",
    "thumbs.db": "Windows 缩略图缓存文件 (Thumbs.db)",
    "desktop.ini": "Windows 文件夹配置文件 (Desktop.ini)",
    "config.local.json": "本地环境配置文件 (config.local.json)",
    "oauth_client.json": "OAuth 客户端凭据文件 (oauth_client.json)",
}


def find_disallowed_paths(paths: Iterable[str]) -> list[tuple[str, str]]:
    """从路径集合中筛选禁止入库的敏感或临时文件，返回 (path, reason) 列表。"""
    violations: list[tuple[str, str]] = []
    for raw_path in paths:
        norm = raw_path.replace("\\", "/")
        basename = norm.rsplit("/", 1)[-1]
        lower_name = basename.lower()

        if lower_name in _DISALLOWED_EXACT_NAMES:
            violations.append((raw_path, _DISALLOWED_EXACT_NAMES[lower_name]))
            continue

        if fnmatch.fnmatch(lower_name, ".lark-auth-*.png"):
            violations.append((raw_path, "飞书扫码登录临时二维码图片 (.lark-auth-*.png)"))
            continue

        if (lower_name == ".env" or lower_name.startswith(".env.")) and lower_name not in _ALLOWED_ENV_NAMES:
            violations.append((raw_path, "本地环境变量或密钥文件 (.env*)"))
            continue

        if lower_name.endswith(".part"):
            violations.append((raw_path, "临时上传或下载分片文件 (*.part)"))
            continue

    return violations


def get_tracked_files(repo_root: Path) -> list[str]:
    """通过 git ls-files -z 获取仓库当前全部已追踪文件路径。"""
    result = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    raw = result.stdout.decode("utf-8", errors="surrogateescape")
    return [entry for entry in raw.split("\0") if entry]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="检查 Git 已追踪文件是否包含禁止提交的系统临时文件或本地凭据。",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Git 仓库根目录路径（默认：脚本所在仓库根目录）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 入口：发现违规追踪文件时输出详情到 stderr 并返回 1，否则返回 0。"""
    args = _build_parser().parse_args(argv)
    try:
        tracked = get_tracked_files(args.repo_root)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"仓库卫生检查执行失败：{exc}", file=sys.stderr)
        return 1

    violations = find_disallowed_paths(tracked)
    if not violations:
        print(f"Repository hygiene check passed ({len(tracked)} tracked files checked).")
        return 0

    print("发现禁止提交到 Git 的系统元数据、凭据或临时文件：", file=sys.stderr)
    for path, reason in violations:
        print(f"  - {path}: {reason}", file=sys.stderr)
        print(f"    清理建议: git rm --cached {path}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
