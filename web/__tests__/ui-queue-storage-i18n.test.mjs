/* 处理队列与资源治理页（ui-queue.js / ui-storage.js）动态国际化与 localechange 重绘单测（#487）。 */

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
      contains(name) { return classes.has(name); },
    },
    setAttribute(name, value) {
      if (name === "aria-label") element.ariaLabel = value;
    },
    addEventListener(type, cb) {
      element.listeners[type] ??= [];
      element.listeners[type].push(cb);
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
    insertBefore(node, ref) {
      const i = ref ? element.children.indexOf(ref) : -1;
      if (i < 0) element.children.push(node); else element.children.splice(i, 0, node);
      return node;
    },
    remove() { element.removed = true; },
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
  if (selector === "[data-tts-tag]") return node.dataset?.ttsTag === "1";
  if (selector === ".storage-table__status" || selector === ".storage-table__artifacts" || selector === ".storage-table__age") {
    return node.className.split(/\s+/).includes(selector.slice(1));
  }
  return false;
}

const domBySelector = new Map();
const documentListeners = {};

function setupDom() {
  domBySelector.clear();
  for (const k of Object.keys(documentListeners)) delete documentListeners[k];
  const ids = [
    "taskList", "storageCards", "statTotal", "statTotalSub", "statTasks",
    "statCleanable", "statCleanableSub", "statRetention",
    "storageKindFilter", "storageSort", "storageSelInfo", "storageSelectAll",
    "storageApply", "storageTable", "storageTbody", "storageEmpty",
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
  domBySelector.get("#storageEmpty").append(emptyLabel);
  domBySelector.get("#toast").append(makeElement("i"), makeElement("span"));
}

setupDom();

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => "", setItem: () => {}, removeItem: () => {} },
};
globalThis.document = {
  documentElement: { lang: "zh-CN", dir: "ltr" },
  visibilityState: "visible",
  createElement: makeElement,
  createDocumentFragment() { return { append() {} }; },
  getElementById: () => null,
  querySelector(selector) { return domBySelector.get(selector) || null; },
  querySelectorAll() { return []; },
  addEventListener(type, cb) {
    documentListeners[type] ??= [];
    documentListeners[type].push(cb);
  },
  dispatchEvent(event) {
    for (const cb of documentListeners[event.type] || []) cb(event);
  },
};
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init?.detail; } };
globalThis.EventSource = class {
  addEventListener() {}
  close() {}
};
globalThis.setInterval = () => 1;
globalThis.clearInterval = () => {};
globalThis.requestAnimationFrame = (fn) => fn();

const { setLocale } = await import("../js/i18n.js");
const { initQueue } = await import("../js/ui-queue.js");
const { initStorage } = await import("../js/ui-storage.js");
const { state, loadTasks, stopAll } = await import("../js/store.js");
const { Api } = await import("../js/api.js");

