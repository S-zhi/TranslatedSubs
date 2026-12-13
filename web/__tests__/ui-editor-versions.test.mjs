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
      // 模拟 buildRow 内部生成的输入与文本域控件，供 ui-editor.js 事件与校验访问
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

function setupEditorDom() {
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
    "#editorSubs": makeElement("div", "editorSubs"),
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": makeElement("button", "editorSave"),
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };

  globalThis.document = {
    title: "字幕编辑",
    querySelector(selector) {
      return nodes[selector] || null;
    },
    createElement(tag) {
      return makeElement(tag);
    },
  };
  globalThis.requestAnimationFrame = (fn) => fn();

  return nodes;
}

const nodes = setupEditorDom();
const { state, setEditorDirty } = await import("../js/store.js");
const { Api } = await import("../js/api.js");
const { initEditor } = await import("../js/ui-editor.js");

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

test("editor renders version dropdown, switches versions with dirty guard, restores main, and refreshes on save", async (t) => {
  const getCalls = [];
  const saveCalls = [];
  let confirmResult = true;
  let confirmCount = 0;
  let failNextGet = false;

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = () => {
    confirmCount += 1;
    return confirmResult;
  };

  const docsByVersion = {
    "": {
      taskId: "t1",
      title: "Demo Video",
      burn: "hard",
      hasOriginal: true,
      hasTranslated: true,
      original: [{ id: "o_main", index: 1, start: 0, end: 1.5, text: "Hello main" }],
      translated: [{ id: "t_main", index: 1, start: 0, end: 1.5, text: "你好主字幕" }],
      currentVersion: null,
      versions: ["v1", "v2"],
    },
    v1: {
      taskId: "t1",
      title: "Demo Video",
      burn: "hard",
      hasOriginal: true,
      hasTranslated: true,
      original: [{ id: "o_v1", index: 1, start: 0, end: 1.5, text: "Hello v1" }],
      translated: [{ id: "t_v1", index: 1, start: 0, end: 1.5, text: "你好 v1" }],
      currentVersion: "v1",
      versions: ["v1", "v2"],
    },
  };

  t.mock.method(Api, "getSubtitles", async (taskId, version = null) => {
    getCalls.push({ taskId, version });
    if (failNextGet) {
      failNextGet = false;
      throw new Error("读取字幕失败：版本不存在");
    }
    const key = version || "";
    const doc = docsByVersion[key];
    return {
      ...doc,
      original: doc.original.map((e) => ({ ...e })),
      translated: doc.translated.map((e) => ({ ...e })),
      versions: [...doc.versions],
    };
  });

  let failNextSave = false;

  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    saveCalls.push({ taskId, ...payload });
    if (failNextSave) {
      failNextSave = false;
      throw new Error("保存字幕失败：状态冲突");
    }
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

  try {
    state.view = "editor";
    state.tasks = [{ id: "t1", title: "Demo Video", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true }];
    initEditor();
    await flush();

    // 1. 初始加载主字幕并渲染版本下拉项
    assert.deepEqual(getCalls, [{ taskId: "t1", version: null }]);
    const select = nodes["#editorVersionSelect"];
    assert.deepEqual(
      select.children.map((o) => ({ value: o.value, text: o.textContent })),
      [
        { value: "", text: "当前主字幕" },
        { value: "v1", text: "v1" },
        { value: "v2", text: "v2" },
      ],
    );
    assert.equal(select.value, "");
    assert.match(nodes["#editorSub"].textContent, /原文与译文对照编辑/);

    // 2. 切换加载 v1 版本
    nodes["#editorVersion"].value = "temp-draft";
    select.value = "v1";
    await select.dispatch("change");
    assert.deepEqual(getCalls[1], { taskId: "t1", version: "v1" });
    assert.equal(select.value, "v1");
    assert.equal(nodes["#editorVersion"].value, "");
    assert.match(nodes["#editorSub"].textContent, /当前查看历史版本：v1 · 清空版本号保存可恢复覆盖主字幕/);
    const firstRow = nodes["#editorSubs"].children[0];
    assert.equal(firstRow.querySelector('[data-locale="translated"]').value, "你好 v1");

    // 3. 有未保存修改时切换版本：取消则回滚选中值且不请求接口
    const translatedArea = firstRow.querySelector('[data-locale="translated"]');
    translatedArea.value = "你好 v1（已修改）";
    await translatedArea.dispatch("input");
    confirmResult = false;
    select.value = "";
    await select.dispatch("change");
    assert.equal(confirmCount, 1);
    assert.equal(select.value, "v1");
    assert.equal(getCalls.length, 2);

    // 4. 加载版本失败时回滚选中值并提示错误
    confirmResult = true;
    failNextGet = true;
    select.value = "v2";
    await select.dispatch("change");
    assert.equal(getCalls.length, 3);
    assert.equal(select.value, "v1");
    assert.match(nodes["#toast"].querySelector("span").textContent, /版本不存在/);

    // 5. 清空版本号保存：通过单次批量请求将当前历史版本恢复覆盖回主字幕，视图复位到当前主字幕
    nodes["#editorVersion"].value = "";
    await nodes["#editorSave"].dispatch("click");
    assert.equal(saveCalls.length, 1);
    assert.equal(saveCalls[0].version, null);
    assert.deepEqual(
      saveCalls[0].documents.map((d) => d.locale),
      ["original", "translated"],
    );
    assert.equal(saveCalls[0].documents[1].entries[0].text, "你好 v1（已修改）");
    assert.equal(select.value, "");
    assert.match(nodes["#editorSub"].textContent, /原文与译文对照编辑/);
    assert.match(nodes["#toast"].querySelector("span").textContent, /已将历史版本 v1 恢复并覆盖保存为主字幕/);
    assert.equal(state.editorDirty, false);

    // 6. 另存新版本 v3：无需刷新即合并进下拉框并保持排序
    nodes["#editorVersion"].value = "v3";
    await nodes["#editorSave"].dispatch("click");
    assert.equal(saveCalls.length, 2);
    assert.equal(saveCalls[1].version, "v3");
    assert.deepEqual(
      saveCalls[1].documents.map((d) => d.locale),
      ["original", "translated"],
    );
    assert.deepEqual(
      select.children.map((o) => o.value),
      ["", "v1", "v2", "v3"],
    );

    // 7. 批量保存失败时保留 dirty 状态并提示错误
    const mainRow = nodes["#editorSubs"].children[0];
    const mainTrans = mainRow.querySelector('[data-locale="translated"]');
    mainTrans.value = "失败前编辑";
    await mainTrans.dispatch("input");
    assert.equal(state.editorDirty, true);
    failNextSave = true;
    await nodes["#editorSave"].dispatch("click");
    assert.equal(saveCalls.length, 3);
    assert.equal(state.editorDirty, true);
    assert.match(nodes["#toast"].querySelector("span").textContent, /状态冲突/);
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});
