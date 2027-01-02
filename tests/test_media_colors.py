from src.media_cli.vision.colors import estimate


def test_red_badge_rejects_dark_outer_ring():
    rgb = b"".join(
        b"\xcc\x10\x12" if 10 <= x < 90 and 10 <= y < 30 else bytes(3)
        for y in range(40)
        for x in range(100)
    )
    assert estimate(rgb, 100, 40, [10, 25, 80, 50])[0] == (204, 16, 18)
