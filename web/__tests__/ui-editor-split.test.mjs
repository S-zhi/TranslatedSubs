import { test } from "node:test";
import assert from "node:assert/strict";
import { chooseTextCut, graphemes, planSplit } from "../js/ui-editor-split.js";

const entry = text => ({ text, start: 1, end: 3 });
const options = {
  doc: { original: [entry("Hello world this is a test")], translated: [entry("今天我们学习字幕编辑")] },
  locales: ["original", "translated"],
  index: 0,
};
const plan = extra => planSplit({ ...options, ...extra });

test("middle split respects words, punctuation and graphemes", () => {
  const result = plan();
  assert.equal(result.cutTime, 2);
  assert.deepEqual(result.parts.original, ["Hello world", "this is a test"]);
  assert.deepEqual(result.parts.translated, ["今天我们学", "习字幕编辑"]);
  assert.equal(chooseTextCut("你好，今天学习字幕").left, "你好，");
  assert.equal(chooseTextCut("abcdef").left, "abc");
  assert.equal(chooseTextCut("  a  b  ").right, "b  ");
});

test("multiline keeps ceil-half allocation including empty lines", () => {
  const { left, right } = chooseTextCut("一\n二\n三");
  assert.deepEqual([left, right], ["一\n二", "三"]);
  assert.equal(chooseTextCut("一\n\n三").left, "一\n");
});

test("playhead requires loaded media and an interior cut with margin", () => {
  for (const playhead of [null, NaN, 0, 1.05, 1.1, 2.9, 4]) {
    assert.equal(plan({ mode: "playhead", playhead }).ok, false);
  }
  const result = plan({ mode: "playhead", playhead: 1.6003 });
  assert.equal(result.cutTime, 1.6);
  assert.equal(result.parts.translated[0], "今天我");
});

test("caret keeps selection text and scales time and other track by graphemes", () => {
  const caret = { locale: "original", offset: 3, selectionEnd: 10 };
  const result = plan({ mode: "caret", caret });
  assert.deepEqual(result.parts.original, ["Hel", "lo world this is a test"]);
  assert.equal(result.cutTime, 1.231);
  assert.equal(result.parts.translated[0], "今");
  for (const offset of [0, 1, 26]) {
    assert.equal(plan({ mode: "caret", caret: { ...caret, offset } }).ok, false);
  }
  assert.equal(plan({ mode: "caret" }).ok, false);
});

test("ZWJ families and combining accents stay intact even at a bad cursor offset", () => {
  const emoji = "👨‍👩‍👧‍👦";
  const text = emoji + "e\u0301";
  assert.deepEqual(graphemes(text), [emoji, "e\u0301"]);
  assert.equal(chooseTextCut(text).left, emoji);
  const doc = { original: [entry(text)] };
  const split = offset => plan({ doc, mode: "caret", caret: { locale: "original", offset } });
  assert.equal(split(2).ok, false);
  assert.equal(split(text.length - 1).ok, false);
  assert.equal(split(emoji.length).cutTime, 2);
  assert.equal(chooseTextCut(emoji).singleChar, true);
  assert.equal(chooseTextCut(emoji).right, "");
  assert.equal(chooseTextCut(emoji).left, emoji);
});

test("short subtitles are rejected, exactly 400ms and a missing track are supported", () => {
  const doc = { translated: [{ ...entry("字"), end: 1.399 }] };
  assert.equal(plan({ doc }).ok, false);
  doc.translated[0].end = 1.4;
  assert.deepEqual(plan({ doc }).parts, { translated: ["字", ""] });
});
