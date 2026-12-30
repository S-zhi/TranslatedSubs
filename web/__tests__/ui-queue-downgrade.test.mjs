import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
};
globalThis.document = {
  documentElement: { lang: "zh-CN", dir: "ltr" },
  getElementById: () => null,
  dispatchEvent() {},
};
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init?.detail; } };

const { downgradeReasonText, ttsStatusLabel, errorHint } = await import("../js/ui-queue.js");
const { setLocale } = await import("../js/i18n.js");

test("downgradeReasonText formats USER_CLEANED without errno", () => {
  assert.equal(downgradeReasonText("USER_CLEANED"), "资源已被用户或系统清理");
});

test("downgradeReasonText formats DISK_FAILURE with errno", () => {
  assert.equal(downgradeReasonText("DISK_FAILURE", 5), "磁盘故障或读写错误 (errno: 5)");
});

test("downgradeReasonText formats VOLUME_MIGRATED", () => {
  assert.equal(downgradeReasonText("VOLUME_MIGRATED"), "存储卷已迁移或卸载");
});

test("downgradeReasonText formats UNKNOWN with errno", () => {
  assert.equal(downgradeReasonText("UNKNOWN", 13), "存储资源丢失 (errno: 13)");
});

test("downgradeReasonText defaults to 存储资源丢失 when reason is null", () => {
  assert.equal(downgradeReasonText(null), "存储资源丢失");
});

test("downgradeReasonText, ttsStatusLabel, and errorHint localize under non-Chinese locales", () => {
  try {
    assert.equal(setLocale("en", { persist: false }), true);
    assert.equal(downgradeReasonText("USER_CLEANED"), "The resource has been cleared by the user or system");
    assert.equal(downgradeReasonText("DISK_FAILURE", 5), "Disk failure or read and write errors (errno: 5)");
    assert.equal(ttsStatusLabel("SUCCESS"), "Dubbing ready");
    assert.equal(ttsStatusLabel("MISSING"), "Dubbing cleaned");
    assert.equal(errorHint("ffmpeg missing libass", ""), "Check whether ffmpeg is installed with <code>libass</code>");
    assert.match(errorHint("HTTP 403 download failed", ""), /yt-dlp/);

    assert.equal(setLocale("fr", { persist: false }), true);
    assert.equal(downgradeReasonText("VOLUME_MIGRATED"), "Le volume de stockage a été migré ou démonté");
    assert.equal(ttsStatusLabel("FAILED"), "Échec du doublage");
    assert.equal(errorHint("", "missing_api_key"), "La clé API n'est pas valide ou n'est pas définie. Veuillez vérifier les paramètres du service ou du moteur de traduction.");
  } finally {
    setLocale("zh-CN", { persist: false });
  }
});

test("download errors offer settings navigation only for download codes", async () => {
  const { appendDownloadLink } = await import("../js/ui-download-settings.js");
  const { state } = await import("../js/store.js");
  document.createElement = () => ({ addEventListener(name, action) { this[name] = action; } });
  const buttons = [];
  for (const code of ["download_login_required", "download_forbidden", "download_rate_limited",
    "download_network", "execution_error", "transcribe_failed"]) {
    appendDownloadLink({ append: node => buttons.push(node) }, code);
  }
  assert.equal(buttons.length, 4);
  assert.equal(buttons[0].textContent, "前往下载与网络设置");
  assert.match(errorHint("", "download_rate_limited"), /等待/);
  assert.doesNotMatch(errorHint("", "download_forbidden"), /Cookie/);
  buttons[0].click();
  assert.deepEqual([state.view, state.settingsTab], ["other-settings", "download"]);
});

test("download retry dialog defaults to latest and forwards the selected option", async () => {
  const { chooseRetrySettings } = await import("../js/ui-queue.js");
  const { Api } = await import("../js/api.js");
  const dialog = {
    addEventListener(name, action) { this[name] = action; },
    showModal() {}, remove() {},
  };
  document.createElement = () => dialog;
  document.body = { append() {} };
  const choice = chooseRetrySettings();
  assert.match(dialog.innerHTML, /value="latest" autofocus>使用最新下载设置/);
  assert.match(dialog.innerHTML, /value="original">沿用原任务设置/);
  dialog.returnValue = "original";
  dialog.close();
  globalThis.fetch = async (url, options) => {
    assert.match(url, /tasks\/demo\/retry$/);
    assert.deepEqual(JSON.parse(options.body), { downloadSettings: "original" });
    return { ok: true, json: () => ({}) };
  };
  await Api.retryTask("demo", await choice);
});
