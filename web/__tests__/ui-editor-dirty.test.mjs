import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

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

function dispatchWindowEvent(name, event = {}) {
  return (windowListeners.get(name) || []).map((fn) => fn(event));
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
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    if (failSave) throw new Error("保存接口失败");
    const items = payload.documents.map((doc) => ({
      ok: true,
      taskId,
      locale: doc.locale,
      path: payload.version ? `${doc.locale}.${payload.version}.srt` : `${doc.locale}.srt`,
      count: doc.entries.length,
    }));
    return {
      ok: true,
      taskId,
      items,
      count: items.reduce((sum, item) => sum + item.count, 0),
    };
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

test("main.js binds store lifecycle cleanup to pagehide instead of beforeunload", async () => {
  const source = await readFile(new URL("../js/main.js", import.meta.url), "utf8");
  const names = [...source.matchAll(/import \{([^}]+)\} from [^;]+;/g)]
    .flatMap((match) => match[1].split(",").map((name) => name.trim()));
  const executable = source.replace(/import \{[^}]+\} from [^;]+;/g, "");

  const registeredEvents = [];
  const calls = [];
  const fakeWin = {
    addEventListener(type, fn) {
      registeredEvents.push({ type, fn });
    },
    removeEventListener() {},
  };
  const fakeDoc = {
    body: { dataset: {} },
    addEventListener() {},
    querySelector() { return null; },
  };

  const context = Object.fromEntries(names.map((name) => [name, (...args) => calls.push({ name, args })]));
  context.isDesktop = () => false;
  context.Api = { base: "http://localhost:8000" };
  context.window = fakeWin;
  context.document = fakeDoc;
  context.CSS = { escape: (value) => value };
  context.requestAnimationFrame = (fn) => fn();
  context.setTimeout = () => 0;

  vm.runInNewContext(executable, context);

  assert.equal(
    registeredEvents.some((entry) => entry.type === "beforeunload"),
    false,
    "main.js must not register beforeunload cleanup listeners that break cancelled unloads",
  );
  const lifecycleCall = calls.find((entry) => entry.name === "bindStoreLifecycle");
  assert.ok(lifecycleCall, "main.js must bind store lifecycle cleanup");
  assert.equal(lifecycleCall.args[0], fakeWin);
});

