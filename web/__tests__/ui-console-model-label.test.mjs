import { test } from "node:test";
import assert from "node:assert/strict";

const values = new Map();
const localStorage = {
  getItem(key) { return values.get(key) ?? null; },
  setItem(key, value) { values.set(key, String(value)); },
};
globalThis.localStorage = localStorage;
globalThis.window = {
  APP_CONFIG: { USE_MOCK: true, API_BASE_URL: "http://localhost:8000", API_TIMEOUT_MS: 15000 },
  localStorage,
};

function makeOptionElement() {
  return {
    tagName: "OPTION",
    value: "",
    textContent: "",
    disabled: false,
  };
}

function makeSelectElement() {
  const select = {
    value: "",
    disabled: false,
    options: [],
    set innerHTML(html) {
      if (html === "") this.options = [];
    },
    append(node) {
      this.options.push(node);
    },
  };
  return select;
}

function makeHintElement() {
  const classes = new Set();
  return {
    textContent: "",
    classList: {
      toggle(name, force) {
        if (force) classes.add(name);
        else classes.delete(name);
      },
      contains(name) {
        return classes.has(name);
      },
    },
  };
}

const { modelLabel, renderModelWeights } = await import("../js/ui-console.js");
const { translate, UI_LOCALES } = await import("../js/i18n.js");
const { LOCALIZED_TEXT } = await import("../js/locales.js");

const OFFICIAL_MODELS = [
  "tiny",
  "tiny.en",
  "base",
  "base.en",
  "small",
  "small.en",
  "medium",
  "medium.en",
  "large-v1",
  "large-v2",
  "large-v3",
  "large-v3-turbo",
];

test("modelLabel formats large-v3 and large-v3-turbo with consistent Chinese suffixes", () => {
  assert.equal(modelLabel("local:large-v3"), "本地 · large-v3 · 高精度");
  assert.equal(modelLabel("local:large-v3-turbo"), "本地 · large-v3-turbo · 高精度快");
  assert.equal(modelLabel("large-v3"), "本地 · large-v3 · 高精度");
  assert.equal(modelLabel("large-v3-turbo"), "本地 · large-v3-turbo · 高精度快");
});

test("modelLabel provides Chinese descriptions for all 12 official Whisper models", () => {
  for (const name of OFFICIAL_MODELS) {
    const formatted = modelLabel(`local:${name}`);
    const parts = formatted.split(" · ");
    assert.equal(parts.length, 3, `expected 3 segments for ${name}, got: ${formatted}`);
    assert.equal(parts[0], "本地");
    assert.equal(parts[1], name);
    assert.ok(parts[2].trim().length > 0, `expected non-empty suffix for ${name}`);
  }
});

test("modelLabel preserves custom backends and unknown model names", () => {
  assert.equal(modelLabel("remote:large-v3"), "remote · large-v3 · 高精度");
  assert.equal(modelLabel("remote:large-v3-turbo"), "remote · large-v3-turbo · 高精度快");
  assert.equal(modelLabel("local:custom-whisper"), "本地 · custom-whisper");
  assert.equal(modelLabel("custom-whisper"), "本地 · custom-whisper");
});

test("renderModelWeights renders friendly labels for fallback and missing large-v3 models", () => {
  const modelSelect = makeSelectElement();
  const hint = makeHintElement();
  globalThis.document = {
    querySelector(selector) {
      if (selector === "#model") return modelSelect;
      if (selector === "#whisperModelHint") return hint;
      return null;
    },
    createElement(tag) {
      if (tag === "option") return makeOptionElement();
      return { tagName: String(tag).toUpperCase() };
    },
  };

  renderModelWeights({
    ok: true,
    locked: false,
    model: "local:large-v3-turbo",
    options: [
      { value: "local:large-v3" },
      { value: "local:large-v2", label: "Whisper Large V2" },
    ],
    message: "",
  });

  assert.equal(modelSelect.options.length, 3);
  assert.equal(modelSelect.options[0].value, "local:large-v3");
  assert.equal(modelSelect.options[0].textContent, "本地 · large-v3 · 高精度");
  assert.equal(modelSelect.options[1].textContent, "Whisper Large V2");
  assert.equal(modelSelect.options[2].value, "local:large-v3-turbo");
  assert.equal(modelSelect.options[2].textContent, "本地 · large-v3-turbo · 高精度快（未就绪或不存在）");
  assert.equal(modelSelect.options[2].disabled, true);
  assert.equal(modelSelect.value, "local:large-v3-turbo");

  renderModelWeights({
    ok: false,
    locked: true,
    model: "local:large-v3",
    options: [],
    message: "local:large-v3 未就绪或已不存在",
  });

  assert.equal(modelSelect.options.length, 1);
  assert.equal(modelSelect.options[0].textContent, "本地 · large-v3 · 高精度（未就绪或不存在）");
  assert.equal(modelSelect.options[0].disabled, true);
  assert.equal(modelSelect.disabled, true);
  assert.equal(hint.classList.contains("is-error"), true);
});

test("large-v3 and large-v3-turbo labels localize across all supported non-zh locales", () => {
  const keys = ["large-v3 · 高精度", "large-v3-turbo · 高精度快"];
  for (const locale of Object.keys(UI_LOCALES).filter((item) => item !== "zh-CN")) {
    for (const source of keys) {
      const target = LOCALIZED_TEXT[locale][source];
      assert.ok(target?.trim(), `${locale}: ${source}`);
      assert.notEqual(target, source, `${locale}: ${source}`);
      assert.equal(translate(source, locale), target, `${locale}: ${source}`);
    }
  }
});
