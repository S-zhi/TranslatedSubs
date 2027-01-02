/* 本地资源治理（ui-storage.js）排序、筛选、勾选联动与创建时间展示单测（#498）。 */

import { test } from "node:test";
import assert from "node:assert/strict";

/* ---- 极简 DOM 桩：覆盖 ui-storage / store / api / toast 调用面 ---- */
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
    checked: false,
    indeterminate: false,
    hidden: false,
    disabled: false,
    dataset: {},
    style: {},
    parentNode: null,
    children: [],
    listeners: {},
    classList: {
      add(...names) {
        for (const n of names) {
          if (n) classes.add(n);
        }
        element.className = [...classes].join(" ");
      },
      remove(...names) {
        for (const n of names) classes.delete(n);
        element.className = [...classes].join(" ");
      },
      toggle(name, force) {
        const next = force === undefined ? !classes.has(name) : Boolean(force);
        if (next) classes.add(name);
        else classes.delete(name);
        element.className = [...classes].join(" ");
        return next;
      },
      contains(name) {
        return classes.has(name);
      },
    },
    setAttribute(name, value) {
      if (name === "aria-label") element.ariaLabel = value;
    },
    addEventListener(type, callback) {
      element.listeners[type] ??= [];
      element.listeners[type].push(callback);
    },
    dispatch(type, event = {}) {
      for (const cb of element.listeners[type] || []) {
        cb({ target: element, ...event });
      }
    },
    append(...nodes) {
      for (const node of nodes) {
        if (node && typeof node === "object") node.parentNode = element;
        element.children.push(node);
      }
    },
    replaceChildren(...nodes) {
      element.children = [];
      element.append(...nodes);
    },
    closest(selector) {
      let cur = element;
      while (cur) {
        if (selector === "tr" && cur.tag === "tr") return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelector(selector) {
      return element.querySelectorAll(selector)[0] || null;
    },
    querySelectorAll(selector) {
      const results = [];
      const walk = (node) => {
        for (const child of node.children || []) {
          if (!child || typeof child !== "object") continue;
          if (matchesSelector(child, selector)) results.push(child);
          walk(child);
        }
      };
      walk(element);
      return results;
    },
  };
  return element;
}

function matchesSelector(node, selector) {
  if (selector === "div" || selector === "span" || selector === "i") return node.tag === selector;
  if (selector === 'input[type="checkbox"]') return node.tag === "input" && node.type === "checkbox";
  if (selector === ".storage-table__age") return node.className.split(/\s+/).includes("storage-table__age");
  const dataIdMatch = /^tr\[data-id="(.+)"\]$/.exec(selector);
  if (dataIdMatch) {
    const expected = dataIdMatch[1].replace(/\\(.)/g, "$1");
    return node.tag === "tr" && node.dataset.id === expected;
  }
  return false;
}

const domBySelector = new Map();
const documentListeners = {};

function createStorageDom() {
  domBySelector.clear();
  const ids = [
    "storageCards", "statTotal", "statTotalSub", "statTasks",
    "statCleanable", "statCleanableSub", "statRetention",
    "storageKindFilter", "storageSort",
    "storageSelInfo", "storageSelectAll", "storageApply",
    "storageTable", "storageTbody", "storageEmpty",
    "storageCheckAll", "storageRefresh", "storageDriveUpload",
    "storageDriveSync", "storageDriveSyncTitle", "storageDriveSyncMeta",
    "storageDriveSyncBody", "storageDriveSyncCancel", "toast",
  ];
  for (const id of ids) {
    const tag = id === "storageKindFilter" || id === "storageSort" ? "select" : "div";
    domBySelector.set(`#${id}`, makeElement(tag, id));
  }
  domBySelector.get("#storageSort").value = "size_desc";
  domBySelector.get("#storageKindFilter").value = "";
  const emptyLabel = makeElement("div");
  emptyLabel.textContent = "暂无任务产物";
  domBySelector.get("#storageEmpty").append(emptyLabel);
  domBySelector.get("#toast").append(makeElement("i"), makeElement("span"));
}

createStorageDom();

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => "", setItem: () => {}, removeItem: () => {} },
};
globalThis.document = {
  visibilityState: "visible",
  createElement: makeElement,
  querySelector(selector) {
    return domBySelector.get(selector) || null;
  },
  querySelectorAll() {
    return [];
  },
  addEventListener(type, cb) {
    documentListeners[type] ??= [];
    documentListeners[type].push(cb);
  },
  dispatchEvent(event) {
    for (const cb of documentListeners[event.type] || []) cb(event);
  },
};
globalThis.setInterval = () => 1;
globalThis.clearInterval = () => {};
globalThis.requestAnimationFrame = (fn) => fn();

const confirmCalls = [];
globalThis.confirm = (msg) => {
  confirmCalls.push(msg);
  return true;
};

