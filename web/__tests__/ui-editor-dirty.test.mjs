import { test } from "node:test";
import assert from "node:assert/strict";

const windowListeners = new Map();
const historyStack = ["/editor"];
let historyCursor = 0;
const location = {};

function syncLocation(url) {
  const parsed = new URL(url, "http://localhost");
  location.pathname = parsed.pathname;
  location.search = parsed.search;
}
syncLocation(historyStack[0]);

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
  location,
  history: {
    pushState(_state, _title, url) {
      historyStack.splice(++historyCursor);
      historyStack.push(url);
      syncLocation(url);
    },
    replaceState(_state, _title, url) {
      historyStack[historyCursor] = url;
      syncLocation(url);
    },
    back() {
      if (historyCursor > 0) {
        historyCursor -= 1;
        syncLocation(historyStack[historyCursor]);
        for (const fn of windowListeners.get("popstate") || []) fn();
      }
    },
  },
  addEventListener(name, fn) {
    const list = windowListeners.get(name) || [];
    list.push(fn);
    windowListeners.set(name, list);
  },
  removeEventListener(name, fn) {
    const list = windowListeners.get(name) || [];
    windowListeners.set(name, list.filter((item) => item !== fn));
  },
};

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add(...names) { for (const n of names) set.add(n); },
    remove(...names) { for (const n of names) set.delete(n); },
    toggle(name, force) {
      if (force === undefined) {
        if (set.has(name)) { set.delete(name); return false; }
        set.add(name);
        return true;
      }
      if (force) set.add(name);
      else set.delete(name);
      return Boolean(force);
    },
    contains(name) { return set.has(name); },
  };
}

function makeElement(tag = "div", id = "") {
  const listeners = {};
  const attrs = {};
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    classList: makeClassList(),
    dataset: {},
    style: {},
    hidden: false,
    disabled: false,
    value: "",
    textContent: "",
    title: "",
    scrollHeight: 40,
    children: [],
    _innerHTML: "",
    _queryMap: {},
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startMatch = this._innerHTML.match(/data-field="start"[^>]*value="([^"]*)"/);
        const endMatch = this._innerHTML.match(/data-field="end"[^>]*value="([^"]*)"/);
        const startInput = makeElement("input");
        startInput.value = startMatch ? startMatch[1] : "00:00.000";
        const endInput = makeElement("input");
        endInput.value = endMatch ? endMatch[1] : "00:01.000";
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
    get innerHTML() {
      return this._innerHTML;
    },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) {
        await fn(event);
      }
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    closest(selector) {
      if (selector === ".editor") return el._editorRoot || null;
      return null;
    },
    querySelector(selector) {
      if (this._queryMap[selector]) return this._queryMap[selector];
      if (selector === "i") return this._icon || (this._icon = makeElement("i"));
      if (selector === ".sr-only") return this._sr || (this._sr = makeElement("span"));
      if (selector === "span") return this._span || (this._span = makeElement("span"));
      return null;
    },
    querySelectorAll(selector) {
      if (selector === ".subrow__text") return this._textareas || [];
      if (selector === ".subrow") return this.children.filter((c) => c.className.includes("subrow"));
      if (selector === "[data-op]") return [];
      return [];
    },
    scrollIntoView() {},
    get lastElementChild() {
      return this.children[this.children.length - 1] || null;
    },
  };
  return el;
}

function setupDom() {
  const editorRoot = makeElement("div");
  const railEl = makeElement("aside");
  railEl._editorRoot = editorRoot;

  const saveBtn = makeElement("button", "editorSave");
  saveBtn.classList = makeClassList(["btn", "btn--ghost", "btn--sm"]);

  const nodes = {
    "#editorList": makeElement("div", "editorList"),
    "#editorHint": makeElement("span", "editorHint"),
    "#editorRailToggle": makeElement("button", "editorRailToggle"),
    "#editorTitle": makeElement("h2", "editorTitle"),
    "#editorSub": makeElement("span", "editorSub"),
    "#editorActions": makeElement("div", "editorActions"),
    "#editorVersionSelect": makeElement("select", "editorVersionSelect"),
    "#editorVersion": makeElement("input", "editorVersion"),
    "#editorSubs": makeElement("div", "editorSubs"),
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": saveBtn,
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };

  globalThis.document = {
    title: "",
    body: { dataset: {} },
    handlers: new Map(),
    querySelector(selector) {
      return nodes[selector] || null;
    },
    createElement(tag) {
      return makeElement(tag);
    },
    addEventListener(name, fn) {
      this.handlers.set(name, fn);
    },
    dispatchEvent(event) {
      this.handlers.get(event.type)?.(event);
      return true;
    },
  };
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, options = {}) {
      this.type = type;
      this.detail = options.detail;
    }
  };
  globalThis.requestAnimationFrame = (fn) => fn();
  return nodes;
}

