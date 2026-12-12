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
  computeVisibleRange,
  createVirtualSubList,
  ESTIMATED_ROW_HEIGHT,
} = await import("../js/ui-editor-virtual.js");

test("computeVisibleRange slices large datasets with accurate spacer heights", () => {
  const top = computeVisibleRange({
    totalCount: 2000,
    scrollTop: 0,
    viewportHeight: 600,
    defaultHeight: 136,
    overscan: 6,
  });
  assert.equal(top.startIndex, 0);
  assert.ok(top.endIndex < 20, `expected bounded initial window, got ${top.endIndex}`);
  assert.equal(top.topSpacerHeight, 0);
  assert.equal(top.totalHeight, 2000 * 136);
  assert.ok(top.bottomSpacerHeight > 0);

  const mid = computeVisibleRange({
    totalCount: 2000,
    scrollTop: 1000 * 136,
    viewportHeight: 600,
    defaultHeight: 136,
    overscan: 4,
  });
  assert.equal(mid.startIndex, 996);
  assert.ok(mid.endIndex > 1004 && mid.endIndex < 1020);
  assert.equal(mid.topSpacerHeight, 996 * 136);
  assert.equal(mid.topSpacerHeight + (mid.endIndex - mid.startIndex) * 136 + mid.bottomSpacerHeight, mid.totalHeight);
});

function makeClassList() {
  const set = new Set();
  return {
    add(...names) { names.forEach((n) => set.add(n)); },
    remove(...names) { names.forEach((n) => set.delete(n)); },
    toggle(n, force) {
      if (force === undefined) {
        if (set.has(n)) set.delete(n); else set.add(n);
      } else if (force) set.add(n); else set.delete(n);
    },
    contains(n) { return set.has(n); },
  };
}

function makeElement(tag = "div", id = "") {
  const listeners = {};
  const attrs = {};
  const node = {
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
    scrollTop: 0,
    clientHeight: 600,
    scrollHeight: 40,
    offsetHeight: ESTIMATED_ROW_HEIGHT,
    children: [],
    _innerHTML: "",
    _queryMap: {},
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startMatch = this._innerHTML.match(/data-field="start"[^>]*value="([^"]*)"/);
        const endMatch = this._innerHTML.match(/data-field="end"[^>]*value="([^"]*)"/);
        const numMatch = this._innerHTML.match(/class="subrow__num[^"]*"[^>]*>(\d+)</);
        const numBtn = makeElement("button");
        numBtn.textContent = numMatch ? numMatch[1] : "";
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
        const delBtn = makeElement("button");
        delBtn.dataset.op = "delete";
        const mergeBtn = makeElement("button");
        mergeBtn.dataset.op = "merge-next";
        const splitBtn = makeElement("button");
        splitBtn.dataset.op = "split";
        this._ops = [mergeBtn, splitBtn, delBtn];
        this._queryMap = {
          ".subrow__num": numBtn,
          '[data-field="start"]': startInput,
          '[data-field="end"]': endInput,
          '[data-locale="original"]': originalText,
          '[data-locale="translated"]': translatedText,
        };
        this._textareas = [originalText, translatedText];
      }
    },
    get innerHTML() { return this._innerHTML; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) await fn(event);
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    remove() {},
    closest() { return this._editorRoot || null; },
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
      if (selector === "[data-op]") return this._ops || [];
      return [];
    },
    scrollIntoView() {},
    get lastElementChild() { return this.children[this.children.length - 1] || null; },
  };
  return node;
}

