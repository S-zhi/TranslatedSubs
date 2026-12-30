import pytest

from src.core.subtitle_segmenter import Segment, Word, segment_by_rules


def source(tokens, step=0.1):
    words = [Word(t, i * step, (i + 1) * step) for i, t in enumerate(tokens)]
    return Segment("".join(tokens).strip(), 0, words[-1].end, words)


def split(segment, lang=None):
    cues, reasons = segment_by_rules([segment], lang)
    assert not reasons
    return cues


@pytest.mark.parametrize("mark", ".?!。？！")
def test_sentence_marks(mark):
    assert [s.text for s in split(source(["Hello" + mark, " Next"]))] == ["Hello" + mark, "Next"]


def test_period_exceptions():
    segment = source([" Mr.", " Smith", " e.g.", " 3.14", " example.com", " A.", " U.S.",
                      " https://example.", "org", " 3.", "14", " end."])
    assert [s.text for s in split(segment)] == [segment.text]


@pytest.mark.parametrize("gap,count", [(0.79, 1), (0.8, 2), (1, 2)])
def test_pause(gap, count):
    segment = Segment("one two", 0, 5, [Word("one", 0, 2), Word(" two", 2 + gap, 4)])
    assert len(split(segment)) == count


def test_long_english_whole_words():
    segment = source([" mountain"] * 40)
    cues = split(segment, "en")
    assert all(len(s.text) <= 84 for s in cues)
    assert " ".join(s.text for s in cues) == segment.text


@pytest.mark.parametrize("lang", ["zh-CN", "ja", "ko", None, "unknown"])
def test_long_cjk_and_short_tail(lang):
    cues = split(source(["字"] * 33), lang)
    assert [len(s.text) for s in cues] == [31, 2]


def test_duration_and_last_soft_break():
    cues = split(source([" a,", " b", " c;", " d", " e", " f", " g", " h"], step=1))
    assert [s.text for s in cues] == ["a, b c;", "d e f g h"]
    cues = split(source([" word"] * 13, step=1))
    assert len(cues) == 3
    assert all(c.end - c.start <= 6 for c in cues)


@pytest.mark.parametrize("token,step", [("x" * 85, 0.5), ("slow", 7)])
def test_oversized_word(token, step):
    assert [s.text for s in split(source(["a", " " + token, " b"], step))] == ["a", token, "b"]


def test_text_preserved_and_times_clamped_repaired_and_trimmed():
    segment = Segment("One. Two! 三", 1, 4, [
        Word(" One.", 0.8, 2.3), Word(" Two!", 2, 2), Word(" 三", 3, 4.4),
    ])
    cues = split(segment)
    assert "".join(s.text for s in cues) == "".join(segment.text.split())
    assert cues[0].start == 1 and cues[0].end == 2 and cues[-1].end == 4
    assert all(1 <= s.start < s.end <= 4 for s in cues)
    assert all(a.end <= b.start for a, b in zip(cues, cues[1:]))


@pytest.mark.parametrize("words", [
    None, [], "bad", [Word("x", float("nan"), 1)], [Word("x", 0, float("inf"))],
    [Word("x", 1, 0)], [Word("x", -0.51, 1)], [Word("x", 0, 2.51)], [Word("y", 0, 1)],
])
def test_only_bad_segment_falls_back(words):
    bad = Segment("x", 1, 2, words)
    cues, reasons = segment_by_rules([source(["one.", " two"]), bad])
    assert [s.text for s in cues] == ["one.", "two", "x"]
    assert cues[-1] is bad and list(reasons) == [2]


def test_no_merging():
    segments = [source(["one"]), Segment("two", 0.1, 1, [Word("two", 0.1, 1)])]
    assert segment_by_rules(segments) == (segments, {})


def test_period_with_http_tokens_without_leading_spaces():
    segment = Segment("Hello. World", 0, 2, [Word("Hello.", 0, 1), Word("World", 1, 2)])
    assert [s.text for s in split(segment)] == ["Hello.", "World"]


def test_separately_tokenized_decimal_and_domain():
    segment = source(["3", ".", "14", " example", ".", "com"])
    assert [s.text for s in split(segment)] == [segment.text]


@pytest.mark.parametrize("tokens, expected", [
    ([" Pi", " is", " 3.", " 14", " exactly."], ["Pi is 3. 14 exactly."]),
    ([" Visit", " us.", " Com", " here"], ["Visit us.", "Com here"]),
    ([" Done.", " Org", " chart"], ["Done.", "Org chart"]),
    ([" Stop.", " Net", " result"], ["Stop.", "Net result"]),
    ([" No", " way.", " Co", " founder"], ["No way.", "Co founder"]),
    ([" Hello.", " World"], ["Hello.", "World"]),
    ([" Hello.", " next"], ["Hello.", "next"]),
])
def test_period_with_leading_spaces(tokens, expected):
    assert [cue.text for cue in split(source(tokens))] == expected


def test_domain_with_whisper_token_spaces():
    words = source([" See", " example.", " com", " now."]).words
    segment = Segment("See example.com now.", 0, 1, words)
    assert [cue.text for cue in split(segment, "en")] == ["See example. com now."]


@pytest.mark.parametrize("text, expected", [
    ("example.com example. com", ["example. com example.", "com"]),
    ("example. com example.com", ["example.", "com example. com"]),
])
def test_repeated_period_uses_current_source_position(text, expected):
    words = source([" example.", " com", " example.", " com"]).words
    assert [cue.text for cue in split(Segment(text, 0, 1, words), "en")] == expected
