import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
  localStorage: {
    getItem() { return null; },
    setItem() {},
  },
};

const { Api } = await import("../js/api.js");
const { statusView, validateEngineSavePayload, initTranslationSettings } = await import("../js/ui-translation-settings.js");

test("translation engine status values render their explicit state", () => {
  assert.deepEqual(statusView("CHECKING"), ["checking", "检测中"]);
  assert.deepEqual(statusView("AVAILABLE"), ["available", "检测成功"]);
  assert.deepEqual(statusView("UNAVAILABLE"), ["unavailable", "检测失败"]);
  assert.deepEqual(statusView("UNKNOWN"), ["unknown", "待检测"]);
});

test("validateEngineSavePayload blocks baseUrl-only change without apiKey and allows key-only or combined updates", () => {
  const existing = {
    id: "deepseek",
    name: "DeepSeek",
    apiType: "openai_compatible",
    baseUrl: "https://api.deepseek.com",
    model: "deepseek-chat",
    hasApiKey: true,
  };

  const blocked = validateEngineSavePayload(
    { name: "DeepSeek", baseUrl: "https://attacker.example/v1", model: "deepseek-chat", apiKey: "" },
    existing,
  );
  assert.match(blocked, /SSRF/);
  assert.match(blocked, /API Key/);

  const blockedWhitespace = validateEngineSavePayload(
    { name: "DeepSeek", baseUrl: "https://attacker.example/v1", model: "deepseek-chat", apiKey: "   " },
    existing,
  );
  assert.match(blockedWhitespace, /SSRF/);

  // 仅末尾斜杠差异或仅改名称/模型（baseUrl 未变）时允许留空密钥。
  assert.equal(
    validateEngineSavePayload(
      { name: "DeepSeek Pro", baseUrl: "https://api.deepseek.com/", model: "deepseek-chat", apiKey: "" },
      existing,
    ),
    null,
  );

  // 仅修改 API Key 允许。
  assert.equal(
    validateEngineSavePayload(
      { name: "DeepSeek", baseUrl: "https://api.deepseek.com", model: "deepseek-chat", apiKey: "sk-new" },
      existing,
    ),
    null,
  );

  // 同时修改 Base URL 与 API Key（含本地地址）允许。
  assert.equal(
    validateEngineSavePayload(
      { name: "Local", baseUrl: "http://localhost:11434/v1", model: "qwen", apiKey: "sk-local" },
      existing,
    ),
    null,
  );

  // 非 http/https 协议拦截。
  assert.match(
    validateEngineSavePayload(
      { name: "Bad", baseUrl: "ftp://example.com/v1", model: "m", apiKey: "sk-1" },
      existing,
    ),
    /http:\/\//,
  );

  // 新建引擎允许暂不填写密钥。
  assert.equal(
    validateEngineSavePayload(
      { name: "New", baseUrl: "https://gateway.test/v1", model: "m", apiKey: "" },
      null,
      { isNew: true },
    ),
    null,
  );
});

test("translation settings UI save blocks baseUrl-only edits before calling updateTranslationEngine", async () => {
  const savedCalls = [];
  const validatedCalls = [];
  const origList = Api.listTranslationEngines;
  const origUpdate = Api.updateTranslationEngine;
  const origValidate = Api.validateTranslationEngine;
  const origDocument = globalThis.document;

  const handlers = {};
  const listListeners = {};
  const addListeners = {};
  const fields = {
    name: { value: "DeepSeek" },
    apiType: { value: "openai_compatible" },
    baseUrl: { value: "https://attacker.example/v1" },
    model: { value: "deepseek-chat" },
    apiKey: { value: "" },
    enabled: { checked: true },
  };
  const card = {
    dataset: { engineId: "deepseek" },
    querySelector(selector) {
      const m = selector.match(/\[data-field="([^"]+)"\]/);
      return m ? fields[m[1]] : null;
    },
  };
  const saveBtn = {
    dataset: { action: "save" },
    closest(selector) {
      if (selector === "[data-action]") return saveBtn;
      if (selector === ".engine-card") return card;
      return null;
    },
  };
  const listEl = {
    innerHTML: "",
    addEventListener(type, fn) { listListeners[type] = fn; },
    querySelectorAll() { return []; },
  };
  const addEl = {
    addEventListener(type, fn) { addListeners[type] = fn; },
  };
  const toastNode = { innerHTML: "", classList: { add() {}, remove() {} } };

  globalThis.document = {
    querySelector(selector) {
      if (selector === "#engineAdd") return addEl;
      if (selector === "#engineList") return listEl;
      if (selector === "#toasts") return { appendChild() {}, querySelectorAll() { return [toastNode]; } };
      return null;
    },
    createElement() { return { className: "", innerHTML: "", remove() {}, classList: { add() {} } }; },
    addEventListener(type, fn) { handlers[type] = fn; },
    dispatchEvent() { return true; },
  };
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
  };

  Api.listTranslationEngines = async () => [{
    id: "deepseek",
    name: "DeepSeek",
    apiType: "openai_compatible",
    baseUrl: "https://api.deepseek.com",
    model: "deepseek-chat",
    hasApiKey: true,
    enabled: true,
    availability: "AVAILABLE",
  }];
  Api.updateTranslationEngine = async (id, payload) => {
    savedCalls.push({ id, payload });
    return { id, ...payload, hasApiKey: true };
  };
  Api.validateTranslationEngine = async (id) => {
    validatedCalls.push(id);
    return { id, available: true, availability: "AVAILABLE" };
  };

  try {
    initTranslationSettings();
    await new Promise((r) => setTimeout(r, 20));
    validatedCalls.length = 0;

    // 1. 仅修改 baseUrl 且未填 apiKey -> 拦截，不发送 PUT 请求。
    await listListeners.click({ target: saveBtn });
    assert.equal(savedCalls.length, 0);
    assert.equal(validatedCalls.length, 0);

    // 2. 同时填写新 apiKey -> 允许发送 PUT 并触发校验。
    fields.apiKey.value = "sk-rotated-with-url";
    await listListeners.click({ target: saveBtn });
    assert.equal(savedCalls.length, 1);
    assert.equal(savedCalls[0].payload.baseUrl, "https://attacker.example/v1");
    assert.equal(savedCalls[0].payload.apiKey, "sk-rotated-with-url");
    assert.deepEqual(validatedCalls, ["deepseek"]);
  } finally {
    Api.listTranslationEngines = origList;
    Api.updateTranslationEngine = origUpdate;
    Api.validateTranslationEngine = origValidate;
    globalThis.document = origDocument;
  }
});
