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

function isDescendantOf(node, ancestor) {
  let cur = node;
  while (cur) {
    if (cur === ancestor) return true;
    cur = cur.parentNode || null;
  }
  return false;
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
    parentNode: null,
    children: [],
    _detachCount: 0,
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
        numBtn.parentNode = this;
        const startInput = makeElement("input");
        startInput.value = startMatch ? startMatch[1] : "00:00.000";
        startInput.parentNode = this;
        const endInput = makeElement("input");
        endInput.value = endMatch ? endMatch[1] : "00:01.000";
        endInput.parentNode = this;
        const originalText = makeElement("textarea");
        originalText.dataset.locale = "original";
        originalText.className = "subrow__text";
        originalText.parentNode = this;
        const translatedText = makeElement("textarea");
        translatedText.dataset.locale = "translated";
        translatedText.className = "subrow__text";
        translatedText.parentNode = this;
        const delBtn = makeElement("button");
        delBtn.dataset.op = "delete";
        delBtn.parentNode = this;
        const mergeBtn = makeElement("button");
        mergeBtn.dataset.op = "merge-next";
        mergeBtn.parentNode = this;
        const splitBtn = makeElement("button");
        splitBtn.dataset.op = "split";
        splitBtn.parentNode = this;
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
    get childNodes() { return this.children; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) await fn(event);
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      this.children.push(child);
      child.parentNode = this;
      return child;
    },
    insertBefore(child, refNode) {
      if (child.parentNode) child.parentNode.removeChild(child);
      if (refNode === null || refNode === undefined) {
        this.children.push(child);
      } else {
        const idx = this.children.indexOf(refNode);
        if (idx < 0) throw new Error("Reference node is not a child of this node");
        this.children.splice(idx, 0, child);
      }
      child.parentNode = this;
      return child;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx < 0) throw new Error("Child node is not a child of this node");
      this.children.splice(idx, 1);
      child.parentNode = null;
      child._detachCount += 1;
      if (globalThis.document && isDescendantOf(globalThis.document.activeElement, child)) {
        globalThis.document.activeElement = null;
      }
      return child;
    },
    append(...nodes) {
      for (const child of nodes) this.appendChild(child);
    },
    replaceChildren(...nodes) {
      for (const existing of [...this.children]) {
        this.removeChild(existing);
      }
      for (const child of nodes) {
        this.appendChild(child);
      }
    },
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    },
    focus() {
      if (globalThis.document) globalThis.document.activeElement = this;
    },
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

    // 首屏仅挂载有限窗口行数，远小于 2000，且不通过 replaceChildren 重建容器
    const mountedInitial = subsContainer.querySelectorAll(".subrow");
    assert.ok(mountedInitial.length > 0 && mountedInitial.length < 30, `expected <30 mounted rows, got ${mountedInitial.length}`);
    assert.equal(replaceCount, 0);

    const row3Ref = mountedInitial[3];
    const row4Ref = mountedInitial[4];

    // 删除第 1 行（index 0）：第 3/4 行 DOM 引用保持复用且全程未从 DOM 脱离
    await mountedInitial[0].querySelectorAll("[data-op]")[2].dispatch("click");
    const afterDelete = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterDelete[2], row3Ref);
    assert.equal(afterDelete[3], row4Ref);
    assert.equal(row3Ref._detachCount, 0);
    assert.equal(row4Ref._detachCount, 0);
    assert.equal(row3Ref.dataset.index, "2");
    assert.equal(row3Ref.querySelector(".subrow__num").textContent, "3");

    // 合并第 1 和第 2 行（index 0）：第 3 行（现 index 2）应前移到 index 1 且保持挂载
    await afterDelete[0].querySelectorAll("[data-op]")[0].dispatch("click");
    const afterMerge = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterMerge[1], row3Ref);
    assert.equal(row3Ref._detachCount, 0);
    assert.equal(row3Ref.dataset.index, "1");
    assert.equal(row3Ref.querySelector(".subrow__num").textContent, "2");

    // 拆分第 1 行（index 0）：原 index 1（row3Ref）应后移到 index 2 且保持挂载
    await afterMerge[0].querySelectorAll("[data-op]")[1].dispatch("click");
    const afterSplit = subsContainer.querySelectorAll(".subrow");
    assert.equal(afterSplit[2], row3Ref);
    assert.equal(row3Ref._detachCount, 0);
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

