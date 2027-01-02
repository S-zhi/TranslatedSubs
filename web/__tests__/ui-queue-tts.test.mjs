import { test } from "node:test";
import assert from "node:assert/strict";

class MockClassList {
  constructor(el) {
    this.el = el;
  }
  _set() {
    return new Set(this.el.className.split(/\s+/).filter(Boolean));
  }
  _sync(set) {
    this.el.className = [...set].join(" ");
  }
  add(...names) {
    const set = this._set();
    names.forEach((n) => set.add(n));
    this._sync(set);
  }
  remove(...names) {
    const set = this._set();
    names.forEach((n) => set.delete(n));
    this._sync(set);
  }
  toggle(name, force) {
    const set = this._set();
    const shouldAdd = force === undefined ? !set.has(name) : Boolean(force);
    if (shouldAdd) set.add(name);
    else set.delete(name);
    this._sync(set);
    return shouldAdd;
  }
  contains(name) {
    return this._set().has(name);
  }
}

function parseSimpleHtml(html, parent) {
  parent.children = [];
  const tokenRe = /<([a-z0-9]+)([^>]*)>|<\/([a-z0-9]+)>/gi;
  const stack = [parent];
  let match;
  while ((match = tokenRe.exec(html)) !== null) {
    if (match[3]) {
      if (stack.length > 1) stack.pop();
      continue;
    }
    const tagName = match[1];
    const attrsStr = match[2] || "";
    const node = createMockElement(tagName);
    const attrRe = /([a-z0-9_-]+)(?:="([^"]*)")?/gi;
    let attrMatch;
    while ((attrMatch = attrRe.exec(attrsStr)) !== null) {
      const [, name, value = ""] = attrMatch;
      if (name === "class") node.className = value;
      else if (name.startsWith("data-")) {
        const camel = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        node.dataset[camel] = value;
      } else {
        node.attributes.set(name, value);
      }
    }
    stack[stack.length - 1].append(node);
    if (!attrsStr.trim().endsWith("/")) {
      stack.push(node);
    }
  }
}

function matchesSelector(node, selector) {
  if (!node || typeof node !== "object") return false;
  if (selector === "[data-track]") return Boolean(node.dataset?.track);
  const attrTrack = selector.match(/^\[data-track="([^"]+)"\]$/);
  if (attrTrack) return node.dataset?.track === attrTrack[1];
  const parts = selector.trim().split(/\s+/);
  const last = parts[parts.length - 1];
  const checkSingle = (el, sel) => {
    if (sel.startsWith(".")) {
      return el.classList?.contains(sel.slice(1));
    }
    return el.tagName?.toLowerCase() === sel.toLowerCase();
  };
  if (parts.length === 1) return checkSingle(node, last);
  if (!checkSingle(node, last)) return false;
  let cur = node.parentNode;
  for (let i = parts.length - 2; i >= 0; i--) {
    while (cur && !checkSingle(cur, parts[i])) cur = cur.parentNode;
    if (!cur) return false;
    cur = cur.parentNode;
  }
  return true;
}

function createMockElement(tagName) {
  let _innerHTML = "";
  const el = {
    tagName: tagName.toLowerCase(),
    className: "",
    dataset: {},
    style: {},
    attributes: new Map(),
    listeners: new Map(),
    children: [],
    parentNode: null,
    textContent: "",
    title: "",
    disabled: false,
    src: "",
    controls: false,
    preload: "",
    set innerHTML(val) {
      _innerHTML = String(val);
      parseSimpleHtml(_innerHTML, el);
    },
    get innerHTML() {
      return _innerHTML;
    },
    setAttribute(k, v) {
      this.attributes.set(k, String(v));
      if (k.startsWith("data-")) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[camel] = String(v);
      }
    },
    getAttribute(k) {
      return this.attributes.get(k) ?? null;
    },
    addEventListener(type, fn) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(fn);
    },
    append(...nodes) {
      for (const n of nodes) {
        if (!n) continue;
        n.parentNode = this;
        this.children.push(n);
      }
    },
    replaceChildren(...nodes) {
      this.children.forEach((c) => { c.parentNode = null; });
      this.children = [];
      this.append(...nodes);
    },
    insertBefore(node, ref) {
      const prevIdx = this.children.indexOf(node);
      if (prevIdx >= 0) this.children.splice(prevIdx, 1);
      node.parentNode = this;
      if (!ref) {
        this.children.push(node);
        return;
      }
      const idx = this.children.indexOf(ref);
      if (idx < 0) this.children.push(node);
      else this.children.splice(idx, 0, node);
    },
    remove() {
      if (!this.parentNode) return;
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) this.parentNode.children.splice(idx, 1);
      this.parentNode = null;
    },
    contains(target) {
      if (this === target) return true;
      return this.children.some((c) => c.contains?.(target));
    },
    closest(selector) {
      let cur = this;
      while (cur) {
        if (matchesSelector(cur, selector)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelectorAll(selector) {
      const out = [];
      const walk = (node) => {
        for (const child of node.children || []) {
          if (matchesSelector(child, selector)) out.push(child);
          walk(child);
        }
      };
      walk(this);
      return out;
    },
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] || null;
    },
  };
  el.classList = new MockClassList(el);
  return el;
}

