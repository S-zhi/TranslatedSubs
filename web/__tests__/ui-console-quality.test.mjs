import { test } from "node:test";
import assert from "node:assert/strict";

const values = new Map();
const localStorage = {
  getItem(key) { return values.get(key) ?? null; },
  setItem(key, value) { values.set(key, String(value)); },
};
globalThis.localStorage = localStorage;
globalThis.window = {
  APP_CONFIG: { USE_MOCK: true, API_BASE_URL: "http://localhost:8000", API_TIMEOUT_MS: 15000 },
  localStorage,
};

const {
  collectTaskPayload,
  createQualityController,
} = await import("../js/ui-console.js");

function makeQualitySelect(initialValue = "480p") {
  const options = [
    { value: "best", textContent: "原画最佳 (best)", disabled: false, dataset: {} },
    { value: "1080p", textContent: "1080P 高清", disabled: false, dataset: {} },
    { value: "720p", textContent: "720P 标清", disabled: false, dataset: {} },
    { value: "480p", textContent: "480P 省流 (默认)", disabled: false, dataset: {} },
    { value: "360p", textContent: "360P 极速", disabled: false, dataset: {} },
    { value: "audio_only", textContent: "仅提取音频 (极速)", disabled: false, dataset: {} },
  ];
  return {
    value: initialValue,
    options,
    option(val) {
      return options.find((item) => item.value === val);
    },
  };
}

test("syncNeedSubtitle disables and switches away from audio_only, then restores on download-only", () => {
  const qualitySelect = makeQualitySelect("720p");
  const qualityHint = { textContent: "" };
  const controller = createQualityController({ qualitySelect, qualityHint, fallbackQuality: "480p" });

  // 先切换到仅下载并选中 audio_only
  controller.syncNeedSubtitle(false);
  qualitySelect.value = "audio_only";
  controller.onQualityChange();
  assert.equal(qualitySelect.option("audio_only").disabled, false);

  // 重新开启字幕：自动禁用 audio_only 并切回最近一次合法视频档位 720p
  const switched = controller.syncNeedSubtitle(true);
  assert.equal(switched.switched, true);
  assert.equal(switched.previousQuality, "audio_only");
  assert.equal(switched.currentQuality, "720p");
  assert.equal(qualitySelect.value, "720p");
  assert.equal(qualitySelect.option("audio_only").disabled, true);
  assert.match(qualitySelect.option("audio_only").textContent, /仅下载可用/);
  assert.match(qualityHint.textContent, /开启字幕时不支持“仅提取音频”.*720P/);

  // 校验 collectTaskPayload 拿到的已经是切回后的合法画质
  const fields = {
    "#sourceLang": { value: "en" },
    "#targetLang": { value: "zh-CN" },
    "#model": { value: "local:small" },
    "#engine": { value: "deepseek" },
    "#quality": qualitySelect,
  };
  globalThis.document = { querySelector(selector) { return fields[selector] || null; } };
  const payload = collectTaskPayload({
    elements: {
      mode: { value: "mono" },
      burn: { value: "hard" },
      needSubtitle: { value: "on" },
      ttsEnabled: { checked: false },
      ttsVoice: { value: "auto" },
      originalVoiceMode: { value: "keep" },
    },
  });
  assert.equal(payload.needSubtitle, true);
  assert.equal(payload.quality, "720p");

  // 关闭字幕：恢复 audio_only 可选并清空切换提示
  const restored = controller.syncNeedSubtitle(false);
  assert.equal(restored.switched, false);
  assert.equal(qualitySelect.option("audio_only").disabled, false);
  assert.equal(qualitySelect.option("audio_only").textContent, "仅提取音频 (极速)");
  assert.equal(qualityHint.textContent, "");
});

test("syncNeedSubtitle falls back to configured fallbackQuality when initial selection is audio_only", () => {
  const qualitySelect = makeQualitySelect("audio_only");
  const qualityHint = { textContent: "" };
  const controller = createQualityController({ qualitySelect, qualityHint, fallbackQuality: "1080p" });

  const result = controller.syncNeedSubtitle(true);
  assert.equal(result.switched, true);
  assert.equal(qualitySelect.value, "1080p");
  assert.equal(qualitySelect.option("audio_only").disabled, true);
  assert.match(qualityHint.textContent, /1080P/);
});

test("setAvailableQualities annotates options without disabling video presets and clears cleanly", () => {
  const qualitySelect = makeQualitySelect("1080p");
  const qualityHint = { textContent: "" };
  const controller = createQualityController({ qualitySelect, qualityHint });
  controller.syncNeedSubtitle(true);

  const applied = controller.setAvailableQualities(["480p", "360p", "AUDIO_ONLY", "480p"]);
  assert.deepEqual(applied, ["480p", "360p", "audio_only"]);
  assert.equal(qualitySelect.value, "1080p"); // 不强制改写用户选中的视频档位
  assert.equal(qualitySelect.option("1080p").disabled, false);
  assert.equal(qualitySelect.option("1080p").textContent, "1080P 高清 · 站点未提供");
  assert.equal(qualitySelect.option("480p").textContent, "480P 省流 (默认) · 可用");
  assert.equal(qualitySelect.option("360p").textContent, "360P 极速 · 可用");
  assert.equal(qualitySelect.option("audio_only").disabled, true);
  assert.equal(qualitySelect.option("audio_only").textContent, "仅提取音频 (极速) · 可用（仅下载可用）");
  assert.match(qualityHint.textContent, /该视频实测可用画质：480P \/ 360P \/ 仅提取音频/);
  assert.match(qualityHint.textContent, /自动回退至可用最高档位/);

  // 用户手动切到 480p 后，不再提示自动回退
  qualitySelect.value = "480p";
  controller.onQualityChange();
  assert.match(qualityHint.textContent, /该视频实测可用画质：480P \/ 360P \/ 仅提取音频/);
  assert.doesNotMatch(qualityHint.textContent, /自动回退/);

  // 传入空数组（如 Cobalt 探针）或清空 URL 后恢复默认展示，同时保持 audio_only 禁用约束
  assert.deepEqual(controller.setAvailableQualities([]), []);
  assert.equal(qualitySelect.option("1080p").textContent, "1080P 高清");
  assert.equal(qualitySelect.option("480p").textContent, "480P 省流 (默认)");
  assert.equal(qualitySelect.option("audio_only").disabled, true);
  assert.equal(qualitySelect.option("audio_only").textContent, "仅提取音频 (极速)（仅下载可用）");
  assert.equal(qualityHint.textContent, "");

  // 再次注入后调用 clearAvailableQualities 也能无损复原
  controller.setAvailableQualities(["720p"]);
  controller.syncNeedSubtitle(false);
  assert.equal(qualitySelect.option("audio_only").disabled, false);
  assert.equal(qualitySelect.option("audio_only").textContent, "仅提取音频 (极速) · 站点未提供");
  controller.clearAvailableQualities();
  assert.equal(qualitySelect.option("720p").textContent, "720P 标清");
  assert.equal(qualitySelect.option("audio_only").textContent, "仅提取音频 (极速)");
  assert.equal(qualityHint.textContent, "");
});
