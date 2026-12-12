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