const {
  resolveTaskCreatedAt,
  filterAndSortStorageTasks,
  initStorage,
} = await import("../js/ui-storage.js");
const { state, loadTasks, loadMoreTasks, completedTasks, stopAll } = await import("../js/store.js");
const { Api } = await import("../js/api.js");

test("resolveTaskCreatedAt 优先使用 task.createdAt，缺失或为 0 时回退 fallbackTasksById", () => {
  const fallback = new Map([
    ["t1", { id: "t1", createdAt: 1700000000000 }],
    ["t2", { id: "t2", createdAt: 1700000500000 }],
  ]);
  assert.equal(resolveTaskCreatedAt({ taskId: "t1", createdAt: 1700000999000 }, fallback), 1700000999000);
  assert.equal(resolveTaskCreatedAt({ taskId: "t1", createdAt: 0 }, fallback), 1700000000000);
  assert.equal(resolveTaskCreatedAt({ taskId: "t2" }, fallback), 1700000500000);
  assert.equal(resolveTaskCreatedAt({ taskId: "t3", createdAt: 0 }, fallback), 0);
});

test("filterAndSortStorageTasks 支持三种排序、同体积二级时间倒序与缺失时间边界", () => {
  const tasks = [
    { taskId: "task_c", size: 1000, createdAt: 1700000001000, artifacts: [{ kind: "source" }] },
    { taskId: "task_a", size: 1000, createdAt: 1700000003000, artifacts: [{ kind: "source" }, { kind: "output" }] },
    { taskId: "task_d", size: 1000, createdAt: 0, artifacts: [{ kind: "audio" }] },
    { taskId: "task_b", size: 2000, createdAt: 1700000002000, artifacts: [{ kind: "output" }] },
  ];

  // 默认 size_desc：size 降序 -> createdAt 降序 -> taskId 升序
  assert.deepEqual(
    filterAndSortStorageTasks(tasks, { sortBy: "size_desc" }).map((t) => t.taskId),
    ["task_b", "task_a", "task_c", "task_d"],
  );

  // created_asc：有效 createdAt 升序，缺失/0 排末尾
  assert.deepEqual(
    filterAndSortStorageTasks(tasks, { sortBy: "created_asc" }).map((t) => t.taskId),
    ["task_c", "task_b", "task_a", "task_d"],
  );

  // created_desc：有效 createdAt 降序，缺失/0 排末尾
  assert.deepEqual(
    filterAndSortStorageTasks(tasks, { sortBy: "created_desc" }).map((t) => t.taskId),
    ["task_a", "task_b", "task_c", "task_d"],
  );

  // 按产物类别筛选
  assert.deepEqual(
    filterAndSortStorageTasks(tasks, { kindFilter: "output", sortBy: "created_desc" }).map((t) => t.taskId),
    ["task_a", "task_b"],
  );
});

