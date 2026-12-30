import test from "node:test";
import assert from "node:assert/strict";
import { initDownloadSettings } from "../js/ui-download-settings.js";

const sentinel = "TS_COOKIE_SENTINEL_WEB";
globalThis.Option = class { constructor(text, value) { Object.assign(this, { text, value }); } };
globalThis.window = { confirm: message => {
  assert.ok(!message.includes(sentinel));
  return true;
} };

function fixture() {
  const controls = { proxy: { value: "" } };
  const calls = [];
  const preview = { domains: [{ domain: "example.test", count: 1 }], totalCount: 1 };
  const state = {
    cookies: { configured: false, mode: "when_needed" },
    proxy: { configured: true, value: "http://saved" },
    browserCookies: { supported: ["safari"], available: true },
  };
  const root = { querySelector(selector) {
    return controls[selector.slice(4)] ??= { value: "", replaceChildren() {} };
  } };
  initDownloadSettings(root, { async downloadSettings(path, method, data) {
    calls.push([path, method, data]);
    if (path === "/cookies/preview") {
      if (data.get("file").size === 0) throw new Error("文件为空");
      return preview;
    }
    if (path === "/cookies/file") Object.assign(state.cookies, preview, {
      mode: "when_needed", configured: true, source: "file", readable: true,
    });
    if (path === "/cookies/browser") Object.assign(state.cookies, {
      configured: true, source: "browser", browser: data.browser,
    });
    if (method === "PATCH") state.cookies.mode = data.mode;
    if (method === "DELETE") state.cookies = { mode: "off", configured: false };
    if (path === "/proxy/test") return data.proxy === "http://draft"
      ? { ok: true, elapsedMs: 53 } : { ok: false, error: "timeout" };
    if (path === "/proxy") state.proxy = { configured: !!data.proxy, value: data.proxy };
    return state;
  } });
  const upload = text => controls.file.onchange({ target: { files: [new Blob([text])] } });
  return { controls, calls, upload };
}

test("preview precedes confirmation, cancellation and invalid replacement leave settings intact", async () => {
  const { controls, calls, upload } = fixture();
  await upload(sentinel);
  assert.deepEqual(calls.map(c => c[0]), ["/cookies/preview", "/cookies/file"]);
  assert.equal(calls[0][2], calls[1][2]);
  assert.match(controls.domains.textContent, /example.test/);
  assert.ok(!JSON.stringify(controls).includes(sentinel));
  const yes = window.confirm;
  window.confirm = () => false;
  try {
    await upload(sentinel);
    controls.read.onclick();
    assert.equal(calls.length, 3);
  } finally { window.confirm = yes; }
  await upload("");
  assert.equal(controls.notice.textContent, "文件为空");
  assert.match(controls.domains.textContent, /example.test/);
  await upload(sentinel + "_REPLACEMENT");
  assert.equal(calls.at(-1)[1], "PUT");
  await controls.read.onclick();
  assert.deepEqual(calls.at(-1), ["/cookies/browser", "POST", { browser: "safari", confirm: true }]);
  assert.equal(controls.read.textContent, "重新读取");
  controls.mode.value = "off";
  await controls.mode.onchange();
  assert.deepEqual(calls.at(-1), ["/cookies", "PATCH", { mode: "off" }]);
  await controls.delete.onclick();
  assert.equal(calls.at(-1)[1], "DELETE");
  assert.equal(controls.source.textContent, "未配置");
});

test("proxy test displays elapsed time or timeout without saving the draft", async () => {
  const { controls, calls } = fixture();
  controls.proxy.value = "http://draft";
  await controls.test.onclick();
  assert.match(controls.notice.textContent, /成功.*53 ms/);
  controls.proxy.value = "http://unreachable";
  await controls.test.onclick();
  assert.match(controls.notice.textContent, /失败.*超时/);
  assert.deepEqual(calls.map(c => c[0]), ["/proxy/test", "/proxy/test"]);
  await controls.save.onclick();
  assert.equal(calls.at(-1)[1], "PUT");
  await controls.clear.onclick();
  assert.deepEqual(calls.at(-1)[2], { proxy: null });
});

