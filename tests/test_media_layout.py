from media_support import FIX, read

from src.media_cli.vision.layout import group
from src.media_cli.vision.ocr import normalize


def blocks(name):
    raw = []
    for i, r in enumerate(read(FIX / f"ocr/{name}.json")):
        quad, box = normalize(r["quad"], 1280, 720)
        raw.append(
            dict(
                id=str(i),
                raw_text=r["text"],
                quad=quad,
                bbox=box,
                confidence=r["score"],
            )
        )
    return [
        (" ".join(r["raw_text"] for r in rows), layout, table)
        for rows, layout, table in group(raw, 1280, 720)
    ]


def test_opening_banner_merges_three_boxes():
    assert ("1,000,000 SIMULATIONS OF NEXT YEAR", "banner", None) in blocks("opening")


def test_protest_signs_are_independent():
    assert {x[0] for x in blocks("protest")} == {
        "NOT HERE",
        "TURNIT OFF",
        "OUR WATER",
        "LOUD",
        "ENOUGH",
    }


def test_headline_and_basis_stay_separate():
    assert len(blocks("opening")) == 2


def test_recap_preserves_18_rows():
    rows = blocks("recap")
    assert len(rows) == 18 and all(kind == "table_row" for _, kind, _ in rows)
    assert len({(t["column_index"], t["row_index"]) for _, _, t in rows}) == 18


def test_missing_probability_does_not_shift_rows():
    rows = [t["value_text"] for _, _, t in blocks("recap") if t["column_index"] == 1]
    assert rows[5:8] == [None, "8%", "83%"]


def test_text_edge_is_not_a_panel_divider():
    from src.media_cli.vision.layout import divider

    a = {"rect": [0, 0, 32, 10]}
    b = {"rect": [0, 18, 32, 10]}
    edge = bytes(32 * 3 * 11) + bytes([250]) * 32 * 3 * 7
    assert not divider(a, b, edge, 32, True)
    border = bytes(32 * 3 * 14) + bytes([250]) * 32 * 3 * 4
    assert divider(a, b, border, 32, True)
