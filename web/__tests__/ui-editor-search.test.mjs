import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
  localStorage: {
    getItem() { return null; },
    setItem() {},
  },
};

const {
  searchEntries,
  replaceEntry,
  replaceAll,
  createEditorSearchController,
} = await import("../js/ui-editor-search.js");

test("searchEntries matches original, translated, both, and case-sensitive scopes", () => {
  const doc = {
    original: [
      { text: "Hello Alice" },
      { text: "Bob is here" },
      { text: "alice again" },
    ],
    translated: [
      { text: "你好 爱丽丝" },
      { text: "鲍勃在这里" },
      { text: "又是 Alice" },
    ],
  };

  assert.deepEqual(searchEntries(doc, "", { locale: "both" }), []);
  assert.deepEqual(searchEntries(doc, "alice", { locale: "original" }), [0, 2]);
  assert.deepEqual(searchEntries(doc, "Alice", { locale: "original", caseSensitive: true }), [0]);
  assert.deepEqual(searchEntries(doc, "Alice", { locale: "both", caseSensitive: true }), [0, 2]);
  assert.deepEqual(searchEntries(doc, "鲍勃", { locale: "translated" }), [1]);
});

test("replaceEntry and replaceAll perform literal replacements without regex surprises", () => {
  const doc = {
    original: [
      { id: "o1", start: 0, end: 1, text: "OpenAI [v1]" },
      { id: "o2", start: 1, end: 2, text: "OpenAI [v1] rocks" },
    ],
    translated: [
      { id: "t1", start: 0, end: 1, text: "OpenAI 模型" },
      { id: "t2", start: 1, end: 2, text: "使用 OpenAI 接口" },
    ],
  };

  const single = replaceEntry(doc, 0, "[v1]", "$&2", { locale: "original" });
  assert.equal(single.changed, true);
  assert.equal(single.replacements, 1);
  assert.equal(doc.original[0].text, "OpenAI $&2");

  const batch = replaceAll(doc, "openai", "Anthropic", { locale: "translated", caseSensitive: false });
  assert.equal(batch.changedCount, 2);
  assert.equal(batch.totalReplacements, 2);
  assert.deepEqual(batch.changedIndices, [0, 1]);
  assert.equal(doc.translated[0].text, "Anthropic 模型");
  assert.equal(doc.translated[1].text, "使用 Anthropic 接口");
});

function makeControl(value = "") {
  const listeners = {};
  const classes = new Set();
  const attrs = {};
  return {
    value,
    hidden: false,
    textContent: "",
    classList: {
      toggle(n, force) {
        if (force === undefined) {
          if (classes.has(n)) classes.delete(n); else classes.add(n);
        } else if (force) classes.add(n); else classes.delete(n);
      },
      contains(n) { return classes.has(n); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) fn(event);
    },
  };
}

test("createEditorSearchController navigates matches and notifies dirty replacement", () => {
  const doc = {
    original: [
      { text: "Tom arrives" },
      { text: "Quiet scene" },
      { text: "Tom leaves" },
    ],
    translated: [
      { text: "汤姆到了" },
      { text: "安静场景" },
      { text: "汤姆离开" },
    ],
  };

  const searchInput = makeControl("汤姆");
  const replaceInput = makeControl("托马斯");
  const localeSelect = makeControl("translated");
  const caseBtn = makeControl();
  const countEl = makeControl();
  const prevBtn = makeControl();
  const nextBtn = makeControl();
  const replaceOneBtn = makeControl();
  const replaceAllBtn = makeControl();

  const navigations = [];
  let dirtyCalls = 0;
  let lastChanged = [];

  const ctrl = createEditorSearchController({
    barEl: makeControl(),
    searchInput,
    replaceInput,
    localeSelect,
    caseBtn,
    countEl,
    prevBtn,
    nextBtn,
    replaceOneBtn,
    replaceAllBtn,
    getDoc: () => doc,
    onNavigate: (idx) => navigations.push(idx),
    onReplace: ({ changedIndices }) => {
      dirtyCalls += 1;
      lastChanged = changedIndices;
    },
  });

  searchInput.dispatch("input");
  assert.equal(countEl.textContent, "1/2");
  assert.deepEqual(ctrl.getState().matches, [0, 2]);
  assert.equal(navigations.at(-1), 0);

  nextBtn.dispatch("click");
  assert.equal(countEl.textContent, "2/2");
  assert.equal(navigations.at(-1), 2);

  replaceOneBtn.dispatch("click");
  assert.equal(dirtyCalls, 1);
  assert.deepEqual(lastChanged, [2]);
  assert.equal(doc.translated[2].text, "托马斯离开");
  assert.equal(countEl.textContent, "1/1");

  searchInput.value = "汤姆";
  searchInput.dispatch("input");
  replaceAllBtn.dispatch("click");
  assert.equal(dirtyCalls, 2);
  assert.equal(doc.translated[0].text, "托马斯到了");
  assert.equal(countEl.textContent, "0/0");
});

function setupSearch(doc, query, replacement, locale = "both") {
  const searchInput = makeControl(query);
  const caseBtn = makeControl();
  const countEl = makeControl();
  const replaceOneBtn = makeControl();
  const events = [];
  const ctrl = createEditorSearchController({
    searchInput,
    replaceInput: makeControl(replacement),
    localeSelect: makeControl(locale),
    caseBtn,
    countEl,
    replaceOneBtn,
    getDoc: () => doc,
    onMatchesChange: (matches, active) => events.push(["matches", matches, active]),
    onNavigate: (index) => events.push(["navigate", index]),
    onReplace: ({ changedIndices, isAll = false }) => events.push(["replace", changedIndices, isAll]),
  });
  return { ctrl, searchInput, caseBtn, countEl, replaceOneBtn, events };
}

