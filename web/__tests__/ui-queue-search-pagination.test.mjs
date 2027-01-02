import { test } from "node:test";
import assert from "node:assert/strict";
import { Api, MockApi } from "../js/api.js";
import {
  state, loadTasks, loadMoreTasks, visibleTasks, completedTasks, PAGE_SIZE,
  setFilter, setSearchQuery, createTask, deleteTask, stopAll,
} from "../js/store.js";
import { initQueue } from "../js/ui-queue.js";
import { setLocale, translate } from "../js/i18n.js";

function task(id, status = "SUCCESS", taskOrigin = "web") {
  return { id, status, taskOrigin, title: id, targetLang: "fr" };
}

function batch(origin) {
  return Array.from({ length: PAGE_SIZE + 1 }, (_, i) => task(origin + i, "SUCCESS", origin));
}

function reset() {
  stopAll();
  Object.assign(state, {
    tasks: [], pages: { web: {}, mcp: {} }, filter: "all", searchQuery: "", langFilter: "",
  });
}

test("listTasks encodes filters and cursors and preserves the default URL", async (t) => {
  const urls = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    urls.push(new URL(url));
    return Response.json([]);
  });
  const params = { limit: 12, before_id: "a+b", q: "café & 50%_", status: "done", target_lang: "fr", origin: "mcp" };
  await Api.listTasks();
  await Api.listTasks(params);
  assert.equal(urls[0].pathname + urls[0].search, "/api/tasks");
  assert.deepEqual(Object.fromEntries(urls[1].searchParams), { ...params, limit: "12" });
});

test("MockApi filters in descending order and excludes the cursor", async () => {
  const [all, first, failed, done, none] = await Promise.all([
    MockApi.listTasks({ target_lang: "all", q: "  " }),
    MockApi.listTasks({ limit: 1, status: "active", origin: "web" }),
    MockApi.listTasks({ q: "DEMO-FAILED", status: "failed", target_lang: "JA" }),
    MockApi.listTasks({ status: "done", q: "已完成" }),
    MockApi.listTasks({ origin: "mcp" }),
  ]);
  assert.equal(all.length, 3);
  assert.deepEqual(first.concat(failed, done), all);
  assert.deepEqual(none, []);
  const [next, missing] = await Promise.all([
    MockApi.listTasks({ before_id: first[0].id, limit: 1, q: failed[0].id.toUpperCase() }),
    MockApi.listTasks({ before_id: "missing" }),
  ]);
  assert.deepEqual(next, failed);
  assert.deepEqual(missing, []);
});

test("queue filters preserve preview/editor history and hidden SSE updates", async (t) => {
  reset();
  let progress;
  const close = t.mock.fn();
  t.mock.method(Api, "subscribeProgress", (_, cb) => { progress = cb; return close; });
  t.mock.method(Api, "listTasks", async ({ origin, status, q }) => {
    if (origin === "mcp" || q) return [];
    if (status === "failed") return [task("error", "FAILED")];
    return [task("done"), task("live", "TRANSCRIBING")];
  });
  await loadTasks();
  await setFilter("failed");
  assert.deepEqual(visibleTasks("web").map(x => x.id), ["error"]);
  await setSearchQuery("missing");
  assert.deepEqual(visibleTasks("web"), []);
  assert.deepEqual(completedTasks(), [task("done")]);
  assert.equal(close.mock.callCount(), 0);
  progress({ id: "live", status: "SUCCESS", progress: 100 });
  assert.deepEqual(completedTasks().map(x => x.id), ["done", "live"]);
  assert.equal(close.mock.callCount(), 1);
  t.mock.method(Api, "deleteTask", async () => {});
  await deleteTask("done");
  assert.ok(!state.tasks.some(x => x.id === "done"));
});

