"""Deterministic word-level splitting within each original ASR segment."""

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass

SENTENCE_END = ".?!。？！"
SOFT_BREAK = ",;:，；：、"
PAUSE_SECONDS = 0.8
MAX_CHARS_SPACED = 84
MAX_CHARS_CJK = 32
MAX_DURATION = 6.0
MIN_TAIL_WORDS = 2

_ABBREVIATIONS = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.", "st.", "e.g.",
    "i.e.", "etc.", "vs.", "u.s.", "u.k.", "a.m.", "p.m.",
}
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float


@dataclass
class Segment:
    text: str
    start: float
    end: float
    words: list[Word] | None = None


@dataclass
class SegmentOutcome:
    segments: list[Segment]
    fallback_reason: str | None = None


def parse_words(raw: object) -> list[Word] | None:
    """Decode optional HTTP/Whisper fields without trusting their types."""
    if not isinstance(raw, list) or not raw:
        return None
    words = []
    for item in raw:
        if not isinstance(item, dict) or not {"word", "start", "end"} <= item.keys():
            return []
        words.append(Word(item["word"], item["start"], item["end"]))
    return words


def _compact(text: str) -> str:
    return "".join(text.split())


def _validate(segment: Segment) -> str | None:
    if segment.words is None:
        return "missing word timestamps"
    if not isinstance(segment.words, list) or not segment.words:
        return "invalid words"
    previous_start = -math.inf
    for word in segment.words:
        if not isinstance(word, Word) or not isinstance(word.text, str) or not word.text.strip():
            return "invalid word text"
        if any(type(t) is not int and (type(t) is not float or not math.isfinite(t))
               for t in (word.start, word.end)):
            return "invalid word timestamp"
        if word.end < word.start or word.start < previous_start:
            return "reversed word timestamp"
        previous_start = word.start
        if word.start < segment.start - 0.5 or word.end > segment.end + 0.5:
            return "word outside segment"
    if _compact("".join(w.text for w in segment.words)) != _compact(segment.text):
        return "word text mismatch"
    return None


def _char_limit(language: str | None, text: str) -> int:
    code = (language or "").lower().replace("_", "-").split("-")[0]
    if code in {"", "auto", "unknown", "und"}:
        return MAX_CHARS_CJK if len(_CJK.findall(text)) * 2 >= len(_compact(text)) else MAX_CHARS_SPACED
    return MAX_CHARS_CJK if code in {"zh", "ja", "ko", "yue"} else MAX_CHARS_SPACED


def _sentence_end(text: str, following: str, source: str, period: int | None) -> bool:
    token = text.strip()
    if token[-1] != ".":
        return token[-1] in SENTENCE_END
    # Internal dots never end a token unless the tokenizer split a number/domain.
    if token.lower() in _ABBREVIATIONS or re.fullmatch(r"[A-Z]\.", token):
        return False
    following = following.strip()
    if re.search(r"\d\.$", token) and following[:1].isdigit():
        return False
    if period is None:
        return not (re.match(r"[a-zA-Z0-9]", following) and token + following in source)
    return not source.startswith(following[0], period + 1)


def _bounded_groups(words: list[Word], limit: int) -> Iterator[list[Word]]:
    """Greedily fit a sentence, preferring the last soft break that fits."""
    first = 0
    while first < len(words):
        stop = first + 1
        text = words[first].text.lstrip()
        soft = None
        while stop < len(words):
            if text.rstrip().endswith(tuple(SOFT_BREAK)):
                soft = stop
            candidate = text + words[stop].text
            if len(candidate.rstrip()) > limit or words[stop].end - words[first].start > MAX_DURATION:
                stop = soft or stop
                if len(words) - stop < MIN_TAIL_WORDS and stop > first + 1:
                    tail = words[stop - 1:]
                    if (len(tail[-1].text.strip()) <= 4
                            and len("".join(w.text for w in tail).strip()) <= limit
                            and tail[-1].end - tail[0].start <= MAX_DURATION):
                        stop -= 1
                break
            text = candidate
            stop += 1
        yield words[first:stop]
        first = stop


def _split(segment: Segment, language: str | None) -> SegmentOutcome:
    reason = _validate(segment)
    if reason:
        return SegmentOutcome([segment], reason)
    words = segment.words
    assert words is not None
    limit = _char_limit(language, segment.text)
    parts = []
    first = 0
    # _validate guarantees the non-whitespace characters match in order.
    offsets = (i for i, char in enumerate(segment.text) if not char.isspace())
    for stop, word in enumerate(words, 1):
        last = None
        for _ in _compact(word.text):
            last = next(offsets, None)
        if stop < len(words):
            following = words[stop]
            if (not _sentence_end(word.text, following.text, segment.text, last)
                    and following.start - word.end < PAUSE_SECONDS - 1e-9):
                continue
        for group in _bounded_groups(words[first:stop], limit):
            start = max(segment.start, min(segment.end, group[0].start))
            end = min(segment.end, max(segment.start, group[-1].end))
            # SRT timestamps have millisecond precision.
            if round(end * 1000) <= round(start * 1000):
                end = min(segment.end, start + 0.001)
                start = max(segment.start, end - 0.001)
            if parts:
                parts[-1].end = min(parts[-1].end, start)
            parts.append(Segment("".join(w.text for w in group).strip(), start, end, group))
        first = stop
    if any(round(p.end * 1000) <= round(p.start * 1000) for p in parts):
        return SegmentOutcome([segment], "invalid or overlapping cue times")
    return SegmentOutcome(parts)


def segment_by_rules(
    segments: list[Segment], language: str | None = None,
) -> tuple[list[Segment], dict[int, str]]:
    """Return cues and fallback reasons keyed by one-based input segment number."""
    result = []
    fallbacks = {}
    for index, segment in enumerate(segments, 1):
        outcome = _split(segment, language)
        result.extend(outcome.segments)
        if outcome.fallback_reason:
            fallbacks[index] = outcome.fallback_reason
    return result, fallbacks