test("Replace advances past a still-matching row in both languages and wraps once", () => {
  const doc = {
    original: [{ text: "AI ai" }, { text: "-" }, { text: "-" }],
    translated: [{ text: "AI" }, { text: "-" }, { text: "AI" }],
  };
  const { ctrl, replaceOneBtn, countEl, events } = setupSearch(doc, "AI", "AI tool");
  ctrl.refresh();
  events.length = 0;
  replaceOneBtn.dispatch("click");
  assert.equal(countEl.textContent, "2/2");
  assert.equal(ctrl.getState().activeMatchIndex, 2);
  replaceOneBtn.dispatch("click");
  assert.equal(countEl.textContent, "1/2");
  assert.equal(doc.original[0].text, "AI tool AI tool");
  assert.equal(doc.translated[0].text, "AI tool");
  assert.equal(doc.translated[2].text, "AI tool");
  assert.deepEqual(events, [
    ["replace", [0], false], ["matches", [0, 2], 2], ["navigate", 2],
    ["replace", [2], false], ["matches", [0, 2], 0], ["navigate", 0],
  ]);
});

test("deletion selects the next surviving row, wraps, then clears without navigating", () => {
  const doc = [{ text: "x" }, { text: "xx" }, { text: "-" }, { text: "x" }];
  const { ctrl, countEl, events } = setupSearch(doc, "x", "");
  ctrl.refresh();
  ctrl.stepMatch(1);
  events.length = 0;
  assert.equal(ctrl.applyReplaceOne().replacements, 2);
  assert.equal(countEl.textContent, "2/2");
  ctrl.applyReplaceOne();
  ctrl.applyReplaceOne();
  assert.equal(countEl.textContent, "0/0");
  assert.equal(ctrl.getState().cursor, -1);
  assert.deepEqual(doc.map((entry) => entry.text), ["", "", "-", ""]);
  assert.deepEqual(events, [
    ["replace", [1], false], ["matches", [0, 3], 3], ["navigate", 3],
    ["replace", [3], false], ["matches", [0], 0], ["navigate", 0],
    ["replace", [0], false], ["matches", [], -1],
  ]);
});

test("case-sensitive Replace and Replace All respect scope and literal text", () => {
  const doc = {
    original: [{ text: "[A]" }, { text: "[a]" }, { text: "-" }, { text: "[A]" }],
    translated: [{ text: "[A]" }, { text: "-" }, { text: "[A]" }],
  };
  const { ctrl, caseBtn, events } = setupSearch(doc, "[A]", "[A]$&", "original");
  caseBtn.dispatch("click");
  ctrl.applyReplaceOne();
  assert.equal(ctrl.getState().activeMatchIndex, 3);
  events.length = 0;
  assert.deepEqual(ctrl.applyReplaceAll(), {
    changedCount: 2, totalReplacements: 2, changedIndices: [0, 3],
  });
  assert.deepEqual(doc.original.map((entry) => entry.text), ["[A]$&$&", "[a]", "-", "[A]$&"]);
  assert.equal(doc.translated[0].text, "[A]");
  assert.deepEqual(events, [["replace", [0, 3], true], ["matches", [0, 3], 0]]);
});

test("a lone translated match wraps to itself with one notification per callback", () => {
  const doc = { original: [{ text: "AI" }], translated: [{ text: "AI" }] };
  const { ctrl, events } = setupSearch(doc, "AI", "AI tool", "translated");
  ctrl.applyReplaceOne();
  assert.equal(doc.original[0].text, "AI");
  assert.equal(doc.translated[0].text, "AI tool");
  assert.deepEqual(events, [
    ["matches", [0], 0],
    ["replace", [0], false], ["matches", [0], 0], ["navigate", 0],
  ]);
});

test("external refresh keeps the active row or falls forward when it disappears", () => {
  const doc = [{ text: "-" }, { text: "AI" }, { text: "AI" }];
  const { ctrl } = setupSearch(doc, "AI", "AI tool");
  ctrl.refresh();
  doc[0].text = "AI";
  ctrl.refresh();
  assert.equal(ctrl.getState().activeMatchIndex, 1);
  doc[1].text = "-";
  ctrl.refresh({ preserveCursor: true });
  assert.equal(ctrl.getState().activeMatchIndex, 2);
  ctrl.refresh({ preserveCursor: false });
  assert.equal(ctrl.getState().activeMatchIndex, 0);
});

test("IME Enter leaves default handling intact while Enter and Shift+Enter navigate", () => {
  const { ctrl, searchInput, events } = setupSearch([{ text: "中" }, { text: "中" }, { text: "中" }], "中");
  ctrl.refresh();
  events.length = 0;
  let prevented = 0;
  const enter = { key: "Enter", preventDefault() { prevented += 1; } };
  searchInput.dispatch("keydown", { ...enter, isComposing: true });
  searchInput.dispatch("keydown", { ...enter, keyCode: 229, shiftKey: true });
  assert.equal(prevented, 0);
  assert.deepEqual(events, []);
  searchInput.dispatch("keydown", enter);
  searchInput.dispatch("keydown", { ...enter, shiftKey: true });
  assert.equal(prevented, 2);
  assert.deepEqual(events, [
    ["matches", [0, 1, 2], 1], ["navigate", 1],
    ["matches", [0, 1, 2], 0], ["navigate", 0],
  ]);
});