test("a reload in flight preserves deletions and newer SSE records", async (t) => {
  reset();
  const callbacks = new Map();
  t.mock.method(Api, "subscribeProgress", (id, cb) => {
    callbacks.set(id, cb);
    return () => callbacks.delete(id);
  });
  t.mock.method(Api, "deleteTask", async () => {});
  const original = [task("deleted"), task("live", "PENDING"), task("refresh")];
  let resolvePage;
  t.mock.method(Api, "listTasks", async ({ origin, status }) => {
    if (origin === "mcp") return [];
    if (status === "all") return original;
    return new Promise(resolve => { resolvePage = resolve; });
  });
  await loadTasks();
  const reload = setFilter("done");
  await deleteTask("deleted");
  callbacks.get("live")({ id: "live", status: "SUCCESS", progress: 100 });
  const refreshed = { ...task("refresh"), title: "updated" };
  resolvePage([original[0], original[1], refreshed]);
  await reload;
  assert.deepEqual(visibleTasks("web"), [{ ...task("live"), progress: 100 }, refreshed]);
  assert.deepEqual(state.tasks, visibleTasks("web"));
  assert.equal(callbacks.size, 0);
});

test("hidden active tasks join the done page when SSE completes", async (t) => {
  reset();
  let progress;
  t.mock.method(Api, "subscribeProgress", (_, cb) => { progress = cb; return () => {}; });
  t.mock.method(Api, "listTasks", async ({ origin, status }) =>
    origin === "web" && status === "all" ? [task("live", "PENDING")] : []);
  await loadTasks();
  await setFilter("done");
  assert.deepEqual(visibleTasks("web"), []);
  progress({ id: "live", status: "SUCCESS" });
  assert.deepEqual(visibleTasks("web"), [task("live")]);
  assert.deepEqual(visibleTasks("mcp"), []);
});

test("web and MCP append independently, deduplicate and recover a deleted cursor", async (t) => {
  reset();
  const requests = [];
  t.mock.method(Api, "listTasks", async (params) => {
    requests.push(params);
    const { origin, before_id } = params;
    return before_id ? [task(origin + 0, "SUCCESS", origin), batch(origin).at(-1)] : batch(origin);
  });
  await loadTasks();
  assert.equal(requests[0].limit, PAGE_SIZE + 1);
  await loadMoreTasks("web");
  assert.equal(requests.at(-1).before_id, "web" + (PAGE_SIZE - 1));
  assert.deepEqual(visibleTasks("web"), batch("web"));
  assert.equal(visibleTasks("mcp").length, PAGE_SIZE);
  assert.equal(state.pages.mcp.hasMore, true);
  assert.equal(state.pages.web.hasMore, false);
  t.mock.method(Api, "deleteTask", async () => {});
  await deleteTask("mcp" + (PAGE_SIZE - 1));
  await loadMoreTasks("mcp");
  assert.equal(requests.at(-1).before_id, "mcp" + (PAGE_SIZE - 2));
  assert.equal(visibleTasks("mcp").length, PAGE_SIZE);
  assert.equal(state.tasks.length, PAGE_SIZE * 2 + 1);
  await loadTasks();
  assert.equal(visibleTasks("web").length, PAGE_SIZE);
  assert.ok(completedTasks().some(x => x.id === "web" + PAGE_SIZE));
  t.mock.method(Api, "createTask", async () => task("new"));
  await createTask({});
  assert.equal(visibleTasks("web")[0].id, "new");
});

test("creation stays first when clearing a filter starts a delayed reload", async (t) => {
  reset();
  let resolvePage;
  t.mock.method(Api, "listTasks", async ({ origin, q }) => {
    if (origin === "mcp" || q) return [];
    return new Promise(resolve => { resolvePage = resolve; });
  });
  t.mock.method(Api, "createTask", async () => task("new"));
  await setSearchQuery("missing");
  await createTask({});
  assert.equal(state.searchQuery, "");
  assert.deepEqual(visibleTasks("web"), [task("new")]);
  resolvePage([task("older")]);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(visibleTasks("web"), [task("new"), task("older")]);
  assert.equal(state.tasks[0].id, "new");
});

