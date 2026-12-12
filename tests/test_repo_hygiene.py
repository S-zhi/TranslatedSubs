from pathlib import Path
import subprocess

from scripts import check_repo_hygiene


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_find_disallowed_paths_allows_clean_and_example_files():
    paths = [
        "README.md",
        "src/handler/app.py",
        "config.example.json",
        "drive-service/config.example.json",
        ".env.example",
        ".env.sample",
        ".env.template",
        "site/public/.env.example",
        "docs/assets/logo.png",
        "scripts/check_repo_hygiene.py",
    ]

    assert check_repo_hygiene.find_disallowed_paths(paths) == []


def test_find_disallowed_paths_flags_os_secrets_and_temp_artifacts():
    disallowed = [
        ".DS_Store",
        "site/.DS_Store",
        "site\\public\\.ds_store",
        "Thumbs.db",
        "assets/Desktop.ini",
        ".lark-auth-qr.png",
        "tmp/.lark-auth-123.png",
        ".env",
        ".env.local",
        "drive-service/.env.production",
        "config.local.json",
        "drive-service/config.local.json",
        "oauth_client.json",
        "drive-service/drive-data/chunk.part",
        "upload.PART",
    ]

    found = check_repo_hygiene.find_disallowed_paths(disallowed)

    assert [path for path, _ in found] == disallowed
    assert all(reason for _, reason in found)


def test_main_returns_zero_when_tracked_files_are_clean(monkeypatch, capsys):
    monkeypatch.setattr(
        check_repo_hygiene,
        "get_tracked_files",
        lambda _root: ["README.md", ".env.example", "config.example.json"],
    )

    exit_code = check_repo_hygiene.main(["--repo-root", str(REPO_ROOT)])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "3 tracked files checked" in captured.out
    assert captured.err == ""


def test_main_returns_one_and_prints_cleanup_hint_on_violations(monkeypatch, capsys):
    monkeypatch.setattr(
        check_repo_hygiene,
        "get_tracked_files",
        lambda _root: ["README.md", "site/.DS_Store", ".lark-auth-qr.png", ".env.local"],
    )

    exit_code = check_repo_hygiene.main(["--repo-root", str(REPO_ROOT)])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert captured.out == ""
    assert "site/.DS_Store" in captured.err
    assert ".lark-auth-qr.png" in captured.err
    assert ".env.local" in captured.err
    assert "git rm --cached site/.DS_Store" in captured.err


def test_main_returns_one_when_git_ls_files_fails(monkeypatch, capsys):
    def _fail(_root):
        raise subprocess.CalledProcessError(128, ["git", "ls-files", "-z"])

    monkeypatch.setattr(check_repo_hygiene, "get_tracked_files", _fail)

    exit_code = check_repo_hygiene.main(["--repo-root", str(REPO_ROOT)])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "仓库卫生检查执行失败" in captured.err


def test_get_tracked_files_preserves_spaces_and_non_ascii_paths(monkeypatch, tmp_path):
    stdout = b"normal.py\x00dir with spaces/\xe4\xb8\xad\xe6\x96\x87.txt\x00"
    monkeypatch.setattr(
        check_repo_hygiene.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout=stdout, stderr=b""),
    )

    assert check_repo_hygiene.get_tracked_files(tmp_path) == [
        "normal.py",
        "dir with spaces/中文.txt",
    ]


def test_current_repository_passes_hygiene_check(capsys):
    exit_code = check_repo_hygiene.main(["--repo-root", str(REPO_ROOT)])
    captured = capsys.readouterr()

    assert exit_code == 0, captured.err
    tracked = check_repo_hygiene.get_tracked_files(REPO_ROOT)
    assert ".DS_Store" not in tracked
    assert ".lark-auth-qr.png" not in tracked
    assert "site/.DS_Store" not in tracked
    assert "site/public/.DS_Store" not in tracked
    assert "site/src/.DS_Store" not in tracked
