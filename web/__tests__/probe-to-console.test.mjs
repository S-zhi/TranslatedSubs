import { test } from "node:test";
import assert from "node:assert/strict";

const storageValues = new Map();
const localStorage = {
  getItem(key) { return storageValues.get(key) ?? null; },
  setItem(key, value) { storageValues.set(key, String(value)); },
};
globalThis.localStorage = localStorage;

class MockElement {
  constructor(tagName = "div", value = "") {
    this.tagName = String(tagName).toUpperCase();
    this._value = value;
    this.disabled = false;
    this.checked = false;
    this.hidden = false;
    this.id = "";
    this.name = "";
    this.type = "";
    this.title = "";
    this.className = "";
    this.textContent = "";
    this.placeholder = "";
    this.dataset = {};
    this.files = [];
    this.style = {};
    this.handlers = {};
    this.children = [];
    this.options = [];
    this.focused = false;
    this.classes = new Set();
    this.classList = {
      toggle: (name, force) => {
        if (force === undefined) {
          if (this.classes.has(name)) this.classes.delete(name);
          else this.classes.add(name);
        } else if (force) {
          this.classes.add(name);
        } else {
          this.classes.delete(name);
        }
      },
      add: (...names) => names.forEach((n) => this.classes.add(n)),
      remove: (...names) => names.forEach((n) => this.classes.delete(n)),
      contains: (name) => this.classes.has(name),
    };
  }

  set value(v) {
    this._value = v;
    if (this.type === "file" && v === "") {
      this.files = [];
    }
  }

  get value() {
    return this._value;
  }

  set innerHTML(html) {
    this._html = String(html);
    if (html === "") {
      this.children = [];
      this.options = [];
    }
  }

  get innerHTML() {
    return this._html || "";
  }

  addEventListener(name, cb) {
    (this.handlers[name] ??= []).push(cb);
  }

  dispatchEvent(event) {
    const type = event?.type;
    for (const cb of this.handlers[type] || []) {
      cb(event);
    }
    return true;
  }

  async dispatchAsync(event) {
    const type = event?.type;
    return Promise.all((this.handlers[type] || []).map((cb) => cb(event)));
  }

  click() {
    this.dispatchEvent({ type: "click", preventDefault() {}, target: this });
  }

  focus() {
    this.focused = true;
  }

  append(...nodes) {
    for (const node of nodes) {
      this.children.push(node);
      if (node instanceof MockElement && node.tagName === "OPTION") {
        this.options.push(node);
      }
    }
  }

  appendChild(node) {
    this.append(node);
    return node;
  }

  replaceChildren(...nodes) {
    this.children = [];
    this.options = [];
    this.append(...nodes);
  }

  querySelector(selector) {
    return this.nodes?.get(selector) || null;
  }

  querySelectorAll(selector) {
    if (selector === ".param") return this.params || [];
    if (selector === "select, input") return this.controls || [];
    if (selector === 'input[name="needSubtitle"]') return this.radios || [];
    return [];
  }
}

class MockDocument {
  constructor() {
    this.nodes = new Map();
    this.handlers = {};
    this.body = { dataset: { route: "tasks" } };
  }

  querySelector(selector) {
    return this.nodes.get(selector) || null;
  }

  querySelectorAll() {
    return [];
  }

  createElement(tag) {
    return new MockElement(tag);
  }

  addEventListener(name, cb) {
    (this.handlers[name] ??= []).push(cb);
  }

  dispatchEvent(event) {
    const type = event?.type;
    for (const cb of this.handlers[type] || []) {
      cb(event);
    }
    return true;
  }

  async dispatchAsync(event) {
    const type = event?.type;
    return Promise.all((this.handlers[type] || []).map((cb) => cb(event)));
  }
}

globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://127.0.0.1:8000", API_TIMEOUT_MS: 15000 },
  localStorage,
};
globalThis.requestAnimationFrame ??= () => 1;
globalThis.document = new MockDocument();

const { Api } = await import("../js/api.js");
const { state, setView } = await import("../js/store.js");
const {
  PROBE_PREFILL_EVENT,
  buildProbeTaskPrefill,
  renderHistoryItem,
  renderResult,
  sendProbeToConsole,
} = await import("../js/ui-probe.js");
const {
  initConsole,
  resolveMatchedSourceLanguage,
} = await import("../js/ui-console.js");