const nodes = setupDom();
const store = await import("../js/store.js");
const { Api } = await import("../js/api.js");
const { initRouter, formatDocumentTitle } = await import("../js/router.js");
const { initEditor, handleEditorBeforeUnload } = await import("../js/ui-editor.js");

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function dispatchBeforeUnload() {
  let prevented = false;
  const event = {
    preventDefault() { prevented = true; },
  };
  const results = (windowListeners.get("beforeunload") || []).map((fn) => fn(event));
  return { event, prevented, results };
}

test("formatDocumentTitle adds unsaved bullet only when editorDirty is true", () => {
  assert.equal(formatDocumentTitle("editor", false), "字幕编辑 · TranslatedSubs");
  assert.equal(formatDocumentTitle("editor", true), "• 字幕编辑 · TranslatedSubs");
  assert.equal(formatDocumentTitle("tasks", true), "• 任务 · TranslatedSubs");
});

test("editor dirty guard blocks beforeunload, preserves title across view/popstate switches, and clears on save", async (t) => {
  let failSave = false;
  let confirmResult = true;
  const prevConfirm = globalThis.confirm;
  globalThis.confirm = () => confirmResult;

  const docs = {
    t1: {
      taskId: "t1",
      title: "Video One",
      burn: "hard",
      hasOriginal: true,
      hasTranslated: true,
      original: [{ id: "o1", index: 1, start: 0, end: 2, text: "Hello" }],
      translated: [{ id: "tr1", index: 1, start: 0, end: 2, text: "你好" }],
      currentVersion: null,
      versions: [],
    },
    t2: {
      taskId: "t2",
      title: "Video Two",
      burn: "soft",
      hasOriginal: true,
      hasTranslated: true,
      original: [{ id: "o2", index: 1, start: 0, end: 2, text: "World" }],
      translated: [{ id: "tr2", index: 1, start: 0, end: 2, text: "世界" }],
      currentVersion: null,
      versions: [],
    },
  };

  t.mock.method(Api, "getSubtitles", async (taskId) => {
    const doc = docs[taskId];
    return {
      ...doc,
      original: doc.original.map((e) => ({ ...e })),
      translated: doc.translated.map((e) => ({ ...e })),
      versions: [],
    };
  });
  t.mock.method(Api, "saveSubtitles", async (taskId, payload) => {
    if (failSave) throw new Error("保存接口失败");
    return { ok: true, taskId, locale: payload.locale, path: `${payload.locale}.srt`, count: payload.entries.length };
  });
  t.mock.method(Api, "deleteTask", async () => ({ ok: true }));

  try {
    store.state.tasks = [
      { id: "t1", title: "Video One", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Video Two", status: "SUCCESS", targetLang: "zh-CN", burn: "soft", needSubtitle: true },
    ];
    initRouter();
    initEditor();
    await flush();

    // 绑定幂等：重复调用 initEditor 不会重复注册 beforeunload
    initEditor();
    await flush();
    assert.equal((windowListeners.get("beforeunload") || []).length, 1);

    // 初始干净状态：beforeunload 不阻止，标题无前缀
    assert.equal(store.state.editorDirty, false);
    assert.equal(globalThis.document.title, "字幕编辑 · TranslatedSubs");
    let unload = dispatchBeforeUnload();
    assert.equal(unload.prevented, false);
    assert.equal("returnValue" in unload.event, false);
    assert.deepEqual(unload.results, [false]);

    // 编辑文本进入 dirty：阻止 beforeunload、标题加前缀、且不重建当前行 DOM
    const firstRowBefore = nodes["#editorSubs"].children[0];
    const translatedArea = firstRowBefore.querySelector('[data-locale="translated"]');
    translatedArea.value = "你好（未保存）";
    await translatedArea.dispatch("input");

    assert.equal(nodes["#editorSubs"].children[0], firstRowBefore);
    assert.equal(store.state.editorDirty, true);
    assert.equal(nodes["#editorSave"].classList.contains("btn--accent"), true);
    assert.equal(globalThis.document.title, "• 字幕编辑 · TranslatedSubs");

    unload = dispatchBeforeUnload();
    assert.equal(unload.prevented, true);
    assert.equal(unload.event.returnValue, "");
    assert.deepEqual(unload.results, [true]);

    // 切去其他视图再通过 popstate 或 setView 返回，未保存标题前缀不被冲掉
    store.setView("tasks");
    assert.equal(globalThis.document.title, "• 任务 · TranslatedSubs");
    window.history.back();
    assert.equal(store.state.view, "editor");
    assert.equal(globalThis.document.title, "• 字幕编辑 · TranslatedSubs");

    store.setView("preview");
    assert.equal(globalThis.document.title, "• 视频预览 · TranslatedSubs");
    store.setView("editor");
    assert.equal(globalThis.document.title, "• 字幕编辑 · TranslatedSubs");

    // 保存失败时保留 dirty 与 beforeunload 保护
    failSave = true;
    await nodes["#editorSave"].dispatch("click");
    assert.equal(store.state.editorDirty, true);
    assert.equal(globalThis.document.title, "• 字幕编辑 · TranslatedSubs");
    assert.equal(dispatchBeforeUnload().prevented, true);

    // 保存成功后清除 dirty 与 beforeunload 保护
    failSave = false;
    await nodes["#editorSave"].dispatch("click");
    assert.equal(store.state.editorDirty, false);
    assert.equal(nodes["#editorSave"].classList.contains("btn--ghost"), true);
    assert.equal(globalThis.document.title, "字幕编辑 · TranslatedSubs");
    unload = dispatchBeforeUnload();
    assert.equal(unload.prevented, false);
    assert.equal("returnValue" in unload.event, false);

    // 再次编辑后切换任务：取消保留 dirty，确认放弃则清空 dirty
    const rowAfterSave = nodes["#editorSubs"].children[0];
    const taAfterSave = rowAfterSave.querySelector('[data-locale="translated"]');
    taAfterSave.value = "待放弃的修改";
    await taAfterSave.dispatch("input");
    assert.equal(store.state.editorDirty, true);

    confirmResult = false;
    await nodes["#editorList"].children[1].dispatch("click");
    assert.equal(store.state.editorDirty, true);
    assert.equal(dispatchBeforeUnload().prevented, true);

    confirmResult = true;
    await nodes["#editorList"].children[1].dispatch("click");
    await flush();
    assert.equal(store.state.editorDirty, false);
    assert.equal(globalThis.document.title, "字幕编辑 · TranslatedSubs");
    assert.equal(dispatchBeforeUnload().prevented, false);

    // 当前编辑任务被删除（包括在非 editor 视图下删除或列表清空）：自动解除 dirty 防止幽灵拦截
    const t2Row = nodes["#editorSubs"].children[0];
    const t2Area = t2Row.querySelector('[data-locale="translated"]');
    t2Area.value = "任务即将被删除";
    await t2Area.dispatch("input");
    assert.equal(store.state.editorDirty, true);

    store.setView("tasks");
    await store.deleteTask("t2");
    assert.equal(store.state.editorDirty, false);
    assert.equal(globalThis.document.title, "任务 · TranslatedSubs");
    assert.equal(dispatchBeforeUnload().prevented, false);

    // 切回 editor 删除最后一个候选任务（candidates 为空）也应保持干净
    store.setView("editor");
    await flush();
    const t1Row = nodes["#editorSubs"].children[0];
    const t1Area = t1Row.querySelector('[data-locale="translated"]');
    t1Area.value = "最后一个任务修改";
    await t1Area.dispatch("input");
    assert.equal(store.state.editorDirty, true);
    await store.deleteTask("t1");
    assert.equal(store.state.editorDirty, false);
    assert.equal(globalThis.document.title, "字幕编辑 · TranslatedSubs");
    assert.equal(dispatchBeforeUnload().prevented, false);

    // handleEditorBeforeUnload 直接调用校验
    assert.equal(handleEditorBeforeUnload(null), false);
  } finally {
    globalThis.confirm = prevConfirm;
    store.setEditorDirty(false);
    store.state.view = "tasks";
    store.state.tasks = [];
  }
});