test("cancelled beforeunload preserves active task progress subscriptions while pagehide stops them", async (t) => {
  const eventSources = [];
  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.readyState = 1;
      this.closeCalls = 0;
      this.listeners = new Map();
      this.onmessage = null;
      this.onerror = null;
      eventSources.push(this);
    }
    addEventListener(type, fn) {
      this.listeners.set(type, fn);
    }
    removeEventListener(type) {
      this.listeners.delete(type);
    }
    close() {
      this.closeCalls += 1;
      this.readyState = 2;
    }
    emit(event, data) {
      const payload = { data: JSON.stringify(data) };
      if (event === "message") {
        this.onmessage?.(payload);
      } else {
        this.listeners.get(event)?.(payload);
      }
    }
  }

  const prevEventSource = globalThis.EventSource;
  globalThis.EventSource = FakeEventSource;

  let listTasksCalls = 0;
  let serverTasks = [
    { id: "t1", title: "Video One", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
    { id: "t_run_1", title: "Running Task 1", status: "DOWNLOADING", progress: 20, targetLang: "zh-CN", burn: "hard", needSubtitle: true },
  ];

  t.mock.method(Api, "listTasks", async () => {
    listTasksCalls += 1;
    return serverTasks.map((task) => ({ ...task }));
  });
  t.mock.method(Api, "createTask", async (payload) => ({
    id: payload.id,
    title: payload.title,
    status: "PENDING",
    progress: 0,
    targetLang: "zh-CN",
    burn: "hard",
    needSubtitle: true,
  }));
  t.mock.method(Api, "getSubtitles", async (taskId) => ({
    taskId,
    title: "Video One",
    burn: "hard",
    hasOriginal: true,
    hasTranslated: true,
    original: [{ id: "o1", index: 1, start: 0, end: 2, text: "Hello" }],
    translated: [{ id: "tr1", index: 1, start: 0, end: 2, text: "你好" }],
    currentVersion: null,
    versions: [],
  }));
  t.mock.method(Api, "deleteTask", async () => ({ ok: true }));

  let unbindLifecycle = () => {};
  try {
    // 幂等绑定：重复调用 bindStoreLifecycle 不会重复注册 pagehide / pageshow
    unbindLifecycle = store.bindStoreLifecycle(window);
    unbindLifecycle = store.bindStoreLifecycle(window);
    assert.equal((windowListeners.get("pagehide") || []).length, 1);
    assert.equal((windowListeners.get("pageshow") || []).length, 1);

    store.setView("editor");
    initEditor();
    await store.loadTasks();
    await flush();

    // 确认活跃任务 t_run_1 已建立 SSE 进度订阅
    const esRun1 = eventSources.find((es) => es.url.includes("/api/tasks/t_run_1/stream"));
    assert.ok(esRun1);
    assert.equal(esRun1.readyState, 1);
    assert.equal(esRun1.closeCalls, 0);

    // 编辑字幕使页面进入 dirty 状态
    const firstRow = nodes["#editorSubs"].children[0];
    const translatedArea = firstRow.querySelector('[data-locale="translated"]');
    translatedArea.value = "未保存的字幕编辑";
    await translatedArea.dispatch("input");
    assert.equal(store.state.editorDirty, true);

    // 尝试刷新/关闭标签页，用户在确认框中选择「留在此页」（仅触发 beforeunload，不触发 pagehide）
    const unload = dispatchBeforeUnload();
    assert.equal(unload.prevented, true);
    assert.equal(unload.event.returnValue, "");

    // 活跃任务的进度订阅必须保持开启，不能被 stopAll 关闭
    assert.equal(esRun1.readyState, 1);
    assert.equal(esRun1.closeCalls, 0);

    // 留在页面后，活跃任务继续接收进度更新和完成事件
    esRun1.emit("message", { id: "t_run_1", status: "TRANSCRIBING", progress: 65 });
    let tracked = store.state.tasks.find((task) => task.id === "t_run_1");
    assert.equal(tracked.status, "TRANSCRIBING");
    assert.equal(tracked.progress, 65);

    esRun1.emit("end", { id: "t_run_1", status: "SUCCESS", progress: 100 });
    tracked = store.state.tasks.find((task) => task.id === "t_run_1");
    assert.equal(tracked.status, "SUCCESS");
    assert.equal(tracked.progress, 100);
    assert.equal(esRun1.readyState, 2);

    // 再启动一个活跃任务，验证实际离页（pagehide）会正确关闭所有订阅且不再接收更新
    await store.createTask({ id: "t_run_2", title: "Running Task 2" });
    const esRun2 = eventSources.find((es) => es.url.includes("/api/tasks/t_run_2/stream"));
    assert.ok(esRun2);
    assert.equal(esRun2.readyState, 1);
    assert.equal(esRun2.closeCalls, 0);

    dispatchWindowEvent("pagehide", { persisted: false });
    assert.equal(esRun2.readyState, 2);
    assert.equal(esRun2.closeCalls, 1);

    // 关闭后即使连接残留消息或触发 onerror 也不会再更新状态或重连
    const countBeforeError = eventSources.length;
    esRun2.emit("message", { id: "t_run_2", status: "DOWNLOADING", progress: 50 });
    esRun2.onerror?.();
    const tracked2 = store.state.tasks.find((task) => task.id === "t_run_2");
    assert.equal(tracked2.status, "PENDING");
    assert.equal(eventSources.length, countBeforeError);

    // bfcache 场景：非 persisted 的 pageshow 不重复加载；persisted 的 pageshow 重新加载并恢复活跃订阅
    const loadsBeforeShow = listTasksCalls;
    dispatchWindowEvent("pageshow", { persisted: false });
    await flush();
    assert.equal(listTasksCalls, loadsBeforeShow);

    serverTasks = [
      { id: "t1", title: "Video One", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t_run_2", title: "Running Task 2", status: "DOWNLOADING", progress: 40, targetLang: "zh-CN", burn: "hard", needSubtitle: true },
    ];
    dispatchWindowEvent("pageshow", { persisted: true });
    await flush();
    assert.equal(listTasksCalls, loadsBeforeShow + 1);
    const esRun2Resumed = [...eventSources].reverse().find((es) => es.url.includes("/api/tasks/t_run_2/stream"));
    assert.ok(esRun2Resumed && esRun2Resumed !== esRun2);
    assert.equal(esRun2Resumed.readyState, 1);

    // 再次 pagehide 关闭恢复后的订阅
    dispatchWindowEvent("pagehide", { persisted: false });
    assert.equal(esRun2Resumed.readyState, 2);
  } finally {
    unbindLifecycle();
    store.stopAll();
    if (store.state.tasks.some((task) => task.id === "t1")) {
      await store.deleteTask("t1");
    }
    store.setEditorDirty(false);
    store.state.view = "tasks";
    store.state.tasks = [];
    if (prevEventSource === undefined) delete globalThis.EventSource;
    else globalThis.EventSource = prevEventSource;
  }
});