const listEl = createMockElement("div");
const previewStageEl = createMockElement("div");
const previewListEl = createMockElement("div");
const eventSources = [];
const openedUrls = [];

class MockEventSource {
  constructor(url) {
    this.url = url;
    this.listeners = new Map();
    this.closed = false;
    this.onmessage = null;
    this.onerror = null;
    eventSources.push(this);
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  emitMessage(data) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
  emitNamed(type, data) {
    for (const fn of this.listeners.get(type) || []) {
      fn({ data: JSON.stringify(data) });
    }
  }
  close() {
    this.closed = true;
  }
}

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000", API_TIMEOUT_MS: 15000 },
  localStorage: { getItem: () => null },
  open: (url, target) => openedUrls.push({ url, target }),
};
globalThis.document = {
  createElement: (tag) => createMockElement(tag),
  createDocumentFragment: () => createMockElement("fragment"),
  querySelector: (selector) => {
    if (selector === "#taskList") return listEl;
    if (selector === "#previewStage") return previewStageEl;
    if (selector === "#previewList") return previewListEl;
    return null;
  },
  dispatchEvent() {},
};
globalThis.CustomEvent = class {
  constructor(type, init) {
    this.type = type;
    this.detail = init?.detail;
  }
};
globalThis.EventSource = MockEventSource;

const { initQueue } = await import("../js/ui-queue.js");
const { initPreview } = await import("../js/ui-preview.js");
const { loadTasks, retryTask, setPreviewId, setView, state, stopAll } = await import("../js/store.js");

initQueue({ listSelector: "#taskList" });
initPreview();

function baseTask(overrides = {}) {
  return {
    id: "task_tts_1",
    url: "https://example.com/video",
    title: "Kokoro Demo",
    sourceLang: "en",
    targetLang: "zh-CN",
    mode: "bilingual",
    burn: "soft",
    model: "small",
    needSubtitle: true,
    ttsEnabled: true,
    ttsStatus: "PENDING",
    ttsError: null,
    status: "PENDING",
    progress: 0,
    outputs: null,
    taskOrigin: "web",
    ...overrides,
  };
}

function rowMetaTexts(row) {
  return row.querySelector(".qrow__meta").children.map((c) => c.textContent);
}

function rowActionLabels(row) {
  return row.querySelector(".qrow__actions").children.map((c) => c.getAttribute("aria-label"));
}

function jsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  };
}

