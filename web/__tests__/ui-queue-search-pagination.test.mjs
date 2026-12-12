/* 任务列表关键字搜索、语言筛选与游标分页“加载更多”前后端契约与交互单测（#489）。 */

import { test } from "node:test";
import assert from "node:assert/strict";

function makeElement(tag, id = "") {
  const classes = new Set();
  const element = {
    tag,
    id,
    className: "",
    innerHTML: "",
    textContent: "",
    title: "",
    value: "",
    type: "",
    hidden: false,
    disabled: false,
    dataset: {},
    style: {},
    children: [],
    listeners: {},
    classList: {
      add(...names) {
        for (const n of names) if (n) classes.add(n);
        element.className = [...classes].join(" ");
      },
      remove(...names) {
        for (const n of names) classes.delete(n);
        element.className = [...classes].join(" ");
      },
      toggle(name, force) {
        const next = force === undefined ? !classes.has(name) : Boolean(force);
        if (next) classes.add(name); else classes.delete(name);
        element.className = [...classes].join(" ");
        return next;
      },
    },
    setAttribute(name, value) {
      if (name === "aria-label") element.ariaLabel = value;
    },
    addEventListener(type, cb) {
      element.listeners[type] ??= [];
      element.listeners[type].push(cb);
    },
    async dispatch(type, event = {}) {
      for (const cb of element.listeners[type] || []) {
        await cb({ target: element, ...event });
      }
    },
    append(...nodes) {
      element.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      element.children = [...nodes];
    },
    insertBefore(node, ref) {
      const i = ref ? element.children.indexOf(ref) : -1;
      if (i < 0) element.children.push(node); else element.children.splice(i, 0, node);
      return node;
    },
    remove() { element.removed = true; },
    focus() { element.focused = true; },
    querySelector(selector) {
      if (
        selector === ".qrow__status" || selector === ".qrow__status i"
        || selector === ".qrow__title" || selector === ".qrow__url"
        || selector === ".qrow__badge" || selector === ".qrow__meta"
        || selector === ".qrow__dyn" || selector === ".qrow__actions"
        || selector === ".qrow__error" || selector === ".progress-line__step"
        || selector === ".progress-line__pct" || selector === "span"
      ) {
        element.subs ??= {};
        element.subs[selector] ??= makeElement("div");
        return element.subs[selector];
      }
      return null;
    },
    querySelectorAll() { return []; },
  };
  return element;
}

const listEl = makeElement("div", "taskList");
const searchEl = makeElement("input", "taskSearch");
const clearEl = makeElement("button", "taskSearchClear");
const langEl = makeElement("select", "taskLangFilter");
const moreEl = makeElement("div", "taskListMore");
const loadMoreBtn = makeElement("button", "taskLoadMore");

const bySelector = {
  "#taskList": listEl,
  "#taskSearch": searchEl,
  "#taskSearchClear": clearEl,
  "#taskLangFilter": langEl,
  "#taskListMore": moreEl,
  "#taskLoadMore": loadMoreBtn,
};

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => "", setItem: () => {}, removeItem: () => {} },
};
globalThis.document = {
  documentElement: { lang: "zh-CN", dir: "ltr" },
  createElement: (tag) => makeElement(tag),
  createDocumentFragment: () => ({ append() {} }),
  querySelector: (sel) => bySelector[sel] || null,
  getElementById: () => null,
  addEventListener() {},
  dispatchEvent() {},
};
globalThis.CustomEvent = class { constructor(type, detail) { this.type = type; this.detail = detail; } };

const { Api } = await import("../js/api.js");
const { initQueue } = await import("../js/ui-queue.js");
const {
  TASK_PAGE_SIZE,
  state,
  loadTasks,
  setFilter,
  setSearchQuery,
  setLangFilter,
  visibleTasks,
  stopAll,
} = await import("../js/store.js");

function makeTask(id, overrides = {}) {
  return {
    id,
    title: `Video ${id}`,
    url: `https://example.com/watch?v=${id}`,
    status: "SUCCESS",
    progress: 100,
    sourceLang: "en",
    targetLang: "zh-CN",
    mode: "mono",
    burn: "hard",
    model: "tiny",
    taskOrigin: "web",
    needSubtitle: true,
    ttsEnabled: false,
    ...overrides,
  };
}

initQueue({ listSelector: "#taskList", debounceMs: 0 });

test("RealApi.listTasks serializes search, language, status and cursor pagination params", async () => {
  const seen = [];
  globalThis.fetch = async (url) => {
    seen.push(String(url));
    return { ok: true, status: 200, json: async () => [] };
  };

  await Api.listTasks({
    limit: 51,
    beforeId: "task_last",
    q: "  python ",
    status: "done",
    targetLang: "en",
  });
  const u1 = new URL(seen[0]);
  assert.equal(u1.pathname, "/api/tasks");
  assert.equal(u1.searchParams.get("limit"), "51");
  assert.equal(u1.searchParams.get("before_id"), "task_last");
  assert.equal(u1.searchParams.get("q"), "python");
  assert.equal(u1.searchParams.get("status"), "done");
  assert.equal(u1.searchParams.get("target_lang"), "en");

  await Api.listTasks({ status: "all", targetLang: "all", q: "  " });
  const u2 = new URL(seen[1]);
  assert.equal(u2.search, "");
});

