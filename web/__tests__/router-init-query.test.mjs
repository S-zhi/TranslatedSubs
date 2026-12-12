import { test } from "node:test";
import assert from "node:assert/strict";
import { consumeTrialTokenFragment, getApiToken, setApiToken } from "../js/api-auth.js";

const listeners = new Map();
const docListeners = new Map();
const replaceCalls = [];
const pushCalls = [];
const stack = ["/"];
let cursor = 0;

const location = {
  origin: "http://127.0.0.1:8000",
  protocol: "http:",
  hostname: "127.0.0.1",
  pathname: "/",
  search: "",
  hash: "",
  href: "http://127.0.0.1:8000/",
};

function syncLocation(url) {
  const parsed = new URL(url, location.origin);
  location.pathname = parsed.pathname;
  location.search = parsed.search;
  location.hash = parsed.hash;
  location.href = parsed.href;
}

function resetLocation(url) {
  listeners.clear();
  docListeners.clear();
  replaceCalls.length = 0;
  pushCalls.length = 0;
  stack.splice(0, stack.length, url);
  cursor = 0;
  syncLocation(url);
}

globalThis.window = {
  location,
  history: {
    state: null,
    pushState(state, _title, url) {
      this.state = state;
      pushCalls.push(url);
      stack.splice(++cursor);
      stack.push(url);
      syncLocation(url);
    },
    replaceState(state, _title, url) {
      this.state = state;
      replaceCalls.push(url);
      stack[cursor] = url;
      syncLocation(url);
    },
    back() {
      if (cursor > 0) {
        cursor -= 1;
        syncLocation(stack[cursor]);
        listeners.get("popstate")?.();
      }
    },
    forward() {
      if (cursor + 1 < stack.length) {
        cursor += 1;
        syncLocation(stack[cursor]);
        listeners.get("popstate")?.();
      }
    },
  },
  addEventListener(name, fn) {
    listeners.set(name, fn);
  },
};

globalThis.document = {
  title: "",
  body: { dataset: {} },
  addEventListener(name, fn) {
    docListeners.set(name, fn);
  },
  dispatchEvent(event) {
    docListeners.get(event.type)?.(event);
    return true;
  },
};

const store = await import("../js/store.js");
const { initRouter, initialUrlForView } = await import("../js/router.js");

test("initRouter preserves query parameters and multi-value params when normalizing root path", () => {
  resetLocation("/?foo=bar&tag=1&tag=2");
  initRouter();
  assert.equal(store.state.view, "tasks");
  assert.equal(location.pathname + location.search, "/tasks?foo=bar&tag=1&tag=2");
  assert.deepEqual(replaceCalls, ["/tasks?foo=bar&tag=1&tag=2"]);

  // Subsequent navigation drops one-off entry query parameters.
  store.setView("preview");
  assert.equal(location.pathname + location.search, "/preview");
  assert.deepEqual(pushCalls, ["/preview"]);
});

test("initRouter skips redundant replaceState when canonical URL with query already matches", () => {
  resetLocation("/tasks?foo=bar");
  initRouter();
  assert.equal(store.state.view, "tasks");
  assert.equal(location.pathname + location.search, "/tasks?foo=bar");
  assert.deepEqual(replaceCalls, []);
});

test("initRouter preserves extra query params alongside settings tab, legacy aliases, and model kind", () => {
  resetLocation("/settings?tab=plugins&foo=bar");
  initRouter();
  assert.equal(store.state.view, "other-settings");
  assert.equal(store.state.settingsTab, "plugins");
  assert.equal(location.pathname + location.search, "/settings?tab=plugins&foo=bar");
  assert.deepEqual(replaceCalls, []);

  resetLocation("/settings?tab=engines&foo=bar");
  initRouter();
  assert.equal(store.state.view, "other-settings");
  assert.equal(store.state.settingsTab, "engines");
  assert.equal(location.pathname + location.search, "/settings?foo=bar");
  assert.deepEqual(replaceCalls, ["/settings?foo=bar"]);

  resetLocation("/probe?foo=bar");
  initRouter();
  assert.equal(store.state.view, "other-settings");
  assert.equal(store.state.settingsTab, "probe");
  assert.equal(location.pathname + location.search, "/settings?tab=probe&foo=bar");
  assert.deepEqual(replaceCalls, ["/settings?tab=probe&foo=bar"]);

  resetLocation("/model-settings?kind=whisper&foo=bar");
  initRouter();
  assert.equal(store.state.view, "model-settings");
  assert.equal(store.state.modelKind, "whisper");
  assert.equal(location.pathname + location.search, "/model-settings?kind=whisper&foo=bar");
  assert.deepEqual(replaceCalls, []);

  resetLocation("/?tab=plugins&foo=bar");
  initRouter();
  assert.equal(store.state.view, "tasks");
  assert.equal(location.pathname + location.search, "/tasks?tab=plugins&foo=bar");
  assert.deepEqual(replaceCalls, ["/tasks?tab=plugins&foo=bar"]);
});

test("initRouter preserves hash and works cleanly after consumeTrialTokenFragment", () => {
  const token = "0123456789abcdef".repeat(4);
  const base = location.origin;
  try {
    resetLocation(`/?foo=bar#trial_token=${token}`);
    assert.equal(consumeTrialTokenFragment(base), true);
    assert.equal(getApiToken(base), token);
    assert.equal(location.hash, "");
    assert.equal(location.pathname + location.search, "/?foo=bar");

    initRouter();
    assert.equal(store.state.view, "tasks");
    assert.equal(location.pathname + location.search, "/tasks?foo=bar");
    assert.equal(location.hash, "");
    assert.deepEqual(replaceCalls, ["/?foo=bar", "/tasks?foo=bar"]);
  } finally {
    setApiToken(base, "");
  }

  store.setModelKind("llm", { history: false });
  assert.equal(initialUrlForView("tasks", "?foo=bar", undefined), "/tasks?foo=bar");
  assert.equal(initialUrlForView("tasks", "?foo=bar", "#section"), "/tasks?foo=bar#section");
});
