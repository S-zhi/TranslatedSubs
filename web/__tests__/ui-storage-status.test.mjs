/* 本地资源治理（ui-storage.js）任务状态标签、徽章样式与 CANCELLED 渲染单测（#507）。 */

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
  if (selector === "div") return node.tag === "div";
  if (selector === 'input[type="checkbox"]') return node.tag === "input" && node.type === "checkbox";
  if (selector.startsWith(".")) return node.className.split(/\s+/).includes(selector.slice(1));
  return false;
}

const domBySelector = new Map();
const documentListeners = {};

function createStorageDom() {
  domBySelector.clear();
  for (const k of Object.keys(documentListeners)) delete documentListeners[k];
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
  documentElement: { lang: "zh-CN", dir: "ltr" },
  visibilityState: "visible",
  createElement: makeElement,
  getElementById: () => null,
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
globalThis.CustomEvent = class {
  constructor(type, init) {
    this.type = type;
    this.detail = init?.detail;
  }
};
globalThis.setInterval = () => 1;
globalThis.clearInterval = () => {};
globalThis.requestAnimationFrame = (fn) => fn();

const { STATUS_META } = await import("../js/constants.js");
const { STATUS_LABEL, badgeClass, badgeIcon, initStorage } = await import("../js/ui-storage.js");
const { state } = await import("../js/store.js");
const { Api } = await import("../js/api.js");
const { setLocale } = await import("../js/i18n.js");

test("STATUS_LABEL 覆盖全部 11 种任务状态且包含 CANCELLED 中文映射", () => {
  const allStatuses = Object.keys(STATUS_META);
  assert.equal(allStatuses.length, 11);
  assert.deepEqual(Object.keys(STATUS_LABEL).sort(), [...allStatuses].sort());
  assert.equal(STATUS_LABEL.CANCELLED, "已取消");
  assert.equal(STATUS_LABEL.SUCCESS, "已完成");
  assert.equal(STATUS_LABEL.FAILED, "失败");
  assert.equal(STATUS_LABEL.PENDING, "排队中");
});

test("badgeClass 与 badgeIcon 正确处理 CANCELLED、常规状态与未知兜底值", () => {
  assert.equal(badgeClass("CANCELLED"), "storage-badge--cancelled");
  assert.equal(badgeIcon("CANCELLED"), "ph-stop-circle");
  assert.equal(badgeIcon("CANCELLED"), STATUS_META.CANCELLED.icon);

  assert.equal(badgeClass("SUCCESS"), "storage-badge--success");
  assert.equal(badgeIcon("SUCCESS"), "ph-check");
  assert.equal(badgeClass("FAILED"), "storage-badge--failed");
  assert.equal(badgeIcon("FAILED"), "ph-warning");
  assert.equal(badgeClass("PENDING"), "storage-badge--pending");
  assert.equal(badgeIcon("PENDING"), "ph-clock");

  for (const activeStatus of ["DOWNLOADING", "EXTRACTING", "TRANSCRIBING", "TRANSLATING", "BURNING", "SYNTHESIZING", "DUBBING"]) {
    assert.equal(badgeClass(activeStatus), "storage-badge--active");
    assert.equal(badgeIcon(activeStatus), "ph-spinner");
  }

  assert.equal(badgeClass("UNKNOWN_STATUS"), "storage-badge--active");
  assert.equal(badgeIcon("UNKNOWN_STATUS"), "ph-spinner");
});

test("ui-storage 表格渲染 CANCELLED 任务时展示「已取消」徽章、图标且允许勾选清理", async () => {
  createStorageDom();
  state.view = "storage";
  state.tasks = [];

  const origGetStats = Api.getStorageStats;
  const origGetRetention = Api.getRetention;
  Api.getStorageStats = async () => ({
    totalBytes: 512,
    totalTasks: 1,
    runnableTaskCount: 0,
    byKind: { source: 512 },
    byTask: [
      {
        taskId: "task_cancelled_1",
        title: "已取消的任务",
        status: "CANCELLED",
        size: 512,
        artifactCount: 1,
        artifacts: [{ kind: "source", name: "source.mp4", size: 512 }],
        createdAt: Date.now(),
      },
    ],
  });
  Api.getRetention = async () => ({ days: 30, updatedAt: null });

  try {
    setLocale("zh-CN", { persist: false });
    initStorage();
    await new Promise((r) => setTimeout(r, 0));

    const tbody = domBySelector.get("#storageTbody");
    assert.equal(tbody.children.length, 1);
    const row = tbody.children[0];
    const checkbox = row.querySelector('input[type="checkbox"]');
    assert.equal(checkbox.disabled, false);

    const badge = row.querySelector(".storage-badge");
    assert.ok(badge);
    assert.match(badge.className, /\bstorage-badge--cancelled\b/);
    assert.equal(badge.innerHTML, '<i class="ph ph-stop-circle"></i>已取消');

    setLocale("en", { persist: false });
    const enBadge = tbody.children[0].querySelector(".storage-badge");
    assert.match(enBadge.className, /\bstorage-badge--cancelled\b/);
    assert.equal(enBadge.innerHTML, '<i class="ph ph-stop-circle"></i>Canceled');
  } finally {
    setLocale("zh-CN", { persist: false });
    Api.getStorageStats = origGetStats;
    Api.getRetention = origGetRetention;
  }
});