test("MockApi.listTasks filters by q, status, targetLang and paginates with beforeId", async () => {
  window.APP_CONFIG.USE_MOCK = true;
  const { Api: MockApi } = await import("../js/api.js?mock-contract=queue-search");
  try {
    const all = await MockApi.listTasks();
    assert.ok(all.length >= 2);
    const jaList = await MockApi.listTasks({ targetLang: "ja" });
    assert.ok(jaList.length >= 1 && jaList.every((item) => item.targetLang === "ja"));
    const page1 = await MockApi.listTasks({ limit: 1 });
    assert.equal(page1.length, 1);
    const page2 = await MockApi.listTasks({ limit: 1, beforeId: page1[0].id });
    assert.equal(page2.length, 1);
    assert.notEqual(page2[0].id, page1[0].id);
  } finally {
    window.APP_CONFIG.USE_MOCK = false;
  }
});

test("loadTasks paginates with limit+1, loadMore appends without duplicating or dropping active SSE, and search/lang filters query backend", async () => {
  const dataset = [];
  for (let i = 0; i < TASK_PAGE_SIZE + 5; i++) {
    dataset.push(
      makeTask(`task_${String(i).padStart(3, "0")}`, {
        status: i === 0 ? "TRANSLATING" : "SUCCESS",
        progress: i === 0 ? 45 : 100,
        targetLang: i % 2 === 0 ? "zh-CN" : "en",
        title: i === TASK_PAGE_SIZE + 3 ? "Archive Keyword Target" : `Clip ${i}`,
      }),
    );
  }

  let subscribeCalls = 0;
  let unsubscribeCalls = 0;
  const origSubscribe = Api.subscribeProgress;
  Api.subscribeProgress = () => {
    subscribeCalls += 1;
    return () => { unsubscribeCalls += 1; };
  };

  const requests = [];
  globalThis.fetch = async (url) => {
    const parsed = new URL(String(url));
    requests.push(parsed);
    let items = [...dataset];
    const q = (parsed.searchParams.get("q") || "").trim().toLowerCase();
    if (q) {
      items = items.filter((item) =>
        item.title.toLowerCase().includes(q)
        || item.url.toLowerCase().includes(q)
        || item.id.toLowerCase().includes(q));
    }
    const lang = parsed.searchParams.get("target_lang");
    if (lang) items = items.filter((item) => item.targetLang === lang);
    const status = parsed.searchParams.get("status");
    if (status === "done") items = items.filter((item) => item.status === "SUCCESS");
    const beforeId = parsed.searchParams.get("before_id");
    if (beforeId) {
      const idx = items.findIndex((item) => item.id === beforeId);
      items = idx >= 0 ? items.slice(idx + 1) : [];
    }
    const limit = Number(parsed.searchParams.get("limit") || 50);
    return { ok: true, status: 200, json: async () => items.slice(0, limit) };
  };

  try {
    await loadTasks();
    assert.equal(state.tasks.length, TASK_PAGE_SIZE);
    assert.equal(state.hasMore, true);
    assert.equal(moreEl.hidden, false);
    assert.equal(subscribeCalls, 1, "active task subscribes once on initial load");

    // 点击“加载更多”使用最后一条任务 ID 作为 before_id
    await loadMoreBtn.dispatch("click");
    assert.equal(requests[1].searchParams.get("before_id"), dataset[TASK_PAGE_SIZE - 1].id);
    assert.equal(state.tasks.length, TASK_PAGE_SIZE + 5);
    assert.equal(new Set(state.tasks.map((t) => t.id)).size, TASK_PAGE_SIZE + 5);
    assert.equal(state.hasMore, false);
    assert.equal(moreEl.hidden, true);
    assert.equal(unsubscribeCalls, 0, "loadMore must not disconnect active SSE subscriptions");
    assert.equal(subscribeCalls, 1, "active task is not re-subscribed");

    // 关键字搜索命中超过首屏的历史任务
    searchEl.value = "Keyword Target";
    await searchEl.dispatch("input");
    assert.equal(clearEl.hidden, false);
    assert.equal(visibleTasks("web").length, 1);
    assert.equal(visibleTasks("web")[0].id, `task_${String(TASK_PAGE_SIZE + 3).padStart(3, "0")}`);
    assert.equal(requests.at(-1).searchParams.get("q"), "Keyword Target");

    // 清除搜索恢复完整列表
    await clearEl.dispatch("click");
    assert.equal(clearEl.hidden, true);
    assert.equal(state.searchQuery, "");
    assert.equal(state.tasks.length, TASK_PAGE_SIZE);

    // 按目标语言筛选
    langEl.value = "en";
    await langEl.dispatch("change");
    assert.equal(state.langFilter, "en");
    assert.equal(requests.at(-1).searchParams.get("target_lang"), "en");
    assert.ok(visibleTasks("web").every((item) => item.targetLang === "en"));

    // 筛选无结果时展示筛选空态而不是“队列为空”
    await setSearchQuery("no-such-task-anywhere");
    assert.equal(listEl.children.length, 1);
    assert.match(listEl.children[0].innerHTML, /该筛选下没有任务/);
    assert.doesNotMatch(listEl.children[0].innerHTML, /队列为空/);
  } finally {
    stopAll();
    await setFilter("all");
    await setSearchQuery("");
    await setLangFilter("all");
    Api.subscribeProgress = origSubscribe;
  }
});
