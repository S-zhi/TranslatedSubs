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

test("style panel edits stay outside history, save before reburn and survive soft mode", async t => {
  const styles = JSON.parse(fs.readFileSync(new URL("../../tests/fixtures/subtitle-styles-v1.json", import.meta.url)));
  const catalog = {
    revision: 5, defaultSelection: { kind: "preset", preset: "dark_box" },
    templates: styles.slice(0, 3).map(style => ({ style, preset: style.basePreset, label: style.basePreset })),
    limits: { size720: [16, 96, 1], opacity: [0, 100, 1], width720: [0, 12, 0.1], bottomPercent: [0, 30, 0.1] },
    fonts: [{ id: styles[0].fontId, name: "Test" }], fallbackFontId: styles[0].fontId,
  };
  const nodes = Object.fromEntries([
    "editorList","editorHint","editorRailToggle","editorTitle","editorSub","editorActions",
    "editorVersionSelect","editorVersion","editorSubtitleStyle","editorSubs","editorAdd","editorSave",
    "editorReburn","editorUndo","editorRedo","editorBurnMode","stylePanel","styleFields","styleHint","styleSample",
  ].map(id => ["#" + id, makeElement("div", id)]));
  nodes[".editor__rail"] = makeElement("aside");
  nodes[".editor__rail"]._editorRoot = makeElement("div");
  const previous = { document, confirm: globalThis.confirm, Option: globalThis.Option };
  globalThis.document = {
    querySelector(selector) { return nodes[selector] || null; },
    createElement(tag) {
      const node = makeElement(tag);
      node.validity = { valid: true };
      Object.defineProperty(node, "valueAsNumber", { get() { return Number(this.value); } });
      return node;
    },
  };
  globalThis.Option = class { constructor(text, value) { this.text = text; this.value = value; } };
  globalThis.confirm = () => true;
  const calls = [];
  t.mock.method(Api, "getSubtitles", async taskId => ({
    taskId, burn: "hard", hasTranslated: true, original: [],
    translated: [{ id: "t", index: 1, start: 0, end: 1, text: "A\nB" }],
  }));
  t.mock.method(Api, "getRuntimeReadiness", async () => ({ capabilities: { hard_burn: true } }));
  t.mock.method(Api, "subtitleStyles", async () => catalog);
  t.mock.method(Api, "taskStyle", async (id, update) => {
    if (update) {
      calls.push(update);
      return { revision: 2, selection: update.selection };
    }
    return { revision: 1, selection: catalog.defaultSelection };
  });
  t.mock.method(Api, "reburnSubtitles", async (id, payload) => {
    calls.push(payload);
    return { mode: "hard", outputPath: "video.mp4" };
  });
  try {
    state.view = "editor";
    state.tasks = [{ id: "task_p", status: "SUCCESS", mode: "bilingual", burn: "hard" }];
    initEditor();
    await new Promise(r => setTimeout(r, 0));
    const fields = nodes["#styleFields"];
    const size = fields.children.find(n => n.tagName === "LABEL").children.at(-1);
    size.value = "60";
    await size.dispatch("input");
    assert.equal(state.editorDirty, true);
    assert.equal(nodes["#editorUndo"].disabled, true);
    assert.equal(calls.length, 0);
    globalThis.confirm = () => false;
    const select = nodes["#editorSubtitleStyle"];
    select.value = "mobile_large";
    select.onchange();
    assert.equal(size.value, "60");
    globalThis.confirm = () => true;
    const mode = nodes["#editorBurnMode"];
    mode.value = "soft";
    await mode.dispatch("change");
    assert.equal(fields.disabled, true);
    mode.value = "hard";
    await mode.dispatch("change");
    assert.equal(fields.disabled, false);
    assert.equal(size.value, "60");
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(calls[0].expectedRevision, 1);
    assert.equal(calls[0].selection.style.primary.size720, 60);
    assert.deepEqual(calls[1], { mode: "hard", expectedStyleRevision: 2 });
    assert.equal(state.editorDirty, false);
  } finally {
    state.view = "tasks";
    state.tasks = [];
    Object.assign(globalThis, previous);
  }
});

test("creation distinguishes default from explicit classic and ignores soft overrides", () => {
  const previous = globalThis.document;
  const style = { value: "" };
  const form = { elements: { mode: { value: "mono" }, burn: { value: "hard" },
    needSubtitle: { value: "on" }, ttsEnabled: { checked: false },
    ttsVoice: { value: "auto" }, originalVoiceMode: { value: "keep" } } };
  globalThis.document = { querySelector: s => s === "#subtitleStyle" ? style : { value: "" } };
  try {
    assert.equal(Object.hasOwn(collectTaskPayload(form), "subtitleStyle"), false);
    style.value = "classic_bilingual";
    assert.equal(collectTaskPayload(form).subtitleStyle, style.value);
    form.elements.burn.value = "soft";
    assert.equal(Object.hasOwn(collectTaskPayload(form), "subtitleStyle"), false);
  } finally {
    globalThis.document = previous;
  }
});

test("setting, restoring and resetting the global default never write the task", async t => {
  const { createStylePanel } = await import("../js/ui-subtitle-style.js");
  const styles = JSON.parse(fs.readFileSync(new URL("../../tests/fixtures/subtitle-styles-v1.json", import.meta.url)));
  const choice = preset => ({ kind: "preset", preset });
  const catalog = { revision: 5, defaultSelection: choice("dark_box"),
    templates: styles.slice(0, 3).map(style => ({ style, preset: style.basePreset })),
    limits: { size720: [16, 96, 1], opacity: [0, 100, 1], width720: [0, 12, 0.1], bottomPercent: [0, 30, 0.1] },
    fonts: [{ id: styles[0].fontId, name: "Test" }] };
  const nodes = Object.fromEntries(["#stylePanel", "#styleFields", "#styleHint", "#styleSample"]
    .map(id => [id, makeElement("div")]));
  const previous = { document, confirm: globalThis.confirm, Option: globalThis.Option };
  globalThis.document = { createElement: makeElement, querySelector: s => nodes[s], dispatchEvent() {} };
  globalThis.Option = class {};
  const updates = [];
  t.mock.method(Api, "subtitleStyles", async () => catalog);
  t.mock.method(Api, "taskStyle", async (id, body) => {
    assert.equal(body, undefined);
    return { revision: 2, selection: choice("classic_bilingual") };
  });
  t.mock.method(Api, "setDefaultStyle", async (value, revision) => {
    updates.push([value, revision]);
    catalog.defaultSelection = value ?? choice("classic_bilingual");
    catalog.revision++;
  });
  try {
    const select = makeElement("select");
    const panel = createStylePanel({ id: "test", burn: "hard" }, select,
      { syncEntries() {}, showSource() {} }, () => {}, () => true);
    await new Promise(resolve => setTimeout(resolve, 0));
    const click = title => nodes["#styleFields"].children.find(n => n.textContent === title).onclick();
    await click("恢复默认");
    assert.equal(select.value, "dark_box");
    assert.equal(panel.dirty(), true);
    await click("设为默认样式");
    assert.equal(panel.dirty(), true);
    globalThis.confirm = () => false;
    await click("重置全局默认");
    assert.deepEqual(updates, [[choice("dark_box"), 5]]);
    globalThis.confirm = () => true;
    await click("重置全局默认");
    assert.deepEqual(updates[1], [null, 6]);
    assert.equal(select.value, "dark_box");
    await click("恢复默认");
    assert.equal(select.value, "classic_bilingual");
    assert.equal(panel.dirty(), false);
  } finally {
    Object.assign(globalThis, previous);
  }
});