test("stale searches and load-more responses cannot overwrite a newer query", async (t) => {
  reset();
  const pending = [];
  t.mock.method(Api, "listTasks", async ({ origin, q, before_id }) => {
    if (origin === "mcp") return [];
    if (before_id || q === "old") return new Promise(resolve => pending.push(resolve));
    return q ? [task(q)] : batch(origin);
  });
  await loadTasks();
  const more = loadMoreTasks();
  const old = setSearchQuery("old");
  await setSearchQuery("latest");
  pending.forEach(resolve => resolve([task("old")]));
  await Promise.all([more, old]);
  assert.deepEqual(visibleTasks("web"), [task("latest")]);
  assert.ok(!state.tasks.some(x => x.id === "old"));
});

function element() {
  return {
    value: "", style: {}, children: [], listeners: {},
    addEventListener(name, fn) { this.listeners[name] = fn; },
    dispatchEvent(event) { this.listeners[event.type]?.(); },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    focus() { this.focused = true; },
  };
}

test("queue controls debounce, clear, translate, and retry the same cursor", async (t) => {
  reset();
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const controls = Object.fromEntries(["taskList", "webSearch", "webClear", "webLanguage", "webMore"]
    .map(id => ["#" + id, element()]));
  globalThis.document = {
    ...element(), documentElement: {}, getElementById: () => null,
    querySelector: selector => controls[selector],
    createElement: element, createDocumentFragment: element,
  };
  t.after(() => { delete globalThis.document; });
  const requests = [];
  let fail = true;
  t.mock.method(Api, "listTargetLanguages", async () => ["fr"]);
  t.mock.method(Api, "listTasks", async params => {
    if (params.origin === "web") requests.push(params);
    if (params.before_id && fail) throw new Error("offline");
    return [];
  });
  initQueue();
  const input = controls["#webSearch"], clear = controls["#webClear"];
  const language = controls["#webLanguage"], more = controls["#webMore"];
  const flush = () => new Promise(resolve => setImmediate(resolve));
  assert.ok(clear.hidden && more.hidden);
  input.value = "n";
  input.listeners.input();
  t.mock.timers.tick(150);
  input.value = " news ";
  input.listeners.input();
  t.mock.timers.tick(200);
  assert.equal(requests.length, 0);
  assert.equal(clear.hidden, false);
  t.mock.timers.tick(100);
  await flush();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].q, "news");
  language.value = "fr";
  await language.listeners.change();
  assert.equal(requests.at(-1).target_lang, "fr");
  assert.equal(requests.at(-1).q, "news");
  input.value = "pending";
  input.listeners.input();
  clear.listeners.click();
  t.mock.timers.tick(500);
  await flush();
  assert.equal(requests.length, 3);
  assert.equal(requests.at(-1).q, "");
  assert.equal(input.value, "");
  assert.ok(clear.hidden && input.focused);

  Object.assign(state.pages.web, { hasMore: true, cursor: "last" });
  setLocale("zh-CN");
  assert.equal(more.hidden, false);
  assert.equal(more.textContent, "加载更多");
  const loading = more.listeners.click();
  assert.ok(more.disabled);
  await loading;
  assert.equal(more.textContent, "重试");
  assert.ok(!more.hidden && !more.disabled);
  for (const locale of ["en", "hi", "es", "ar", "fr", "pt", "ru"]) {
    setLocale(locale);
    assert.equal(language.value, "fr");
    assert.equal(language.children[0].textContent, translate("全部目标语言"));
    assert.equal(more.textContent, translate("重试"));
    for (const key of ["搜索标题、网址或 ID", "清空搜索", "按目标语言筛选", "全部目标语言", "加载更多", "重试"]) {
      assert.notEqual(translate(key), key);
    }
  }
  fail = false;
  await more.listeners.click();
  assert.deepEqual(requests.slice(-2).map(r => r.before_id), ["last", "last"]);
  assert.ok(more.hidden);
  assert.equal(more.textContent, translate("加载更多"));
});