test("editor renders 2000 entries incrementally and reuses unaffected row DOM nodes on delete/merge/split", async (t) => {
  const editorRoot = makeElement("div");
  const railEl = makeElement("aside");
  railEl._editorRoot = editorRoot;

  const subsContainer = makeElement("div", "editorSubs");
  let replaceCount = 0;
  const origReplace = subsContainer.replaceChildren.bind(subsContainer);
  subsContainer.replaceChildren = (...nodes) => {
    replaceCount += 1;
    origReplace(...nodes);
  };

  const nodes = {
    "#editorList": makeElement("div", "editorList"),
    "#editorHint": makeElement("span", "editorHint"),
    "#editorRailToggle": makeElement("button", "editorRailToggle"),
    "#editorTitle": makeElement("h2", "editorTitle"),
    "#editorSub": makeElement("span", "editorSub"),
    "#editorActions": makeElement("div", "editorActions"),
    "#editorVersionSelect": makeElement("select", "editorVersionSelect"),
    "#editorVersion": makeElement("input", "editorVersion"),
    "#editorSubs": subsContainer,
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": makeElement("button", "editorSave"),
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };

  const prevDoc = globalThis.document;
  const prevRaf = globalThis.requestAnimationFrame;
  globalThis.document = {
    title: "字幕编辑",
    querySelector(selector) { return nodes[selector] || null; },
    createElement(tag) { return makeElement(tag); },
  };
  globalThis.requestAnimationFrame = (fn) => fn();

  const { state } = await import("../js/store.js");
  const { Api } = await import("../js/api.js");
  const { initEditor } = await import("../js/ui-editor.js");

  const largeOriginal = Array.from({ length: 2000 }, (_, i) => ({
    id: `o_${i}`,
    index: i + 1,
    start: i * 2,
    end: i * 2 + 1.5,
    text: `Original line ${i + 1}`,
  }));
  const largeTranslated = Array.from({ length: 2000 }, (_, i) => ({
    id: `t_${i}`,
    index: i + 1,
    start: i * 2,
    end: i * 2 + 1.5,
    text: `译文第 ${i + 1} 行`,
  }));

  let savedPayloads = [];
  t.mock.method(Api, "getSubtitles", async () => ({
    taskId: "t_2000",
    title: "Long Video",
    burn: "hard",
    hasOriginal: true,
    hasTranslated: true,
    original: largeOriginal.map((e) => ({ ...e })),
    translated: largeTranslated.map((e) => ({ ...e })),
    currentVersion: null,
    versions: [],
  }));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    savedPayloads.push({ taskId, ...payload });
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
    state.tasks = [{ id: "t_2000", title: "Long Video", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true }];
    initEditor();
    await new Promise((r) => setTimeout(r, 0));

    // 首屏仅挂载有限窗口行数，远小于 2000
    const mountedInitial = subsContainer.querySelectorAll(".subrow");
    assert.ok(mountedInitial.length > 0 && mountedInitial.length < 30, `expected <30 mounted rows, got ${mountedInitial.length}`);
    assert.equal(replaceCount, 1);

    const row3Ref = mountedInitial[3];
    const row4Ref = mountedInitial[4];

    // 删除第 1 行（index 0）：第 3/4 行 DOM 引用保持复用且行号减 1
    await mountedInitial[0].querySelectorAll("[data-op]")[2].dispatch("click");
    const afterDelete = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterDelete[2], row3Ref);
    assert.equal(afterDelete[3], row4Ref);
    assert.equal(row3Ref.dataset.index, "2");
    assert.equal(row3Ref.querySelector(".subrow__num").textContent, "3");

    // 合并第 1 和第 2 行（index 0）：第 3 行（现 index 2）应前移到 index 1 且保持同一 DOM 引用
    await afterDelete[0].querySelectorAll("[data-op]")[0].dispatch("click");
    const afterMerge = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterMerge[1], row3Ref);
    assert.equal(row3Ref.dataset.index, "1");
    assert.equal(row3Ref.querySelector(".subrow__num").textContent, "2");

    // 拆分第 1 行（index 0）：原 index 1（row3Ref）应后移到 index 2 且保持同一 DOM 引用
    await afterMerge[0].querySelectorAll("[data-op]")[1].dispatch("click");
    const afterSplit = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterSplit[2], row3Ref);
    assert.equal(row3Ref.dataset.index, "2");
    assert.equal(row3Ref.querySelector(".subrow__num").textContent, "3");

    // 滚动离开视口前提交未触发 input 的文本修改（如 IME 合成中），再保存验证全量落盘
    const ta = afterSplit[0].querySelector('[data-locale="translated"]');
    ta.value = "未失去的IME草稿";
    subsContainer.scrollTop = 1000 * ESTIMATED_ROW_HEIGHT;
    await subsContainer.dispatch("scroll");
    const scrolledRows = subsContainer.querySelectorAll(".subrow");
    assert.ok(Number(scrolledRows[0].dataset.index) > 900);

    await nodes["#editorSave"].dispatch("click");
    assert.equal(savedPayloads.length, 1);
    const savedTranslated = savedPayloads[0].documents.find((doc) => doc.locale === "translated");
    assert.ok(savedTranslated);
    assert.equal(savedTranslated.entries[0].text, "未失去的IME草稿");
    assert.equal(savedTranslated.entries.length, 1999);
  } finally {
    globalThis.document = prevDoc;
    globalThis.requestAnimationFrame = prevRaf;
    state.view = "tasks";
    state.tasks = [];
  }
});

test("createVirtualSubList beforeUnmount preserves edits when scrolling", () => {
  const container = makeElement("div");
  const committed = [];
  const data = Array.from({ length: 100 }, (_, i) => ({ text: `row-${i}` }));

  const vlist = createVirtualSubList({
    container,
    buildRow(idx) {
      const r = makeElement("div");
      r.className = "subrow";
      r.dataset.index = String(idx);
      const ta = makeElement("textarea");
      ta.className = "subrow__text";
      ta.value = data[idx].text;
      r._textareas = [ta];
      return r;
    },
    syncRowIndex(r, nextIdx) {
      r.dataset.index = String(nextIdx);
    },
    beforeUnmount(r, idx) {
      const val = r.querySelectorAll(".subrow__text")[0].value;
      data[idx].text = val;
      committed.push({ idx, val });
    },
    createElement: makeElement,
    overscan: 2,
  });

  vlist.reset(100);
  const firstRow = vlist.getMountedRow(0);
  firstRow.querySelectorAll(".subrow__text")[0].value = "edited-0";

  container.scrollTop = 50 * ESTIMATED_ROW_HEIGHT;
  vlist.updateViewport();

  assert.equal(data[0].text, "edited-0");
  assert.ok(committed.some((c) => c.idx === 0 && c.val === "edited-0"));
});
