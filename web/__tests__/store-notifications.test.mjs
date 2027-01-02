import { test } from "node:test";
import assert from "node:assert/strict";

const storage = new Map();
const notificationCalls = [];
const eventSources = [];

class FakeNotification {
  static permission = "granted";
  static async requestPermission() {
    return "granted";
  }
  constructor(title, opts) {
    notificationCalls.push({ title, opts });
    this.title = title;
    this.opts = opts;
  }
  addEventListener() {}
  close() {}
}

class FakeEventSource {
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.listeners = new Map();
    this.onmessage = null;
    this.onerror = null;
    eventSources.push(this);
  }
  addEventListener(type, fn) {
    this.listeners.set(type, fn);
  }
  removeEventListener(type) {
    this.listeners.delete(type);
  }
  close() {
    this.readyState = 2;
  }
  emit(event, data) {
    const payload = { data: JSON.stringify(data) };
    if (event === "message" && this.onmessage) {
      this.onmessage(payload);
    } else if (this.listeners.has(event)) {
      this.listeners.get(event)(payload);
    }
  }
}

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://127.0.0.1:8000" },
  Notification: FakeNotification,
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  addEventListener() {},
  focus() {},
  dispatchEvent() {},
};
globalThis.localStorage = globalThis.window.localStorage;
globalThis.EventSource = FakeEventSource;

const store = await import("../js/store.js");
await store.notificationsApi().setEnabled(true);

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
    text: async () => JSON.stringify(data),
  };
}

function latestEsFor(id) {
  return [...eventSources].reverse().find((es) => es.url.includes(`/api/tasks/${id}/stream`));
}

test("store 通知时序：存量活跃任务首条 SSE 静默，新建与重试任务首条跃迁与秒级终态均正常弹出通知", async () => {
  notificationCalls.length = 0;
  eventSources.length = 0;

  let nextRoute = "load";
  globalThis.fetch = async (url) => {
    if (new URL(url).pathname === "/api/tasks" && nextRoute === "load") {
      return jsonResponse([
        { id: "existing_running", title: "存量任务", status: "DOWNLOADING", progress: 20 },
      ]);
    }
    if (url.endsWith("/api/tasks") && nextRoute === "create-fast-start") {
      return jsonResponse({ id: "task_start", title: "新建快速开始", status: "PENDING", progress: 0 }, 201);
    }
    if (url.endsWith("/api/tasks") && nextRoute === "create-instant-ok") {
      return jsonResponse({ id: "task_instant_ok", title: "缓存秒完成", status: "PENDING", progress: 0 }, 201);
    }
    if (url.endsWith("/api/tasks") && nextRoute === "create-instant-fail") {
      return jsonResponse({ id: "task_instant_fail", title: "秒级失败", status: "PENDING", progress: 0 }, 201);
    }
    if (url.endsWith("/api/tasks/task_instant_fail/retry")) {
      return jsonResponse({ id: "task_instant_fail", title: "秒级失败", status: "PENDING", progress: 0 });
    }
    throw new Error(`unexpected fetch: ${url}`);
  };

  // 1) 初次加载存量活跃任务：首条 SSE 保持静默
  await store.loadTasks();
  const esExisting = latestEsFor("existing_running");
  assert.ok(esExisting);
  esExisting.emit("message", { id: "existing_running", status: "EXTRACTING", progress: 35 });
  assert.equal(notificationCalls.length, 0);

  // 存量任务后续进入 SUCCESS 仍正常通知
  esExisting.emit("end", { id: "existing_running", status: "SUCCESS", progress: 100 });
  assert.equal(notificationCalls.length, 1);
  assert.equal(notificationCalls[0].title, "任务已完成");
  assert.equal(notificationCalls[0].opts.tag, "subtrans-task-existing_running");

  // 2) 新建任务：首条 SSE 直接为 DOWNLOADING，不吞掉"任务已开始处理"
  nextRoute = "create-fast-start";
  await store.createTask({ url: "https://example.com/1" });
  const esStart = latestEsFor("task_start");
  assert.ok(esStart);
  esStart.emit("message", { id: "task_start", status: "DOWNLOADING", progress: 10 });
  assert.equal(notificationCalls.length, 2);
  assert.equal(notificationCalls[1].title, "任务已开始处理");
  assert.equal(notificationCalls[1].opts.tag, "subtrans-task-task_start");

  // 3) 新建任务秒级完成：首条 SSE 直接 PENDING -> SUCCESS
  nextRoute = "create-instant-ok";
  await store.createTask({ url: "https://example.com/2" });
  const esOk = latestEsFor("task_instant_ok");
  assert.ok(esOk);
  esOk.emit("end", { id: "task_instant_ok", status: "SUCCESS", progress: 100 });
  assert.equal(notificationCalls.length, 3);
  assert.equal(notificationCalls[2].title, "任务已完成");
  assert.equal(notificationCalls[2].opts.tag, "subtrans-task-task_instant_ok");

  // 4) 新建任务秒级失败：首条 SSE 直接 PENDING -> FAILED
  nextRoute = "create-instant-fail";
  await store.createTask({ url: "https://example.com/3" });
  const esFail = latestEsFor("task_instant_fail");
  assert.ok(esFail);
  esFail.emit("end", { id: "task_instant_fail", status: "FAILED", error: "network timeout", progress: 0 });
  assert.equal(notificationCalls.length, 4);
  assert.equal(notificationCalls[3].title, "任务处理失败");
  assert.match(notificationCalls[3].opts.body, /network timeout/);

  // 5) 重试任务：forget + prime 后首条 SSE 直接 DOWNLOADING 也能通知
  await store.retryTask("task_instant_fail");
  const esRetry = latestEsFor("task_instant_fail");
  assert.ok(esRetry && esRetry !== esFail);
  esRetry.emit("message", { id: "task_instant_fail", status: "DOWNLOADING", progress: 5 });
  assert.equal(notificationCalls.length, 5);
  assert.equal(notificationCalls[4].title, "任务已开始处理");
  assert.equal(notificationCalls[4].opts.tag, "subtrans-task-task_instant_fail");

  store.stopAll();
});