test("ui-storage 交互：直接渲染 createdAt、筛选剔除隐藏勾选、全选仅选可见非运行中任务、空态区分与按类清理确认", async () => {
  createStorageDom();
  state.view = "storage";
  state.tasks = []; // 不依赖 state.tasks 兜底
  confirmCalls.length = 0;

  const now = Date.now();
  const sampleStats = {
    totalBytes: 4000,
    totalTasks: 3,
    runnableTaskCount: 2,
    byKind: { source: 2000, output: 2000 },
    byTask: [
      {
        taskId: "t_old",
        title: "最旧任务",
        status: "SUCCESS",
        size: 1000,
        artifactCount: 1,
        artifacts: [{ kind: "source", name: "source.mp4", size: 1000 }],
        createdAt: now - 5 * 86400000,
      },
      {
        taskId: "t_new",
        title: "最新成品",
        status: "SUCCESS",
        size: 1000,
        artifactCount: 1,
        artifacts: [{ kind: "output", name: "output.mp4", size: 1000 }],
        createdAt: now - 1 * 86400000,
      },
      {
        taskId: "t_run",
        title: "运行中任务",
        status: "DOWNLOADING",
        size: 2000,
        artifactCount: 1,
        artifacts: [{ kind: "output", name: "output.mp4", size: 2000 }],
        createdAt: now - 2 * 86400000,
      },
    ],
  };

  let cleanupBodies = [];
  const origGetStats = Api.getStorageStats;
  const origGetRetention = Api.getRetention;
  const origRunCleanup = Api.runCleanup;
  Api.getStorageStats = async () => sampleStats;
  Api.getRetention = async () => ({ days: 30, updatedAt: null });
  Api.runCleanup = async (body) => {
    cleanupBodies.push(body);
    return { deletedTasks: 1, deletedBytes: 1000 };
  };
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [] });

  try {
    initStorage();
    await new Promise((r) => setTimeout(r, 0));

    const tbody = domBySelector.get("#storageTbody");
    const kindSelect = domBySelector.get("#storageKindFilter");
    const sortSelect = domBySelector.get("#storageSort");
    const selectAllBtn = domBySelector.get("#storageSelectAll");
    const applyBtn = domBySelector.get("#storageApply");
    const table = domBySelector.get("#storageTable");
    const empty = domBySelector.get("#storageEmpty");
    const selInfo = domBySelector.get("#storageSelInfo");
    const checkAll = domBySelector.get("#storageCheckAll");

    // 1. 默认按 size_desc（t_run 2000 -> t_new 1000 较新 -> t_old 1000 较旧），且创建时间直接展示
    assert.deepEqual(tbody.children.map((tr) => tr.dataset.id), ["t_run", "t_new", "t_old"]);
    assert.equal(tbody.children[1].querySelector(".storage-table__age").textContent, "1 天前");
    assert.equal(tbody.children[2].querySelector(".storage-table__age").textContent, "5 天前");

    // 2. 切换为最旧优先
    sortSelect.value = "created_asc";
    sortSelect.dispatch("change");
    assert.deepEqual(tbody.children.map((tr) => tr.dataset.id), ["t_old", "t_run", "t_new"]);

    // 3. 全选（只选非运行中：t_old, t_new），再切换筛选为 output -> 隐藏的 t_old 应被剔除
    selectAllBtn.dispatch("click");
    assert.equal(selInfo.textContent, "已选 2 项");
    assert.equal(checkAll.checked, true);

    kindSelect.value = "output";
    kindSelect.dispatch("change");
    assert.deepEqual(tbody.children.map((tr) => tr.dataset.id), ["t_run", "t_new"]);
    assert.equal(selInfo.textContent, "已选 1 项");
    assert.equal(checkAll.checked, true);

    // 4. 在 output 筛选下点击执行清理：确认文案应提示仅清理「成品视频」类产物，请求体携带 kinds=["output"]
    applyBtn.dispatch("click");
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(confirmCalls.length, 1);
    assert.match(confirmCalls[0], /成品视频/);
    assert.deepEqual(cleanupBodies[0].taskIds, ["t_new"]);
    assert.deepEqual(cleanupBodies[0].kinds, ["output"]);

    // 5. 切换到无匹配产物类别（audio）：显示筛选无匹配空态文案，checkAll 禁用
    kindSelect.value = "audio";
    kindSelect.dispatch("change");
    assert.equal(table.hidden, true);
    assert.equal(empty.hidden, false);
    assert.equal(empty.querySelector("div").textContent, "当前筛选条件下无匹配任务产物");
    assert.equal(checkAll.disabled, true);
  } finally {
    Api.getStorageStats = origGetStats;
    Api.getRetention = origGetRetention;
    Api.runCleanup = origRunCleanup;
  }
});

test("cleanup removes only confirmed IDs despite queue filters and a late page", async (t) => {
  createStorageDom();
  Object.assign(state, {
    view: "storage", tasks: [], pages: { web: {}, mcp: {} }, previewId: "gone",
  });
  t.after(stopAll);
  const done = (id) => ({ id, status: "SUCCESS" });
  const close = t.mock.fn();
  t.mock.method(Api, "subscribeProgress", () => close);
  let resolvePage;
  t.mock.method(Api, "listTasks", async ({ origin, q, before_id }) => {
    if (before_id) return new Promise((resolve) => { resolvePage = resolve; });
    if (q || origin === "mcp") return [];
    return [done("older"), { id: "active", status: "DOWNLOADING" }, done("gone")];
  });
  await loadTasks();
  state.searchQuery = "unrelated";
  state.pages.web.hasMore = true;
  const pending = loadMoreTasks();

  const byTask = ["gone", "uncached"].map((taskId) => ({
    taskId, title: taskId, status: "SUCCESS", size: 10, artifacts: [{ kind: "source" }],
  }));
  t.mock.method(Api, "getStorageStats", async () => ({ byTask, byKind: { source: 20 }, totalBytes: 20, totalTasks: 2 }));
  t.mock.method(Api, "getRetention", async () => ({ days: null }));
  t.mock.method(Api, "runCleanup", async () => ({
    deletedTasks: 2, deletedTaskIds: ["gone", "uncached"], deletedBytes: 20,
  }));
  initStorage();
  await new Promise((resolve) => setImmediate(resolve));
  domBySelector.get("#storageSelectAll").dispatch("click");
  await domBySelector.get("#storageApply").listeners.click[0]();
  resolvePage([done("uncached")]);
  await pending;

  assert.deepEqual(state.tasks.map((task) => task.id), ["older", "active"]);
  assert.deepEqual(completedTasks(), [done("older")]);
  assert.equal(state.previewId, null);
  assert.equal(close.mock.callCount(), 0);
  for (const page of Object.values(state.pages)) {
    assert.deepEqual(page.ids, []);
    assert.equal(page.cursor, undefined);
  }
});
