import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { captionLines, activeCues, contentRect, expand, rgba, paint } from "../js/subtitle-preview.js";
import { LOCALIZED_TEXT, LOCALIZED_TEMPLATES } from "../js/locales.js";

const styles = JSON.parse(readFileSync(new URL("../../tests/fixtures/subtitle-styles-v1.json", import.meta.url)));
const templates = styles.slice(0, 3).map(style => ({ style, preset: style.basePreset,
  metrics: { primary: { font_ratio: style.primary.size720 / 720 },
    secondary: { font_ratio: style.secondary.size720 / 720 } } }));
const catalog = { templates, fonts: [{ id: styles[3].fontId, name: "Verified" }] };

test("shared golden styles retain both roles, order and opacity through preview", () => {
  for (const style of styles) {
    const value = expand(catalog, { kind: "custom", style });
    assert.deepEqual(JSON.parse(JSON.stringify(value.style)), style);
    assert.equal(value.template.preset, style.basePreset);
  }
  for (const template of templates) {
    assert.deepEqual(expand(catalog, { kind: "preset", preset: template.preset }).style, template.style);
  }
  assert.equal(rgba(styles[3].primary.text), "rgba(255,0,0," + (1 - 128 / 255) + ")");
});

test("translated cue alone determines both lines, including CRLF and ambiguous input", () => {
  assert.deepEqual(captionLines("Hello\r\n\n你好", true, "original_top"), [["secondary", "Hello"], ["primary", "你好"]]);
  assert.deepEqual(captionLines("Hello\n你好", true, "translation_top"), [["primary", "你好"], ["secondary", "Hello"]]);
  assert.deepEqual(captionLines("A\nB\nC", true, "original_top"), [["primary", "A\nB\nC"]]);
  assert.deepEqual(captionLines("A\nB", false, "translation_top"), [["primary", "A\nB"]]);
});

test("portrait letterbox offsets and half-open overlapping intervals", () => {
  const rect = contentRect({ width: 800, height: 640, left: 100, top: 70 },
    { left: 80, top: 50 }, 720, 1280);
  assert.deepEqual(rect, { width: 360, height: 640, left: 240, top: 20 });
  const cues = [{ start: 0, end: 2 }, { start: 1, end: 3 }];
  assert.deepEqual(activeCues(cues, 1), cues);
  assert.deepEqual(activeCues(cues, 2), [cues[1]]);
  assert.deepEqual(activeCues(cues, 3), []);
  cues[0].start = 1.5;
  assert.deepEqual(activeCues(cues, 1), [cues[1]]);
});

test("DOM overlay keeps text inert and clears the previous frame", () => {
  const node = () => ({ style: {}, children: [], setAttribute() {},
    append(item) { this.children.push(item); }, replaceChildren() { this.children = []; } });
  globalThis.document = { createElement: node };
  const layer = node(), preview = expand(catalog, { kind: "custom", style: styles[3] });
  const rect = { width: 1280, height: 720, left: 0, top: 0 };
  paint(layer, rect, [{ text: "<img>\n你好" }], true, preview);
  assert.deepEqual(layer.children.map(n => n.children[0].textContent), ["<img>", "你好"]);
  assert.equal(layer.children[1].style.color, rgba(styles[3].primary.text));
  paint(layer, rect, [], true, preview);
  assert.equal(layer.children.length, 0);
});

test("all locales include style actions, warnings and dynamic font messages", () => {
  for (const [locale, messages] of Object.entries(LOCALIZED_TEXT)) {
    for (const key of ["保存当前任务样式", "重置全局默认样式？", "我的默认样式", "描边不透明度",
      "源视频不可用，仅可预览示例，无法重烧。", "设为默认样式", "恢复默认", "全屏预览"]) {
      assert.ok(messages[key] && messages[key] !== key, locale + key);
    }
    assert.ok(LOCALIZED_TEMPLATES[locale]["字体 ⟦1⟧ 不可用，将使用 ⟦2⟧"]);
  }
});
