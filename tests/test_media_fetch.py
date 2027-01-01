import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from media_support import call, generate

from src.media_cli.__main__ import main
from src.media_cli.errors import MediaError
from src.media_cli.fetch import download

pytest_plugins = ["media_fixtures"]


def test_local_file_needs_no_network(work, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    assert call(capsys, work, "fetch", work / "media/source.mp4")["cached"]


@pytest.fixture
def downloader(tmp_path, monkeypatch):
    seen = []
    cookie = tmp_path / "private.txt"
    cookie.write_text(
        "# Netscape HTTP Cookie File\n.example.org\tTRUE\t/\tFALSE\t0\tname\tsecret_sentinel\n"
    )
    args = SimpleNamespace(
        quality="best",
        socket_timeout=30,
        cookies_file=cookie,
        cookies_mode="when_needed",
        source="https://example.org/?secret_sentinel",
    )

    class Fake:
        failure = None

        def __init__(self, opts):
            seen.append(opts)
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, url, download):
            if self.failure and "cookiefile" not in self.opts:
                raise ValueError(self.failure)
            if "cookiefile" in self.opts:
                assert "secret_sentinel" in Path(self.opts["cookiefile"]).read_text()
                print("secret_sentinel", file=sys.stderr)
            path = Path(self.opts["outtmpl"] % dict(ext="mp4"))
            if getattr(self, "source", None):
                path.write_bytes(self.source.read_bytes())
            else:
                path.write_bytes(b"fixture")
            return dict(title="secret_sentinel")

    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=Fake))
    return args, Fake, seen


def test_public_download_is_anonymous(downloader, tmp_path):
    args, _, seen = downloader
    download(args, tmp_path)
    assert len(seen) == 1 and "cookiefile" not in seen[0]


def test_auth_challenge_retries_once(downloader, tmp_path):
    args, fake, seen = downloader
    fake.failure = "Sign in required"
    download(args, tmp_path)
    assert [bool(o.get("cookiefile")) for o in seen] == [False, True]
    assert not Path(seen[1]["cookiefile"]).exists()


@pytest.mark.parametrize(
    "error", ["403 forbidden", "429 login required", "connection timed out"]
)
def test_no_escalation(downloader, tmp_path, error):
    args, fake, seen = downloader
    fake.failure = error
    with pytest.raises(MediaError) as caught:
        download(args, tmp_path)
    assert caught.value.exit_code == 5 and len(seen) == 1


def test_cookie_secret_absent_from_all_outputs(downloader, tmp_path, capsys):
    args, fake, seen = downloader
    fake.failure = "Sign in required"
    fake.source = generate(tmp_path / "ok.mp4")
    root = tmp_path / "work"
    assert (
        main(
            [
                "fetch",
                args.source,
                "--cookies-file",
                str(args.cookies_file),
                "-w",
                str(root),
                "--json",
            ]
        )
        == 0
    )
    out = capsys.readouterr()
    assert "secret_sentinel" not in out.out + out.err
    assert all(
        b"secret_sentinel" not in p.read_bytes() for p in root.rglob("*") if p.is_file()
    )


def test_audio_only_input(tmp_path, capsys):
    import subprocess

    from media_support import read

    source = generate(tmp_path / "silent.mp4", audio=True)
    audio = tmp_path / "audio.m4a"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", source, "-vn", "-c", "copy", audio], check=True
    )
    root = tmp_path / "workspace"
    call(capsys, root, "fetch", audio)
    call(capsys, root, "vision", "--ocr", "none")
    assert read(root / "vision_candidates.json")["reason"] == "no_video_stream"


def test_invalid_cookie_is_private(tmp_path, downloader):
    args, fake, seen = downloader
    fake.failure = "Sign in"
    args.cookies_file.write_text("not a cookie secret_sentinel")
    with pytest.raises(MediaError) as exc:
        download(args, tmp_path)
    assert exc.value.code == "credential_invalid"
    assert "secret_sentinel" not in str(exc.value)
