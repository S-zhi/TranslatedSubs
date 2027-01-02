from src.media_cli.vision.motion import regions
from src.media_cli.vision.tracking import match


def badge(text):
    return dict(
        raw_text=text,
        bbox=[0, 0, 12, 20],
        scene_id="one",
        dynamic_kind="none",
        start_ms=0,
        end_ms=1000,
    )


def test_badge_reuses_id_until_cut():
    a = badge("Station")
    assert match(a, dict(a, bbox=[0.1, 0, 12, 20]))
    assert not match(a, dict(a, scene_id="two"))


def test_numeric_change_creates_new_track():
    assert not match(badge("Ticker $58,000"), badge("Ticker $38,000"))
    assert not match(badge("ABC"), badge("ABD"))


def test_ticker_and_counter_are_dynamic():
    samples = [
        (t, set(range(550, 570)) | {32, 33, 34}, 0, {17: 1})
        for t in range(0, 1000, 167)
    ]
    found = regions(samples, dict(id="s", end_ms=1500), 167)
    assert {r["kind"] for r in found} == {"ticker", "counter"}
    assert all(r["end_ms"] <= 1100 for r in found)