function setupConsoleDom() {
  const doc = new MockDocument();
  globalThis.document = doc;
  const make = (selector, tag = "div", value = "") => {
    const node = new MockElement(tag, value);
    doc.nodes.set(selector, node);
    return node;
  };
  const engine = make("#engine", "select", "deepseek");
  engine.id = "engine";
  const sourceLang = make("#sourceLang", "select", "en");
  sourceLang.id = "sourceLang";
  const targetLang = make("#targetLang", "select", "zh-CN");
  targetLang.id = "targetLang";
  const model = make("#model", "select", "local:tiny");
  model.id = "model";
  const quality = make("#quality", "select", "480p");
  quality.id = "quality";
  for (const [val, text] of [
    ["best", "原画最佳 (best)"],
    ["1080p", "1080P 高清"],
    ["720p", "720P 标清"],
    ["480p", "480P 省流 (默认)"],
    ["audio_only", "仅提取音频"],
  ]) {
    const opt = new MockElement("option", val);
    opt.textContent = text;
    quality.append(opt);
  }

  make("#whisperModelHint");
  const urlInput = make("#url", "input", "");
  const videoFile = make("#videoFile", "input", "");
  videoFile.type = "file";
  const uploadBtn = make("#uploadBtn", "button");
  make("#urlHint");
  make("#consoleBar");
  make("#submitBtn", "button");
  const toastNode = make("#toast");
  const toastSpan = new MockElement("span");
  toastNode.querySelector = (sel) => (sel === "span" ? toastSpan : null);
  make("#ttsHint");
  make("#qualityHint");

  const form = make("#taskForm", "form");
  const needSubtitle = new MockElement("input", "on");
  const mode = new MockElement("input", "mono");
  const burn = new MockElement("input", "hard");
  const ttsEnabled = new MockElement("input");
  const ttsVoice = new MockElement("input", "auto");
  const originalVoiceMode = new MockElement("input", "keep");
  form.elements = { needSubtitle, mode, burn, ttsEnabled, ttsVoice, originalVoiceMode };

  const params = new MockElement();
  params.controls = [sourceLang, targetLang, model, engine];
  params.params = [params];
  params.querySelector = () => null;
  form.querySelector = (sel) => (sel === ".params" ? params : null);
  form.radios = [needSubtitle];

  return { doc, form, urlInput, videoFile, sourceLang, targetLang, engine, quality, submitBtn: doc.nodes.get("#submitBtn"), qualityHint: doc.nodes.get("#qualityHint"), toastSpan };
}

test("buildProbeTaskPrefill normalizes valid probe records and rejects invalid inputs", () => {
  assert.equal(buildProbeTaskPrefill(null), null);
  assert.equal(buildProbeTaskPrefill({ ok: false, url: "https://example.com/v" }), null);
  assert.equal(buildProbeTaskPrefill({ ok: true, url: "ftp://example.com/v" }), null);

  const detail = buildProbeTaskPrefill(
    {
      ok: true,
      url: "https://example.com/short",
      webpageUrl: "https://example.com/watch?v=1",
      title: "Demo Video",
      extractor: "youtube",
      duration: 125,
      formatsCount: 4,
      language: "ja",
      availableQualities: ["1080p", "720p"],
      formats: [{ resolution: "1080p" }],
    },
    "https://fallback.example/v",
  );

  assert.equal(detail.url, "https://example.com/watch?v=1");
  assert.equal(detail.probe.ok, true);
  assert.equal(detail.probe.language, "ja");
  assert.deepEqual(detail.probe.availableQualities, ["1080p", "720p"]);
  assert.equal(detail.probe.formatsCount, 4);

  const fallbackDetail = buildProbeTaskPrefill({ ok: true }, "https://fallback.example/v");
  assert.equal(fallbackDetail.url, "https://fallback.example/v");
});

test("resolveMatchedSourceLanguage matches exact codes, primary subtags, and rejects unsupported codes", () => {
  const available = ["auto", "en", "zh", "ja", "ko", "bn", "ur"];
  assert.equal(resolveMatchedSourceLanguage("en", available), "en");
  assert.equal(resolveMatchedSourceLanguage("JA", available), "ja");
  assert.equal(resolveMatchedSourceLanguage("zh-CN", available), "zh");
  assert.equal(resolveMatchedSourceLanguage("zh_TW", available), "zh");
  assert.equal(resolveMatchedSourceLanguage("en-US", available), "en");
  assert.equal(resolveMatchedSourceLanguage("auto", available), null);
  assert.equal(resolveMatchedSourceLanguage("bn", available), null);
  assert.equal(resolveMatchedSourceLanguage("ur", available), null);
  assert.equal(resolveMatchedSourceLanguage("pt-BR", available), null);
  assert.equal(resolveMatchedSourceLanguage("", available), null);
});