test("createVirtualSubList keeps retained rows attached and preserves focus during incremental scrolling", () => {
  const prevDoc = globalThis.document;
  globalThis.document = { activeElement: null };

  const container = makeElement("div", "editorSubs");
  let replaceChildrenCalls = 0;
  const removedNodes = [];
  const insertedNodes = [];
  const appendedNodes = [];

  const origReplace = container.replaceChildren.bind(container);
  container.replaceChildren = (...nodes) => {
    replaceChildrenCalls += 1;
    return origReplace(...nodes);
  };
  const origRemoveChild = container.removeChild.bind(container);
  container.removeChild = (child) => {
    removedNodes.push(child);
    return origRemoveChild(child);
  };
  const origInsertBefore = container.insertBefore.bind(container);
  container.insertBefore = (child, refNode) => {
    insertedNodes.push(child);
    return origInsertBefore(child, refNode);
  };
  const origAppendChild = container.appendChild.bind(container);
  container.appendChild = (child) => {
    appendedNodes.push(child);
    return origAppendChild(child);
  };

  try {
    const vlist = createVirtualSubList({
      container,
      buildRow(idx) {
        const row = makeElement("div");
        row.className = "subrow";
        row.dataset.index = String(idx);
        const ta = makeElement("textarea");
        ta.className = "subrow__text";
        ta.value = `row-${idx}`;
        ta.parentNode = row;
        row._textareas = [ta];
        return row;
      },
      syncRowIndex(row, nextIdx) {
        row.dataset.index = String(nextIdx);
      },
      createElement: makeElement,
      overscan: 2,
    });

    vlist.reset(100);
    const initialRange = vlist.getRange();
    assert.equal(initialRange.startIndex, 0);
    assert.ok(initialRange.endIndex >= 7);

    // 聚焦第 5 行中的 textarea（该行在接下来的小幅上下滚动中保持在窗口内）
    const focusedRow = vlist.getMountedRow(5);
    const focusedTextarea = focusedRow.querySelectorAll(".subrow__text")[0];
    focusedTextarea.focus();
    assert.equal(globalThis.document.activeElement, focusedTextarea);

    const retainedBeforeDown = new Map();
    for (let i = 2; i < initialRange.endIndex; i += 1) {
      retainedBeforeDown.set(i, vlist.getMountedRow(i));
    }

    // 清空挂载记录，开始向下增量滚动（触发 topSpacer 出现、顶部行离开、底部新行进入）
    removedNodes.length = 0;
    insertedNodes.length = 0;
    appendedNodes.length = 0;

    container.scrollTop = 4 * ESTIMATED_ROW_HEIGHT;
    const afterDown1 = vlist.updateViewport();
    assert.ok(afterDown1.startIndex === 2 && afterDown1.endIndex > initialRange.endIndex);
    assert.equal(replaceChildrenCalls, 0);

    for (const [idx, row] of retainedBeforeDown.entries()) {
      assert.equal(vlist.getMountedRow(idx), row);
      assert.equal(row.parentNode, container);
      assert.equal(row._detachCount, 0, `retained row ${idx} should not be detached`);
      assert.equal(removedNodes.includes(row), false, `retained row ${idx} should not be removed`);
      assert.equal(insertedNodes.includes(row), false, `retained row ${idx} should not be reinserted`);
      assert.equal(appendedNodes.includes(row), false, `retained row ${idx} should not be reappended`);
    }
    assert.equal(globalThis.document.activeElement, focusedTextarea);

    // 验证 DOM 子节点顺序严格为 [topSpacer, rows..., bottomSpacer]
    const down1Children = container.children;
    assert.ok(down1Children[0].className.includes("editor__spacer--top"));
    assert.ok(down1Children.at(-1).className.includes("editor__spacer--bottom"));
    assert.deepEqual(
      down1Children.slice(1, -1).map((r) => Number(r.dataset.index)),
      Array.from({ length: afterDown1.endIndex - afterDown1.startIndex }, (_, k) => afterDown1.startIndex + k),
    );

    // 继续向下滚动 1 行（保持 topSpacer/bottomSpacer 都在）再向上滚回顶部（topSpacer 消失）
    removedNodes.length = 0;
    insertedNodes.length = 0;
    appendedNodes.length = 0;
    container.scrollTop = 5 * ESTIMATED_ROW_HEIGHT;
    vlist.updateViewport();
    assert.equal(focusedRow._detachCount, 0);
    assert.equal(insertedNodes.includes(focusedRow), false);
    assert.equal(globalThis.document.activeElement, focusedTextarea);

    removedNodes.length = 0;
    insertedNodes.length = 0;
    appendedNodes.length = 0;
    container.scrollTop = 0;
    const afterBackTop = vlist.updateViewport();
    assert.equal(afterBackTop.startIndex, 0);
    assert.equal(afterBackTop.topSpacerHeight, 0);
    assert.equal(replaceChildrenCalls, 0);
    assert.equal(focusedRow._detachCount, 0);
    assert.equal(insertedNodes.includes(focusedRow), false);
    assert.equal(globalThis.document.activeElement, focusedTextarea);
    assert.equal(container.children[0].className.includes("editor__spacer--top"), false);
    assert.deepEqual(
      container.children.slice(0, -1).map((r) => Number(r.dataset.index)),
      Array.from({ length: afterBackTop.endIndex }, (_, k) => k),
    );

    // refreshRow 更新相邻行时也不应使聚焦行脱离 DOM
    vlist.refreshRow(4);
    assert.equal(focusedRow._detachCount, 0);
    assert.equal(globalThis.document.activeElement, focusedTextarea);
  } finally {
    globalThis.document = prevDoc;
  }
});