test("SSE end with ttsStatus=SUCCESS refreshes queue meta, download button, and preview dubbed track", async () => {
  eventSources.length = 0;
  openedUrls.length = 0;
  setView("tasks");
  globalThis.fetch = async () => jsonResponse([baseTask()]);

  await loadTasks();
  assert.equal(eventSources.length, 1);

  const row = listEl.children[0];
  assert.ok(rowMetaTexts(row).includes("配音中"));
  assert.ok(!rowActionLabels(row).includes("下载配音视频"));

  // SSE 中间事件进入配音阶段
  eventSources[0].emitMessage({
    id: "task_tts_1",
    status: "DUBBING",
    progress: 98,
    ttsStatus: "RUNNING",
    ttsError: null,
  });
  assert.ok(rowMetaTexts(row).includes("配音中"));

  // SSE event: end 携带 ttsStatus="SUCCESS"
  eventSources[0].emitNamed("end", {
    id: "task_tts_1",
    status: "SUCCESS",
    progress: 100,
    ttsStatus: "SUCCESS",
    ttsError: null,
    outputs: {
      video: "/api/tasks/task_tts_1/download",
      dubbedVideo: "/api/tasks/task_tts_1/dubbed",
      subtitle: "/api/tasks/task_tts_1/subtitle",
    },
  });

  assert.ok(rowMetaTexts(row).includes("配音已生成"));
  assert.ok(!rowMetaTexts(row).includes("配音中"));
  assert.ok(rowActionLabels(row).includes("下载配音视频"));

  // 点击“下载配音视频”按钮应打开 /dubbed
  const dubbedBtn = row.querySelector(".qrow__actions").children.find(
    (b) => b.getAttribute("aria-label") === "下载配音视频",
  );
  dubbedBtn.listeners.get("click")[0]();
  assert.equal(openedUrls.length, 1);
  assert.match(openedUrls[0].url, /\/api\/tasks\/task_tts_1\/dubbed$/);

  // 切入预览页可直接启用“配音视频”轨道
  globalThis.fetch = async () => ({ ok: true, status: 204 });
  setPreviewId("task_tts_1");
  setView("preview");
  const dubbedTrack = previewStageEl.querySelector('[data-track="dubbed"]');
  assert.ok(dubbedTrack);
  assert.equal(dubbedTrack.disabled, false);

  const tracksBox = dubbedTrack.parentNode;
  tracksBox.listeners.get("click")[0]({ target: dubbedTrack });
  const activeDubbedTrack = previewStageEl.querySelector('[data-track="dubbed"]');
  assert.ok(activeDubbedTrack.classList.contains("is-active"));

  stopAll();
});

test("SSE end with ttsStatus=FAILED updates queue meta to 配音失败 without dubbed button", async () => {
  eventSources.length = 0;
  setView("tasks");
  globalThis.fetch = async () => jsonResponse([baseTask({ id: "task_tts_fail" })]);

  await loadTasks();
  const row = listEl.children[0];
  assert.ok(rowMetaTexts(row).includes("配音中"));

  eventSources[0].emitNamed("end", {
    id: "task_tts_fail",
    status: "SUCCESS",
    progress: 100,
    ttsStatus: "FAILED",
    ttsError: "Kokoro 模型未就绪",
    outputs: {
      video: "/api/tasks/task_tts_fail/download",
      subtitle: "/api/tasks/task_tts_fail/subtitle",
    },
  });

  assert.ok(rowMetaTexts(row).includes("配音失败"));
  const failedTag = row.querySelector(".qrow__meta").children.find((c) => c.textContent === "配音失败");
  assert.equal(failedTag.title, "Kokoro 模型未就绪");
  assert.ok(rowActionLabels(row).includes("下载视频"));
  assert.ok(rowActionLabels(row).includes("下载字幕"));
  assert.ok(!rowActionLabels(row).includes("下载配音视频"));

  stopAll();
});