test("probe result and history item create buttons switch to tasks and dispatch prefill event", () => {
  const doc = new MockDocument();
  globalThis.document = doc;
  const dispatched = [];
  doc.addEventListener(PROBE_PREFILL_EVENT, (e) => dispatched.push(e.detail));

  setView("other-settings");
  const resultBox = new MockElement();
  renderResult(resultBox, { ok: true, title: "Talk", language: "en", availableQualities: ["720p"] }, "https://example.com/talk");
  const resultBtn = resultBox.children[1].children.find((node) => node.className === "probe-result__actions")?.children[0];
  assert.ok(resultBtn, "successful probe result renders create button");
  resultBtn.click();
  assert.equal(state.view, "tasks");
  assert.equal(dispatched.length, 1);
  assert.equal(dispatched[0].url, "https://example.com/talk");

  const failBox = new MockElement();
  renderResult(failBox, { ok: false, reason: "403" }, "https://example.com/fail");
  assert.equal(failBox.children[1].children.find((node) => node.className === "probe-result__actions"), undefined);

  setView("other-settings");
  const refs = { input: new MockElement("input"), bar: new MockElement(), hint: new MockElement(), refresh: async () => {} };
  const okItem = renderHistoryItem({ id: "p1", ok: true, url: "https://example.com/hist", language: "zh-CN", createdAt: Date.now() }, refs);
  const okActions = okItem.children[3].children;
  assert.equal(okActions.length, 3);
  assert.match(okActions[0].innerHTML, /创建任务/);
  okActions[0].click();
  assert.equal(state.view, "tasks");
  assert.equal(dispatched.length, 2);
  assert.equal(dispatched[1].url, "https://example.com/hist");
  assert.equal(dispatched[1].probe.language, "zh-CN");

  const failItem = renderHistoryItem({ id: "p2", ok: false, url: "https://example.com/bad", reason: "err", createdAt: Date.now() }, refs);
  assert.equal(failItem.children[3].children.length, 2);
  assert.equal(sendProbeToConsole({ ok: false, url: "https://example.com/bad" }), false);
});

