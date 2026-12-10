/* 仅下载视频任务（needSubtitle=false）在队列完成态的「下载字幕」按钮状态单测（#497）。 */

import { test } from "node:test";
import assert from "node:assert/strict";

/* ---- 极简 DOM 桩：只覆盖 ui-queue / store / api / toast 的调用面 ---- */
function makeElement(tag) {
  const element = {
    tag,
    className: "",
    innerHTML: "",
    textContent: "",
    title: "",
    hidden: false,
    disabled: false,
    type: "",
    dataset: {},
    style: {},
    children: [],
    listeners: {},
    classList: {
      add(...names) { for (const n of names) element.className += " " + n; },
      remove() {},
      toggle() {},
    },
    setAttribute(name, value) { if (name === "aria-label") element.ariaLabel = value; },
    addEventListener(type, callback) { element.listeners[type] = callback; },
    click() { element.listeners.click?.({ target: element }); },
    append(...nodes) { element.children.push(...nodes); },
    replaceChildren(...nodes) { element.children = nodes; },
    insertBefore(node, ref) {
      const i = ref ? element.children.indexOf(ref) : -1;
      if (i < 0) element.children.push(node); else element.children.splice(i, 0, node);
      return node;
    },
    remove() { element.removed = true; },
    querySelector(selector) {
      if (selector === ".qrow__status" || selector === ".qrow__status i"
        || selector === ".qrow__title"
        || selector === ".qrow__url" || selector === ".qrow__badge"
        || selector === ".qrow__meta" || selector === ".qrow__dyn"
        || selector === ".qrow__actions" || selector === ".qrow__error"
        || selector === ".progress-line__step" || selector === ".progress-line__pct"
        || selector === "span") {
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

const listEl = makeElement("div");
globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => "", setItem: () => {}, removeItem: () => {} },
  open: (...args) => { window.openCalls.push(args); return {}; },
  openCalls: [],
};
globalThis.document = {
  createElement: makeElement,
  createDocumentFragment() { return { append() {} }; },
  querySelector(selector) {
    if (selector === "#taskList") return listEl;
    if (selector === "#toast") {
      document.__toast ??= makeElement("div");
      return document.__toast;
    }
    return null;
  },
  dispatchEvent() {},
};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.CustomEvent = class { constructor(type, detail) { this.type = type; this.detail = detail; } };

const { initQueue, subtitleBtn, download, ttsStatusLabel } = await import("../js/ui-queue.js");
const { state } = await import("../js/store.js");

function successTask(overrides = {}) {
  return {
    id: "task_v_" + Math.random().toString(36).slice(2, 8),
    title: "示例视频",
    url: "https://example.com/watch?v=1",
    status: "SUCCESS",
    progress: 100,
    sourceLang: "en",
    targetLang: "zh",
    mode: "translate",
    burn: "soft",
    model: "small",
    needSubtitle: true,
    ttsEnabled: false,
    ...overrides,
  };
}

function actionButtonsOf(row) {
  const actions = row.querySelector(".qrow__actions");
  const byLabel = new Map();
  for (const b of actions.children) {
    const label = b.ariaLabel || b.title;
    byLabel.set(label, b);
  }
  return byLabel;
}

initQueue({ listSelector: "#taskList" });

test("needSubtitle=false 的成功任务：下载字幕按钮禁用并提示未生成字幕", async () => {
  const task = successTask({ needSubtitle: false });
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [task] });
  const { loadTasks } = await import("../js/store.js");
  await loadTasks();
  const row = listEl.children[0];
  assert.ok(row, "队列应渲染出任务行");
  const buttons = actionButtonsOf(row);
  const subBtn = buttons.get("下载字幕");
  assert.ok(subBtn, "下载字幕按钮应保留占位");
  assert.equal(subBtn.disabled, true, "仅下载视频任务应禁用下载字幕按钮");
  assert.equal(subBtn.title, "该任务未生成字幕");
});

test("needSubtitle=true 的成功任务：下载字幕按钮可用且点击打开字幕下载", () => {
  const task = successTask({ needSubtitle: true });
  const btn = subtitleBtn(task);
  assert.equal(btn.disabled, false);
  assert.equal(btn.title, "下载字幕");
  window.openCalls.length = 0;
  btn.click();
  assert.equal(window.openCalls.length, 1, "点击后应新标签页请求字幕下载");
  assert.match(String(window.openCalls[0][0]), /\/api\/tasks\/[^/]+\/subtitle$/);
  assert.equal(window.openCalls[0][1], "_blank");
});

test("download() 防御性拦截：needSubtitle=false 时不再打开错误响应", () => {
  const task = successTask({ needSubtitle: false });
  window.openCalls.length = 0;
  download(task, "subtitle");
  assert.equal(window.openCalls.length, 0, "纯视频任务不应打开 /subtitle 新标签页");
  assert.match(document.__toast.innerHTML, /ph-closed-captioning/);
  assert.equal(document.__toast.querySelector("span").textContent, "该任务未生成字幕");
});

test("download() 对视频任务不受影响", () => {
  const task = successTask({ needSubtitle: true });
  window.openCalls.length = 0;
  download(task, "video");
  assert.equal(window.openCalls.length, 1);
  assert.match(String(window.openCalls[0][0]), /\/api\/tasks\/[^/]+\/download$/);
});

test("ttsStatus=MISSING 时隐藏配音下载按钮，并在刷新后实时移除失效入口", async () => {
  assert.equal(ttsStatusLabel("MISSING"), "配音已清理");

  const taskId = "task_dubbed_cleanup_1";
  const withDub = successTask({
    id: taskId,
    ttsEnabled: true,
    ttsStatus: "SUCCESS",
    resourceStatus: "AVAILABLE",
    outputs: {
      video: `/api/tasks/${taskId}/download`,
      subtitle: `/api/tasks/${taskId}/subtitle`,
      dubbedVideo: `/api/tasks/${taskId}/dubbed`,
    },
  });
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [withDub] });
  const { loadTasks } = await import("../js/store.js");
  await loadTasks();

  const row = listEl.children.find((node) => node.dataset.id === taskId);
  assert.ok(row, "队列应渲染出带配音的任务行");
  assert.ok(actionButtonsOf(row).has("下载配音视频"), "配音可用时应显示下载配音视频按钮");

  const withoutDub = {
    ...withDub,
    ttsStatus: "MISSING",
    outputs: {
      video: `/api/tasks/${taskId}/download`,
      subtitle: `/api/tasks/${taskId}/subtitle`,
    },
  };
  // 1) 同行复用更新（in-place updateRow / applyDynamic）应立即移除失效按钮
  const { setPreviewId } = await import("../js/store.js");
  state.tasks = [withoutDub];
  setPreviewId(taskId);
  const buttonsInPlace = actionButtonsOf(row);
  assert.equal(buttonsInPlace.has("下载配音视频"), false, "同行复用更新时应实时移除下载配音视频按钮");
  assert.ok(buttonsInPlace.has("下载视频"), "主视频下载按钮应保持保留");

  // 2) 全量 loadTasks() 刷新后同样不暴露失效的配音下载按钮
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => [withoutDub] });
  await loadTasks();
  const rowAfter = listEl.children.find((node) => node.dataset.id === taskId);
  assert.ok(rowAfter, "刷新后队列应保留该任务行");
  const buttonsAfter = actionButtonsOf(rowAfter);
  assert.equal(buttonsAfter.has("下载配音视频"), false, "配音被清理后应隐藏下载配音视频按钮");
  assert.ok(buttonsAfter.has("下载视频"), "主视频下载按钮应保持保留");
});