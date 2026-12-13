import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

globalThis.window = {
  APP_CONFIG: { API_BASE_URL: "" },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
};
globalThis.document = { querySelector: () => null };
globalThis.requestAnimationFrame = (fn) => fn();

const { collectTaskPayload } = await import("../js/ui-console.js");
const { Api } = await import("../js/api.js");
const { state } = await import("../js/store.js");
const { initEditor } = await import("../js/ui-editor.js");

function makeElement(tag, id = "") {
  const listeners = {};
  const attrs = {};
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    value: "",
    textContent: "",
    title: "",
    disabled: false,
    hidden: false,
    scrollHeight: 40,
    style: {},
    dataset: {},
    children: [],
    options: [],
    _innerHTML: "",
    _queryMap: {},
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startInput = makeElement("input");
        startInput.value = "00:00.000";
        const endInput = makeElement("input");
        endInput.value = "00:01.000";
        const originalText = makeElement("textarea");
        originalText.dataset.locale = "original";
        originalText.className = "subrow__text";
        const translatedText = makeElement("textarea");
        translatedText.dataset.locale = "translated";
        translatedText.className = "subrow__text";
        this._queryMap = {
          '[data-field="start"]': startInput,
          '[data-field="end"]': endInput,
          '[data-locale="original"]': originalText,
          '[data-locale="translated"]': translatedText,
        };
        this._textareas = [originalText, translatedText];
      }
    },
    get innerHTML() { return this._innerHTML; },
    classList: {
      add() {},
      remove() {},
      toggle() {},
      contains() { return false; },
    },
    closest(selector) {
      if (selector === ".editor") return el._editorRoot || null;
      return { classList: { toggle() {}, contains: () => false } };
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) await fn(event);
    },
    append(...items) {
      for (const item of items) {
        el.children.push(item);
        if (item.tagName === "OPTION") el.options.push(item);
      }
    },
    replaceChildren(...items) {
      el.children = [];
      el.options = [];
      el.append(...items);
    },
    querySelector(sel) {
      if (this._queryMap[sel]) return this._queryMap[sel];
      if (sel === "i" || sel === ".sr-only" || sel === "span") return this._sub || (this._sub = makeElement("span"));
      return null;
    },
    querySelectorAll(sel) {
      if (sel === ".subrow__text") return this._textareas || [];
      if (sel === ".subrow") return this.children.filter((c) => c.className.includes("subrow"));
      return [];
    },
    scrollIntoView() {},
  };
  return el;
}

test("index.html exposes subtitleStyle and editorSubtitleStyle presets", () => {
  const html = fs.readFileSync(path.resolve(import.meta.dirname, "../index.html"), "utf8");
  assert.match(html, /id="subtitleStyle"[^>]*name="subtitleStyle"/);
  assert.match(html, /value="classic_bilingual"/);
  assert.match(html, /value="dark_box"/);
  assert.match(html, /value="mobile_large"/);
  assert.match(html, /id="editorSubtitleStyle"/);
});

test("collectTaskPayload includes subtitleStyle when needSubtitle is on and omits when off", () => {
  const fields = {
    "#sourceLang": { value: "en" },
    "#targetLang": { value: "zh-CN" },
    "#model": { value: "local:small" },
    "#engine": { value: "deepseek" },
    "#quality": { value: "720p" },
    "#subtitleStyle": { value: "dark_box" },
  };
  globalThis.document = { querySelector(selector) { return fields[selector] || null; } };
  const form = {
    elements: {
      mode: { value: "bilingual" },
      burn: { value: "hard" },
      needSubtitle: { value: "on" },
      ttsEnabled: { checked: false },
      ttsVoice: { value: "auto" },
      originalVoiceMode: { value: "keep" },
    },
  };

  const withSubtitle = collectTaskPayload(form);
  assert.equal(withSubtitle.subtitleStyle, "dark_box");

  form.elements.needSubtitle.value = "off";
  const downloadOnly = collectTaskPayload(form);
  assert.equal(Object.hasOwn(downloadOnly, "subtitleStyle"), false);
});

test("editor initializes style preset from task and sends subtitleStyle on reburn", async (t) => {
  const editorRoot = makeElement("div");
  const railEl = makeElement("aside");
  railEl._editorRoot = editorRoot;

  const nodes = {
    "#editorList": makeElement("div", "editorList"),
    "#editorHint": makeElement("span", "editorHint"),
    "#editorRailToggle": makeElement("button", "editorRailToggle"),
    "#editorTitle": makeElement("h2", "editorTitle"),
    "#editorSub": makeElement("span", "editorSub"),
    "#editorActions": makeElement("div", "editorActions"),
    "#editorVersionSelect": makeElement("select", "editorVersionSelect"),
    "#editorVersion": makeElement("input", "editorVersion"),
    "#editorSubtitleStyle": makeElement("select", "editorSubtitleStyle"),
    "#editorSubs": makeElement("div", "editorSubs"),
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": makeElement("button", "editorSave"),
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };
  for (const val of ["", "classic_bilingual", "dark_box", "mobile_large"]) {
    const opt = makeElement("option");
    opt.value = val;
    nodes["#editorSubtitleStyle"].append(opt);
  }
  globalThis.document = {
    querySelector(selector) { return nodes[selector] || null; },
    createElement(tag) { return makeElement(tag); },
  };
  const prevConfirm = globalThis.confirm;
  globalThis.confirm = () => true;

  const reburnPayloads = [];
  t.mock.method(Api, "getSubtitles", async (taskId) => ({
    taskId,
    title: "Demo",
    burn: "hard",
    hasOriginal: true,
    hasTranslated: true,
    original: [{ id: "o1", index: 1, start: 0, end: 1, text: "Hi" }],
    translated: [{ id: "t1", index: 1, start: 0, end: 1, text: "你好" }],
    currentVersion: null,
    versions: [],
  }));
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnPayloads.push({ taskId, payload });
    return { ok: true, taskId, mode: "hard", outputPath: "output_hard.mp4" };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t1", title: "Demo", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true, subtitleStyle: "dark_box" },
    ];
    initEditor();
    await new Promise((r) => setTimeout(r, 0));

    assert.equal(nodes["#editorSubtitleStyle"].value, "dark_box");
    nodes["#editorSubtitleStyle"].value = "mobile_large";
    await nodes["#editorReburn"].dispatch("click");
    assert.deepEqual(reburnPayloads[0], { taskId: "t1", payload: { mode: "hard", subtitleStyle: "mobile_large" } });

    nodes["#editorSubtitleStyle"].value = "";
    await nodes["#editorReburn"].dispatch("click");
    assert.deepEqual(reburnPayloads[1], { taskId: "t1", payload: { mode: "hard" } });
  } finally {
    globalThis.confirm = prevConfirm;
    state.view = "tasks";
    state.tasks = [];
  }
});