test("same-category SUCCESS update and retry reset refresh actions and meta", async () => {
  eventSources.length = 0;
  setView("tasks");
  // 同一 SUCCESS 分类下通过 SSE 更新为 ttsStatus=SUCCESS（不经过 loadTasks 骨架重建）
  eventSources.length = 0;
  globalThis.fetch = async () => jsonResponse([
    baseTask({
      id: "task_same_cat",
      status: "DUBBING",
      progress: 99,
      ttsStatus: "RUNNING",
    }),
  ]);
  await loadTasks();
  const row = listEl.children[0];
  assert.ok(rowMetaTexts(row).includes("配音中"));
  assert.ok(!rowActionLabels(row).includes("下载配音视频"));

  // 先进入 SUCCESS 分类但 ttsStatus 仍为 RUNNING（模拟中间/旧终态载荷；终态后 SSE 连接关闭）
  eventSources[0].emitMessage({
    id: "task_same_cat",
    status: "SUCCESS",
    progress: 100,
    ttsStatus: "RUNNING",
  });
  assert.equal(eventSources[0].closed, true);
  assert.equal(listEl.children[0], row);
  assert.ok(rowMetaTexts(row).includes("配音中"));
  assert.ok(!rowActionLabels(row).includes("下载配音视频"));

  // 同为 SUCCESS 分类下收到 ttsStatus=SUCCESS 原地刷新（不经过 loadTasks 骨架重建），应复用行并刷新 meta 与下载按钮
  const index = state.tasks.findIndex((task) => task.id === "task_same_cat");
  assert.ok(index >= 0);
  state.tasks[index] = {
    ...state.tasks[index],
    status: "SUCCESS",
    progress: 100,
    ttsStatus: "SUCCESS",
  };
  setPreviewId("task_same_cat");
  const sameRow = listEl.children[0];
  assert.equal(sameRow, row);
  assert.ok(rowMetaTexts(sameRow).includes("配音已生成"));
  assert.ok(rowActionLabels(sameRow).includes("下载配音视频"));

  // 若任务曾失败后重试重置为 PENDING，meta 应同步回到 配音中
  state.tasks[index] = baseTask({
    id: "task_same_cat",
    status: "FAILED",
    progress: 50,
    ttsStatus: "FAILED",
    ttsError: "err",
  });
  globalThis.fetch = async () => jsonResponse(baseTask({
    id: "task_same_cat",
    status: "PENDING",
    progress: 0,
    ttsStatus: "PENDING",
    ttsError: null,
  }));
  await retryTask("task_same_cat");
  assert.ok(rowMetaTexts(listEl.children[0]).includes("配音中"));
  assert.ok(!rowActionLabels(listEl.children[0]).includes("下载配音视频"));

  stopAll();
});

test("live preview unlocks dubbed track in-place when ttsStatus changes to SUCCESS", async () => {
  eventSources.length = 0;
  globalThis.fetch = async () => jsonResponse([
    baseTask({
      id: "task_live_pv",
      status: "SUCCESS",
      progress: 100,
      ttsStatus: "PENDING",
    }),
  ]);

  await loadTasks();
  globalThis.fetch = async () => ({ ok: true, status: 204 });
  setPreviewId("task_live_pv");
  setView("preview");

  const initialStage = previewStageEl.children[0];
  const dubbedBefore = previewStageEl.querySelector('[data-track="dubbed"]');
  assert.equal(dubbedBefore.disabled, true);

  // 停留在预览页期间收到同一任务 ttsStatus=SUCCESS 刷新
  globalThis.fetch = async () => jsonResponse([
    baseTask({
      id: "task_live_pv",
      status: "SUCCESS",
      progress: 100,
      ttsStatus: "SUCCESS",
    }),
  ]);
  await loadTasks();

  // 不重建 stage，直接解锁 dubbed 轨道并允许切换
  assert.equal(previewStageEl.children[0], initialStage);
  const dubbedAfter = previewStageEl.querySelector('[data-track="dubbed"]');
  assert.equal(dubbedAfter.disabled, false);
  assert.equal(dubbedAfter.title, "");

  dubbedAfter.parentNode.listeners.get("click")[0]({ target: dubbedAfter });
  assert.ok(previewStageEl.querySelector('[data-track="dubbed"]').classList.contains("is-active"));

  // 当配音状态在预览页内退化为 FAILED（如重烧重置后失败）时，自动回退到带字幕轨道并禁用 dubbed
  globalThis.fetch = async () => jsonResponse([
    baseTask({
      id: "task_live_pv",
      status: "SUCCESS",
      progress: 100,
      ttsStatus: "FAILED",
      ttsError: "重烧后配音失效",
    }),
  ]);
  await loadTasks();

  const dubbedFailed = previewStageEl.querySelector('[data-track="dubbed"]');
  assert.equal(dubbedFailed.disabled, true);
  assert.equal(dubbedFailed.title, "重烧后配音失效");
  assert.ok(previewStageEl.querySelector('[data-track="subtitled"]').classList.contains("is-active"));

  // 未开启 ttsEnabled 时即使存在残留 ttsStatus=SUCCESS 也不显示配音下载按钮
  setView("tasks");
  globalThis.fetch = async () => jsonResponse([
    baseTask({
      id: "task_tts_disabled",
      ttsEnabled: false,
      ttsStatus: "SUCCESS",
      status: "SUCCESS",
      progress: 100,
    }),
  ]);
  await loadTasks();
  assert.ok(!rowActionLabels(listEl.children[0]).includes("下载配音视频"));

  stopAll();
});
