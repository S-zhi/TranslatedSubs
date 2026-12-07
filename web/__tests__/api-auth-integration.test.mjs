import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = { APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" } };
const { Api } = await import("../js/api.js");
const { setApiToken } = await import("../js/api-auth.js");
const calls = [];
globalThis.fetch = async (url, options) => {
  calls.push({ url, options });
  return { ok: true, json: async () => ({ revision: 9, instance: { id: "created" } }) };
};

test("shared REST wrapper authenticates reads, CAS writes and multipart uploads", async () => {
  setApiToken(Api.base, "tab-token");
  await Api.listPluginInstances();
  await Api.createPluginInstance({ name: "test" }, 8);
  await Api.createUploadTask({ file: new File(["media"], "video.mp4", { type: "video/mp4" }), pluginInstances: {} });
  assert.equal(calls.length, 3);
  assert.equal(calls.every(({ options }) => options.headers.authorization === "Bearer tab-token"), true);
  assert.equal(calls[1].options.headers["if-match"], "8");
  assert.equal(calls[1].options.headers["content-type"], "application/json");
  assert.equal(calls[2].options.headers["content-type"], undefined);
  setApiToken(Api.base, "");
});

test("all artifact and file URLs authenticate without losing path queries", () => {
  setApiToken(Api.base, "token&?/#");
  for (const kind of ["source", "subtitle", "dubbed", "video"]) {
    const url = new URL(Api.downloadUrl("task_1", kind));
    assert.equal(url.searchParams.get("token"), "token&?/#");
  }
  const url = new URL(Api.taskFileUrl("task_1", "nested/sub title.srt"));
  assert.equal(url.searchParams.get("token"), "token&?/#");
  assert.equal(url.searchParams.get("path"), "nested/sub title.srt");
  setApiToken(Api.base, "");
});

test("SSE reconnect reads the current credential and disposal cancels further attempts", () => {
  const sources = [];
  const savedSource = globalThis.EventSource;
  const savedTimer = globalThis.setTimeout;
  const savedClear = globalThis.clearTimeout;
  const timers = new Map();
  globalThis.EventSource = class {
    constructor(url) { this.url = url; sources.push(this); }
    addEventListener() {}
    close() { this.closed = true; }
  };
  globalThis.setTimeout = (fn) => { const id = timers.size + 1; timers.set(id, fn); return id; };
  globalThis.clearTimeout = (id) => timers.delete(id);
  try {
    setApiToken(Api.base, "first");
    const stop = Api.subscribeProgress("task_1", () => {});
    assert.equal(new URL(sources[0].url).searchParams.get("token"), "first");
    sources[0].onerror();
    assert.equal(sources[0].closed, true);
    setApiToken(Api.base, "rotated");
    const callback = timers.get(1);
    timers.delete(1);
    callback();
    assert.equal(new URL(sources[1].url).searchParams.get("token"), "rotated");
    sources[1].onerror();
    stop();
    assert.equal(sources[1].closed, true);
    assert.equal(timers.size, 0);
  } finally {
    globalThis.EventSource = savedSource;
    globalThis.setTimeout = savedTimer;
    globalThis.clearTimeout = savedClear;
    setApiToken(Api.base, "");
  }
});

test("401 notifies connection UI and retains the backend status and detail", async () => {
  const events = [];
  globalThis.document = { dispatchEvent: (event) => events.push(event.type) };
  const savedEvent = globalThis.CustomEvent;
  globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
  globalThis.fetch = async () => ({ ok: false, status: 401, text: async () => JSON.stringify({ detail: "未提供有效的 API Token" }) });
  try {
    await assert.rejects(Api.listPluginInstances(), (error) => error.status === 401 && /API Token/.test(error.message));
    assert.deepEqual(events, ["subtrans:api-auth-required"]);
  } finally {
    delete globalThis.document;
    globalThis.CustomEvent = savedEvent;
  }
});

test("XHR upload keeps bearer auth without forcing Content-Type, emits 401 event and retains structured errors", async () => {
  const events = [];
  globalThis.document = { dispatchEvent: (event) => events.push(event.type) };
  const savedEvent = globalThis.CustomEvent;
  globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
  const sentHeaders = [];
  let nextResponse = { status: 401, body: JSON.stringify({ detail: "未提供有效的 API Token" }) };

  class AuthMockXhr {
    constructor() { this.upload = {}; this.headers = {}; this.status = 0; this.responseText = ""; }
    open() {}
    setRequestHeader(k, v) { this.headers[k] = v; }
    abort() {}
    send() {
      sentHeaders.push({ ...this.headers });
      this.status = nextResponse.status;
      this.responseText = nextResponse.body;
      this.onload?.();
    }
  }

  try {
    setApiToken(Api.base, "xhr-token");
    const file = new File(["media"], "auth.mp4", { type: "video/mp4" });
    await assert.rejects(
      Api.createUploadTask(
        { file, pluginInstances: {} },
        { XMLHttpRequest: AuthMockXhr },
      ),
      (error) => error.status === 401 && /API Token/.test(error.message),
    );
    assert.equal(sentHeaders[0].authorization, "Bearer xhr-token");
    assert.equal(sentHeaders[0]["content-type"], undefined);
    assert.deepEqual(events, ["subtrans:api-auth-required"]);

    nextResponse = { status: 422, body: JSON.stringify({ detail: { code: "INVALID_FILE", message: "格式不支持" } }) };
    await assert.rejects(
      Api.createUploadTask(
        { file, pluginInstances: {} },
        { XMLHttpRequest: AuthMockXhr },
      ),
      (error) => error.status === 422 && error.code === "INVALID_FILE" && /格式不支持/.test(error.message),
    );
  } finally {
    delete globalThis.document;
    globalThis.CustomEvent = savedEvent;
    setApiToken(Api.base, "");
  }
});

test("console settings/srt GET reads carry token and trigger token prompt recovery on 401", async () => {
  const savedDocument = globalThis.document;
  const savedEvent = globalThis.CustomEvent;
  const savedFetch = globalThis.fetch;
  const savedLocalStorage = globalThis.window.localStorage;
  const storage = new Map();
  globalThis.window.localStorage = {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  };

  const listeners = new Map();
  const dispatched = [];
  const doc = {
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatchEvent(event) {
      dispatched.push(event.type);
      for (const fn of listeners.get(event.type) || []) fn(event);
    },
    querySelector() { return null; },
  };
  globalThis.document = doc;
  globalThis.CustomEvent = class { constructor(type) { this.type = type; } };

  const formListeners = new Map();
  const clearListeners = new Map();
  const tokenInput = { value: "", focused: false, focus() { this.focused = true; } };
  const feedback = { textContent: "" };
  const baseLabel = { textContent: "" };
  const connectionRoot = {
    open: false,
    querySelector(sel) {
      if (sel === "form") return { addEventListener: (t, fn) => formListeners.set(t, fn) };
      if (sel === "#apiConnectionToken") return tokenInput;
      if (sel === "#apiConnectionFeedback") return feedback;
      if (sel === "#apiConnectionBase") return baseLabel;
      if (sel === "#apiConnectionClear") return { addEventListener: (t, fn) => clearListeners.set(t, fn) };
      return null;
    },
  };

  let viewShown = null;
  let reloaded = 0;
  const { getApiToken } = await import("../js/api-auth.js");
  const { initApiConnection } = await import("../js/ui-api-connection.js");

  try {
    setApiToken(Api.base, "");
    initApiConnection({
      root: connectionRoot,
      base: Api.base,
      reload: () => { reloaded += 1; },
      showSettings: () => { viewShown = "other-settings"; },
    });

    const unauthCalls = [];
    globalThis.fetch = async (url, options) => {
      unauthCalls.push({ url, options });
      return { ok: false, status: 401, text: async () => JSON.stringify({ detail: "未提供有效的 API Token" }) };
    };

    const consoleGetters = [
      () => Api.listVideoLanguages(),
      () => Api.listTargetLanguages(),
      () => Api.listLocalModels(),
      () => Api.listModelWeights(),
      () => Api.getModelSettings(),
      () => Api.listTranslationEngines(),
      () => Api.getAudioSettings(),
    ];
    for (const call of consoleGetters) {
      await assert.rejects(call, (err) => err instanceof Error);
    }

    assert.equal(unauthCalls.length, consoleGetters.length);
    assert.equal(dispatched.filter((t) => t === "subtrans:api-auth-required").length, consoleGetters.length);
    assert.equal(viewShown, "other-settings");
    assert.equal(connectionRoot.open, true);
    assert.equal(tokenInput.focused, true);
    assert.match(feedback.textContent, /API Token/);

    tokenInput.value = "recovered-token";
    formListeners.get("submit")({ preventDefault() {} });
    assert.equal(getApiToken(Api.base), "recovered-token");
    assert.equal(reloaded, 1);

    const authCalls = [];
    globalThis.fetch = async (url, options) => {
      authCalls.push({ url, options });
      return { ok: true, json: async () => ({}) };
    };
    for (const call of consoleGetters) {
      await call();
    }
    assert.equal(authCalls.length, consoleGetters.length);
    assert.equal(authCalls.every(({ options }) => options.headers.authorization === "Bearer recovered-token"), true);
  } finally {
    setApiToken(Api.base, "");
    globalThis.window.localStorage = savedLocalStorage;
    globalThis.document = savedDocument;
    globalThis.CustomEvent = savedEvent;
    globalThis.fetch = savedFetch;
  }
});