test("ui-queue 与 ui-storage 在切换为英文及切回中文时动态重绘状态、诊断提示与统计文案", async () => {
  const origGetStats = Api.getStorageStats;
  const origGetRetention = Api.getRetention;
  const origFetch = globalThis.fetch;

  const sampleTasks = [
    {
      id: "task_q_1",
      title: "Demo Video",
      url: "https://example.com/v1",
      status: "FAILED",
      progress: 40,
      sourceLang: "en",
      targetLang: "zh-CN",
      mode: "bilingual",
      burn: "hard",
      model: "small",
      needSubtitle: true,
      ttsEnabled: true,
      ttsStatus: "FAILED",
      resourceStatus: "MISSING",
      downgradeReason: "DISK_FAILURE",
      downgradeErrno: 5,
      canResumeDownload: true,
      downloadSettings: "latest",
      proxyFromInstance: true,
      error: "boom",
      errorCode: "rate_limited",
      origin: "web",
    },
    {
      id: "task_q_2",
      title: "Running Video",
      url: "https://example.com/v2",
      status: "SYNTHESIZING",
      progress: 82,
      _streamStatus: "timeout",
      sourceLang: "en",
      targetLang: "zh-CN",
      mode: "translate",
      burn: "soft",
      model: "small",
      needSubtitle: true,
      ttsEnabled: true,
      ttsStatus: "PENDING",
      origin: "web",
    },
  ];
  const sampleStats = {
    totalBytes: 2048,
    totalTasks: 2,
    runnableTaskCount: 1,
    byKind: { source: 1024, output: 1024 },
    byTask: [
      {
        taskId: "task_s_1",
        title: "Storage Demo",
        status: "SYNTHESIZING",
        size: 1024,
        artifactCount: 1,
        artifacts: [{ kind: "output", name: "output.mp4", size: 1024 }],
        createdAt: Date.now() - 2 * 86400000,
      },
      {
        taskId: "task_s_2",
        title: "Storage Done",
        status: "SUCCESS",
        size: 1024,
        artifactCount: 1,
        artifacts: [{ kind: "source", name: "source.mp4", size: 1024 }],
        createdAt: Date.now(),
      },
    ],
  };

  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => sampleTasks });
  Api.getStorageStats = async () => sampleStats;
  Api.getRetention = async () => ({ days: 30, updatedAt: null });

  try {
    state.view = "storage";
    initQueue({ listSelector: "#taskList" });
    initStorage();
    await loadTasks();
    await new Promise((r) => setTimeout(r, 0));

    // Switch to English -> triggers localechange listeners
    setLocale("en", { persist: false });

    const queueList = domBySelector.get("#taskList");
    assert.equal(queueList.children.length, 2);
    const failedRow = queueList.children[0];
    assert.match(failedRow.querySelector(".qrow__badge").innerHTML, /Failed/);
    assert.match(failedRow.querySelector(".qrow__badge").innerHTML, /Missing resource reason: Disk failure or read and write errors \(errno: 5\)/);
    assert.match(failedRow.querySelector(".qrow__dyn").querySelector(".qrow__error").innerHTML, /call frequency limit/i);
    assert.deepEqual(
      failedRow.querySelector(".qrow__meta").children.map((c) => c.textContent),
      ["English → Chinese (China)", "bilingual comparison", "Burned-in subtitles", "Dubbing failed", "whisper small",
        "Resumable download", "Use latest download settings", "Proxy set by the plugin instance"],
    );
    assert.equal(failedRow.querySelector(".qrow__actions").children[1].title, "Try again");

    const activeRow = queueList.children[1];
    assert.equal(activeRow.querySelector(".progress-line__step").textContent, "Synthesize dubbing (The progress stream has timed out)");

    // Storage assertions in English
    assert.equal(domBySelector.get("#statTotalSub").textContent, "Source video 1.0 KB · 1 completed tasks");
    assert.equal(domBySelector.get("#statCleanableSub").textContent, "Running");
    const tbody = domBySelector.get("#storageTbody");
    assert.match(tbody.children[0].querySelector(".storage-table__status").children[0].innerHTML, /Completed/);
    assert.equal(tbody.children[0].querySelector(".storage-table__age").textContent, "today");
    assert.match(tbody.children[1].querySelector(".storage-table__status").children[0].innerHTML, /Synthesizing dubbing/);
    assert.equal(tbody.children[1].querySelector(".storage-table__age").textContent, "2 days ago");

    // Switch back to zh-CN -> re-renders original Chinese text cleanly
    setLocale("zh-CN", { persist: false });
    assert.deepEqual(failedRow.querySelector(".qrow__meta").children.slice(-3).map(c => c.textContent),
      ["可继续下载", "使用最新下载设置", "代理来自插件实例配置"]);
    assert.match(failedRow.querySelector(".qrow__badge").innerHTML, /失败/);
    assert.equal(activeRow.querySelector(".progress-line__step").textContent, "生成配音 (进度流已超时)");
    assert.equal(domBySelector.get("#statTotalSub").textContent, "源视频 1.0 KB · 共 1 个已完成任务");
    assert.equal(tbody.children[0].querySelector(".storage-table__age").textContent, "今天");
  } finally {
    stopAll();
    setLocale("zh-CN", { persist: false });
    Api.getStorageStats = origGetStats;
    Api.getRetention = origGetRetention;
    globalThis.fetch = origFetch;
  }
});