test("console consumes probe prefill, skips redundant probe on submit, and handles boundaries", async (t) => {
  const dom = setupConsoleDom();
  let probeCalls = 0;
  const createdPayloads = [];

  t.mock.method(Api, "listTranslationEngines", async () => [
    { id: "deepseek", name: "DeepSeek", enabled: true, availability: "AVAILABLE" },
    { id: "local-opus-en-zh", name: "本地 CPU 英译中", enabled: true, modelStatus: "READY" },
  ]);
  t.mock.method(Api, "listVideoLanguages", async () => ["en", "zh", "ja", "ko"]);
  t.mock.method(Api, "listTargetLanguages", async () => ["zh-CN", "en"]);
  t.mock.method(Api, "listLocalModels", async () => [{ name: "tiny", label: "Whisper tiny", status: "READY" }]);
  t.mock.method(Api, "getModelSettings", async () => ({ whisper: { runtimeManaged: true, enabled: true, model: "local:tiny" } }));
  t.mock.method(Api, "probeVideo", async () => {
    probeCalls += 1;
    return { ok: true, availableQualities: ["480p"] };
  });
  t.mock.method(Api, "createTask", async (payload) => {
    createdPayloads.push(payload);
    return { id: "task-created-1", status: "PENDING" };
  });
  t.mock.method(Api, "subscribeProgress", () => () => {});

  initConsole();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));

  // 1. 模拟之前选择了本地视频并触发输入事件，再切换回 URL 防抖输入，最后从探针一键回填
  const localFile = { name: "local.mp4", type: "video/mp4" };
  dom.videoFile.files = [localFile];
  dom.videoFile.dispatchEvent({ type: "change" });
  assert.equal(dom.urlInput.dataset.sourceType, "upload");

  // 切换到非锁定的 deepseek，测试源语言预选（zh-CN -> zh）与可用画质复用
  dom.engine.value = "deepseek";
  dom.engine.dispatchEvent({ type: "change" });

  setView("other-settings");
  const ok = sendProbeToConsole({
    ok: true,
    webpageUrl: "https://example.com/watch?v=zh1",
    title: "中文演示视频",
    language: "zh-CN",
    availableQualities: ["1080p", "720p"],
    formatsCount: 2,
  });
  assert.equal(ok, true);
  assert.equal(state.view, "tasks");
  assert.equal(dom.urlInput.value, "https://example.com/watch?v=zh1");
  assert.equal(dom.urlInput.dataset.sourceType, "url");
  assert.equal(dom.videoFile.value, "");
  assert.equal(dom.sourceLang.value, "zh");
  assert.equal(dom.urlInput.focused, true);
  assert.equal(dom.submitBtn.disabled, false);
  assert.match(dom.qualityHint.textContent, /1080P \/ 720P/);
  assert.match(dom.toastSpan.textContent, /已从探针带入链接并预选源语言/);
  assert.equal(probeCalls, 0);

  // 直接提交：复用探针状态，不再请求 Api.probeVideo
  await dom.form.dispatchAsync({ type: "submit", preventDefault() {} });
  assert.equal(probeCalls, 0);
  assert.equal(createdPayloads.length, 1);
  assert.equal(createdPayloads[0].url, "https://example.com/watch?v=zh1");
  assert.equal(createdPayloads[0].sourceLang, "zh");

  // 1b. 先输入 URL 启动防抖定时器，再从探针回填应取消旧定时器，不会延迟发起重复探测
  dom.urlInput.value = "https://example.com/old-typing";
  dom.urlInput.dispatchEvent({ type: "input" });
  sendProbeToConsole({
    ok: true,
    url: "https://example.com/after-typing",
    language: "ko",
    availableQualities: ["720p"],
  });
  assert.equal(dom.urlInput.value, "https://example.com/after-typing");
  assert.equal(dom.sourceLang.value, "ko");
  assert.equal(probeCalls, 0);

  // 2. 边界：选中本地翻译引擎锁定时，保持 en -> zh-CN 锁定不被覆盖
  dom.engine.value = "local-opus-en-zh";
  dom.engine.dispatchEvent({ type: "change" });
  assert.equal(dom.sourceLang.disabled, true);
  sendProbeToConsole({
    ok: true,
    url: "https://example.com/ja-video",
    language: "ja",
    availableQualities: ["480p"],
  });
  assert.equal(dom.urlInput.value, "https://example.com/ja-video");
  assert.equal(dom.sourceLang.value, "en");
  assert.equal(dom.targetLang.value, "zh-CN");
  assert.match(dom.toastSpan.textContent, /源语言因本地翻译引擎保持锁定/);
  assert.equal(probeCalls, 0);

  // 3. 边界：非法或失败的预填事件应被静默忽略，不覆盖既有表单值
  dom.doc.dispatchEvent({ type: PROBE_PREFILL_EVENT, detail: { url: "not-a-url", probe: { ok: true } } });
  dom.doc.dispatchEvent({ type: PROBE_PREFILL_EVENT, detail: { url: "https://example.com/ignored", probe: { ok: false } } });
  assert.equal(dom.urlInput.value, "https://example.com/ja-video");
  assert.equal(probeCalls, 0);
});

test("failed probes render localized download hints, actions and history details", async () => {
  const { setLocale, translate } = await import("../js/i18n.js");
  const original = globalThis.document;
  const doc = new MockDocument();
  doc.documentElement = {};
  doc.getElementById = () => null;
  globalThis.document = doc;
  const result = {
    ok: false, url: "https://example.com/fail", errorCode: "download_rate_limited",
    reason: "链接探测失败", detail: "请求过于频繁（429），请等待后再试", createdAt: Date.now(),
  };
  try {
    setLocale("fr", { persist: false });
    const box = new MockElement();
    renderResult(box, result, result.url);
    const body = box.children[1];
    assert.equal(body.children[1].textContent, translate("请求过于频繁（429），请等待后再试。"));
    assert.equal(body.children[2].textContent, translate("前往下载与网络设置"));
    const summary = renderHistoryItem(result, {}).children[2];
    assert.equal(summary.textContent, translate(result.reason));
    assert.equal(summary.children.at(-1).textContent, translate(result.detail));
  } finally {
    setLocale("zh-CN", { persist: false });
    globalThis.document = original;
  }
});