test("settings, confirmations, hints and retry controls use the selected language", async (t) => {
  const { setLocale, translate } = await import("../js/i18n.js");
  const { LOCALIZED_TEXT } = await import("../js/locales.js");
  const { appendDownloadLink, proxyMessage } = await import("../js/ui-download-settings.js");
  const { chooseRetrySettings, errorHint } = await import("../js/ui-queue.js");
  const prompts = [];
  const listeners = [];
  let dialog;
  globalThis.document = {
    documentElement: {}, getElementById: () => null,
    addEventListener(type, fn) { if (type === "localechange") listeners.push(fn); },
    dispatchEvent() { listeners.forEach(fn => fn()); },
    createElement: () => ({
      addEventListener(type, fn) { this[type] = fn; },
      showModal() {}, remove() {},
    }),
    body: { append(node) { dialog = node; } },
  };
  t.mock.method(window, "confirm", message => { prompts.push(message); return true; });
  t.after(() => {
    setLocale("zh-CN", { persist: false });
    delete globalThis.document;
  });

  const { controls, upload } = fixture();
  for (const locale of Object.keys(LOCALIZED_TEXT)) {
    setLocale(locale, { persist: false });
    prompts.length = 0;
    await upload(sentinel);
    assert.equal(controls.source.textContent, translate("导入文件"));
    assert.equal(controls.domains.textContent, translate("1 条 · example.test (1)"));
    assert.equal(controls.notice.textContent, translate("设置已更新"));
    assert.equal(controls["proxy-status"].textContent, translate("已配置"));
    assert.equal(prompts[0], controls.domains.textContent + "\n" + translate("确认保存并替换当前 Cookie？"));
    await controls.read.onclick();
    assert.equal(controls.source.textContent, translate("浏览器 · safari"));
    assert.equal(controls.read.textContent, translate("重新读取"));
    assert.match(prompts[1], /safari/);
    await controls.delete.onclick();
    assert.equal(prompts.length, 3);
    assert.doesNotMatch(prompts.join(""), /\p{Script=Han}|TS_COOKIE_SENTINEL_WEB|⟦/u);
    await upload("");
    assert.equal(controls.notice.textContent, translate("文件为空"));

    controls.proxy.value = "http://draft";
    await controls.test.onclick();
    assert.equal(controls.notice.textContent, translate("连接成功 · 53 ms"));
    for (const error of ["timeout", "invalid_proxy", "proxy_auth_required", "connect_failed"]) {
      assert.doesNotMatch(proxyMessage({ ok: false, error }), /\p{Script=Han}/u);
    }
    for (const code of ["download_network", "download_forbidden", "download_login_required", "download_rate_limited"]) {
      const hint = errorHint("", code);
      assert.ok(hint);
      assert.doesNotMatch(hint, /\p{Script=Han}/u);
      let button;
      appendDownloadLink({ append(node) { button = node; } }, code);
      assert.equal(button.textContent, translate("前往下载与网络设置"));
    }
    const choice = chooseRetrySettings();
    for (const key of ["重试下载", "使用最新下载设置", "沿用原任务设置", "取消"]) {
      assert.ok(dialog.innerHTML.includes(translate(key)), locale + key);
    }
    dialog.returnValue = "latest";
    dialog.close();
    assert.equal(await choice, "latest");
  }
  setLocale("zh-CN", { persist: false });
  assert.equal(controls.notice.textContent, "连接成功 · 53 ms");
  assert.equal(controls.proxy.value, "http://draft");
});

test("settings errors display only known messages, never raw server details", async () => {
  const { setLocale } = await import("../js/i18n.js");
  globalThis.document = { documentElement: {}, getElementById: () => null, dispatchEvent() {} };
  const controls = {};
  const root = { querySelector(id) { return controls[id] ??= { value: "" }; } };
  let message = "请导入 Netscape 格式的 cookies.txt";
  initDownloadSettings(root, { async downloadSettings() {
    throw Object.assign(new Error("下载设置操作失败：" + sentinel), {
      status: 422, detail: { message, suggestion: sentinel },
    });
  } });
  try {
    setLocale("en", { persist: false });
    await controls["#dl-save"].onclick();
    assert.equal(controls["#dl-notice"].textContent, "Import cookies.txt in Netscape format.");
    message = sentinel;
    await controls["#dl-save"].onclick();
    assert.equal(controls["#dl-notice"].textContent, "Download settings operation failed");
  } finally {
    setLocale("zh-CN", { persist: false });
    delete globalThis.document;
  }
});

test("the settings panel and accessibility labels switch languages and restore Chinese", async () => {
  const { readFile } = await import("node:fs/promises");
  const { setLocale, setTranslatedText, translate } = await import("../js/i18n.js");
  const { LOCALIZED_TEXT } = await import("../js/locales.js");
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  const panel = html.split('id="downloadSettings"')[1].split('id="dl-notice"')[0];
  const element = label => ({
    nodeType: 1, closest: () => null, label,
    hasAttribute: name => name === "aria-label" && !!label,
    getAttribute() { return this.label; },
    setAttribute(name, value) { this.label = value; },
  });
  const root = element();
  const labels = Array.from(panel.matchAll(/aria-label="([^"]+)"/g), m => element(m[1]));
  assert.deepEqual(labels.map(node => node.label), ["浏览器", "下载代理"]);
  const sources = Array.from(panel.matchAll(/>([^<>]+)</g), m => m[1].trim()).filter(Boolean);
  assert.ok(sources.includes("下载与网络"));
  const nodes = sources.map(nodeValue => ({ nodeType: 3, parentElement: root, nodeValue }));
  const action = { set textContent(value) { this.firstChild = { nodeType: 3, nodeValue: value, parentElement: root }; } };
  globalThis.NodeFilter = { SHOW_ELEMENT: 1, SHOW_TEXT: 4 };
  globalThis.document = {
    documentElement: root, getElementById: () => null, dispatchEvent() {},
    createTreeWalker() {
      const remaining = [...nodes, ...labels, action.firstChild];
      return { nextNode() { return this.currentNode = remaining.shift(); } };
    },
  };
  try {
    setLocale("en", { persist: false });
    setTranslatedText(action, "前往下载与网络设置");
    for (const locale of [...Object.keys(LOCALIZED_TEXT), "zh-CN"]) {
      setLocale(locale, { persist: false });
      assert.deepEqual(labels.map(n => n.label), [translate("浏览器"), translate("下载代理")]);
      assert.equal(action.firstChild.nodeValue, translate("前往下载与网络设置"));
      assert.deepEqual(nodes.map(n => n.nodeValue), sources.map(s => translate(s)));
      if (locale !== "zh-CN") assert.doesNotMatch(nodes.map(n => n.nodeValue).join(""), /\p{Script=Han}/u);
    }
  } finally {
    delete globalThis.document;
    delete globalThis.NodeFilter;
  }
});
