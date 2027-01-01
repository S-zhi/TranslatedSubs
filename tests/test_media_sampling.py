from types import SimpleNamespace

from media_support import call, generate, read

from src.media_cli.vision.motion import regions
from src.media_cli.vision.sampling import choose


def select(masks):
    a = SimpleNamespace(
        cut_guard_ms=250,
        analysis_fps=6,
        stable_ms=500,
        max_gap_ms=5000,
        media={"duration_ms": 6000},
    )
    samples = [
        (1000 + round(i * 1000 / 6), mask, 10, {}) for i, mask in enumerate(masks)
    ]
    scene = dict(start_ms=1000, end_ms=samples[-1][0] + 100, id="s")
    dynamic = regions(samples, scene, 167)
    return list(choose(a, scene, samples, dynamic, [s[0] for s in samples]))


def test_cut_guard_excludes_transition(tmp_path, capsys):
    path = generate(
        tmp_path / "cut.mp4",
        "color=white:s=320x180:d=1:r=12[a];color=black:s=320x180:d=1:r=12[b];[a][b]concat=n=2:v=1:a=0",
    )
    root = tmp_path / "work"
    call(capsys, root, "fetch", path)
    call(capsys, root, "vision", "--ocr", "none")
    frames = read(root / "vision_candidates.json")["frames"]
    assert len(frames) == 2 and all(abs(f["time_ms"] - 1000) >= 240 for f in frames)


def test_counter_waits_for_final_value():
    assert select([{32, 33, 34}] * 7 + [set()] * 10)[0][0] > 2000


def test_static_title_survives_moving_background():
    assert select([set(range(280))] * 18)[0][1] == "stable"


def test_short_scene_uses_review_frame():
    assert select([set()] * 2)[0][1] == "review"


def test_rotated_vfr_display_coordinates(tmp_path, capsys):
    import json
    import subprocess

    source = generate(
        tmp_path / "vfr.mp4",
        "testsrc2=s=320x180:d=2:r=12,select='if(lt(t,1),1,not(mod(n,2)))'",
    )
    rotated = tmp_path / "rotated.mp4"
    help_text = subprocess.check_output(["ffmpeg", "-hide_banner", "-h", "full"])
    if b"-display_rotation" in help_text:
        args = ["-display_rotation", "90", "-i", source]
    else:
        args = ["-i", source, "-metadata:s:v:0", "rotate=90"]
    subprocess.run(["ffmpeg", "-v", "error", *args, "-c", "copy", rotated], check=True)
    root = tmp_path / "work"
    call(capsys, root, "fetch", rotated)
    call(capsys, root, "vision", "--ocr", "none")
    frame = read(root / "vision_candidates.json")["frames"][0]
    assert (frame["width"], frame["height"]) == (180, 320)
    pts = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "json",
                rotated,
            ]
        )
    )["frames"]
    assert frame["time_ms"] in {
        round(float(p["best_effort_timestamp_time"]) * 1000) for p in pts
    }


def test_screencast_menu_and_cursor(tmp_path, capsys):
    source = generate(
        tmp_path / "screen.mp4",
        "color=c=0x161B20:s=640x360:r=12:d=6,drawbox=x=15:y=10:w=220:h=300:color=white:t=fill:enable='between(t,2,4)',drawbox=x=280:y=180:w=5:h=12:color=red:t=fill:enable='between(t,1,1.2)'",
    )
    root = tmp_path / "demo"
    call(capsys, root, "fetch", source)
    call(capsys, root, "vision", "--ocr", "none")
    times = [f["time_ms"] for f in read(root / "vision_candidates.json")["frames"]]
    assert (
        any(t < 2000 for t in times)
        and any(2000 < t < 4000 for t in times)
        and any(t > 4000 for t in times)
    )
