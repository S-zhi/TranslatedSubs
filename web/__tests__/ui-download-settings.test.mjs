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