test("editor preserves untouched differing original and translated timestamps across scrolling, text edits, and single-field timing edits", async (t) => {
  const editorRoot = makeElement("div");
  const railEl = makeElement("aside");
  railEl._editorRoot = editorRoot;

  const subsContainer = makeElement("div", "editorSubs");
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
    activeElement: null,
    querySelector(selector) { return nodes[selector] || null; },
    createElement(tag) { return makeElement(tag); },
  };
  globalThis.requestAnimationFrame = (fn) => fn();

  const { state, setEditorDirty } = await import("../js/store.js");
  const { Api } = await import("../js/api.js");
  const { initEditor } = await import("../js/ui-editor.js");

  // 构造原文与译文时间戳存在差异的大文档（含复现值 2002.25 vs 2002）
  const total = 1050;
  const originalEntries = Array.from({ length: total }, (_, i) => ({
    id: `o_${i}`,
    index: i + 1,
    start: i === 0 || i === 1001 ? 2002.25 : i * 2 + 0.25,
    end: i === 0 || i === 1001 ? 2004.75 : i * 2 + 1.75,
    text: `Original ${i}`,
  }));
  const translatedEntries = Array.from({ length: total }, (_, i) => ({
    id: `t_${i}`,
    index: i + 1,
    start: i === 0 || i === 1001 ? 2002 : i * 2,
    end: i === 0 || i === 1001 ? 2004.5 : i * 2 + 1.5,
    text: `译文 ${i}`,
  }));

  const savedBatches = [];
  t.mock.method(Api, "getSubtitles", async () => ({
    taskId: "t_timing_diff",
    title: "Timing Diff Video",
    burn: "hard",
    hasOriginal: true,
    hasTranslated: true,
    original: originalEntries.map((e) => ({ ...e })),
    translated: translatedEntries.map((e) => ({ ...e })),
    currentVersion: null,
    versions: [],
  }));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    savedBatches.push({ taskId, ...payload });
    const items = payload.documents.map((doc) => ({
      ok: true,
      taskId,
      locale: doc.locale,
      path: `${doc.locale}.srt`,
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
    state.tasks = [{ id: "t_timing_diff", title: "Timing Diff Video", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true }];
    initEditor();
    await new Promise((r) => setTimeout(r, 0));

    // 1. 仅滚动经过未修改行并直接保存：原文与译文各自不同的时间戳必须完整保留，且不应误触发 dirty
    subsContainer.scrollTop = 1001 * ESTIMATED_ROW_HEIGHT;
    await subsContainer.dispatch("scroll");
    assert.equal(state.editorDirty, false);

    await nodes["#editorSave"].dispatch("click");
    assert.equal(savedBatches.length, 1);
    const batch1Orig = savedBatches[0].documents.find((d) => d.locale === "original").entries;
    const batch1Trans = savedBatches[0].documents.find((d) => d.locale === "translated").entries;

    // 已滚动卸载的行 0、当前挂载的行 1001、从未挂载的行 500 都必须保留原样
    assert.equal(batch1Orig[0].start, 2002.25);
    assert.equal(batch1Orig[0].end, 2004.75);
    assert.equal(batch1Trans[0].start, 2002);
    assert.equal(batch1Trans[0].end, 2004.5);

    assert.equal(batch1Orig[1001].start, 2002.25);
    assert.equal(batch1Orig[1001].end, 2004.75);
    assert.equal(batch1Trans[1001].start, 2002);
    assert.equal(batch1Trans[1001].end, 2004.5);

    assert.equal(batch1Orig[500].start, 1000.25);
    assert.equal(batch1Orig[500].end, 1001.75);
    assert.equal(batch1Trans[500].start, 1000);
    assert.equal(batch1Trans[500].end, 1001.5);

    // 滚回顶部对不同编辑场景进行验证
    subsContainer.scrollTop = 0;
    await subsContainer.dispatch("scroll");
    const topRows = subsContainer.querySelectorAll(".subrow");

    // 2. 仅编辑文本（行 1 触发 input，行 2 仅改 value 模拟 IME 合成中滚动）：两侧原有时间戳都保持不变
    const row1TransTa = topRows[1].querySelector('[data-locale="translated"]');
    row1TransTa.value = "译文 1（仅改文本）";
    await row1TransTa.dispatch("input");

    const row2OrigTa = topRows[2].querySelector('[data-locale="original"]');
    row2OrigTa.value = "Original 2 (IME draft)";

    // 3. 仅编辑 start（行 3 触发 input+change；行 4 仅触发 input 不失焦，靠滚动卸载提交）：
    //    两个 locale 的 start 更新，但各自原有的 end 均保持不变
    const row3Start = topRows[3].querySelector('[data-field="start"]');
    row3Start.value = "00:05.500";
    await row3Start.dispatch("input");
    await row3Start.dispatch("change");

    const row4Start = topRows[4].querySelector('[data-field="start"]');
    row4Start.value = "00:07.500";
    await row4Start.dispatch("input");

    // 4. 仅编辑 end（行 5 触发 input+change）：两个 locale 的 end 更新，但各自原有的 start 均保持不变
    const row5End = topRows[5].querySelector('[data-field="end"]');
    row5End.value = "00:12.250";
    await row5End.dispatch("input");
    await row5End.dispatch("change");

    // 5. 同时编辑 start 与 end（行 6）：两个 locale 同时同步新的 start 与 end
    const row6Start = topRows[6].querySelector('[data-field="start"]');
    const row6End = topRows[6].querySelector('[data-field="end"]');
    row6Start.value = "00:11.800";
    await row6Start.dispatch("input");
    row6End.value = "00:14.200";
    await row6End.dispatch("input");
    await row6End.dispatch("change");

    // 滚离顶部触发行 0..6 卸载提交，并对当前已挂载的行 1002 仅触发 start input（不失焦也不滚离）直接保存
    subsContainer.scrollTop = 1001 * ESTIMATED_ROW_HEIGHT;
    await subsContainer.dispatch("scroll");
    const row1002 = subsContainer.querySelectorAll(".subrow").find((r) => r.dataset.index === "1002");
    assert.ok(row1002);
    const row1002Start = row1002.querySelector('[data-field="start"]');
    row1002Start.value = "33:23.500";
    await row1002Start.dispatch("input");

    await nodes["#editorSave"].dispatch("click");

    assert.equal(savedBatches.length, 2);
    const orig = savedBatches[1].documents.find((d) => d.locale === "original").entries;
    const trans = savedBatches[1].documents.find((d) => d.locale === "translated").entries;

    // 行 0 未动
    assert.equal(orig[0].start, 2002.25);
    assert.equal(orig[0].end, 2004.75);
    assert.equal(trans[0].start, 2002);
    assert.equal(trans[0].end, 2004.5);

    // 行 1/2 仅改文本，两侧原时间戳完好
    assert.equal(trans[1].text, "译文 1（仅改文本）");
    assert.equal(orig[1].start, 2.25);
    assert.equal(orig[1].end, 3.75);
    assert.equal(trans[1].start, 2);
    assert.equal(trans[1].end, 3.5);

    assert.equal(orig[2].text, "Original 2 (IME draft)");
    assert.equal(orig[2].start, 4.25);
    assert.equal(orig[2].end, 5.75);
    assert.equal(trans[2].start, 4);
    assert.equal(trans[2].end, 5.5);

    // 行 3 仅改 start (input+change)，保留各自原 end
    assert.equal(orig[3].start, 5.5);
    assert.equal(orig[3].end, 7.75);
    assert.equal(trans[3].start, 5.5);
    assert.equal(trans[3].end, 7.5);

    // 行 4 仅改 start (仅 input 未 change，随卸载提交)，保留各自原 end
    assert.equal(orig[4].start, 7.5);
    assert.equal(orig[4].end, 9.75);
    assert.equal(trans[4].start, 7.5);
    assert.equal(trans[4].end, 9.5);

    // 行 5 仅改 end，保留各自原 start
    assert.equal(orig[5].start, 10.25);
    assert.equal(orig[5].end, 12.25);
    assert.equal(trans[5].start, 10);
    assert.equal(trans[5].end, 12.25);

    // 行 6 同时修改 start 与 end
    assert.equal(orig[6].start, 11.8);
    assert.equal(orig[6].end, 14.2);
    assert.equal(trans[6].start, 11.8);
    assert.equal(trans[6].end, 14.2);

    // 当前挂载的行 1002 仅改 start（未触发 change 直接保存），保留各自原 end，且保存后清 dirty
    assert.equal(orig[1002].start, 2003.5);
    assert.equal(orig[1002].end, 2005.75);
    assert.equal(trans[1002].start, 2003.5);
    assert.equal(trans[1002].end, 2005.5);
    assert.equal(state.editorDirty, false);
  } finally {
    globalThis.document = prevDoc;
    globalThis.requestAnimationFrame = prevRaf;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});
