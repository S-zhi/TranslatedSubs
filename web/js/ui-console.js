import { setTranslatedText } from "./i18n.js";
import { appendDownloadLink, downloadHintSource } from "./ui-download-settings.js";
/* 任务控制台：参数初始化 + URL 校验 + 提交 */

import { desktopTaskPayload } from "./desktop.js";
import { applyDesktopDefaults } from "./desktop-ui.js";
import { $, el, formatBytes } from "./utils.js";
import { createTask } from "./store.js";
import { toast } from "./toast.js";
import { Api } from "./api.js";
import { initStyleSample } from "./ui-subtitle-style.js";
import { LANG_LABEL } from "./constants.js";
import { resolveTaskWhisperState } from "./task-whisper.js";
import { collectTaskPluginInstances, createTaskPluginController } from "./task-plugins.js";
import { PROBE_PREFILL_EVENT } from "./ui-probe.js";

const CFG = window.APP_CONFIG;
const FALLBACK_LANGUAGES = [
  "en", "zh", "hi", "es", "ar", "fr", "pt", "ru",
  "de", "ko", "ja",
];
const UNSUPPORTED_LANGUAGES = new Set(["bn", "ur"]);
const FALLBACK_TARGET_LANGUAGES = Object.keys(LANG_LABEL).filter(
  (k) => k !== "auto" && k !== "zh" && !UNSUPPORTED_LANGUAGES.has(k)
);
const DEFAULT_SOURCE_LANGUAGE = "en";
const URL_RE = /^https?:\/\/.+/i;
const VIDEO_EXT_RE = /\.(mp4|mov|mkv|webm|avi|m4v|flv|ts|mpeg|mpg|wmv)$/i;
const PROBE_DEBOUNCE_MS = 800;
const LANGUAGE_DISPLAY = typeof Intl !== "undefined" && Intl.DisplayNames
  ? new Intl.DisplayNames(["zh-CN"], { type: "language" })
  : null;
const LOCAL_ENGINE_ID = "local-opus-en-zh";
const LOCAL_ENGINE_FALLBACK = {
  id: LOCAL_ENGINE_ID,
  name: "本地 CPU 英译中",
  apiType: "local_ct2",
  model: "Helsinki-NLP/opus-mt-en-zh",
  enabled: true,
  availability: "UNAVAILABLE",
  modelStatus: "NOT_INSTALLED",
  hasApiKey: false,
};
let engineLanguageController = null;
let taskPluginController = null;
let taskWhisperState = null;
let whisperRefreshSeq = 0;
let lastWhisperSelection = "";
let whisperRefreshPromise = null;
let whisperRefreshDirty = true;
let whisperRefreshScheduled = false;
let taskSubmitSync = () => {};

export function localTranslationLanguagePair() {
  return { sourceLang: "en", targetLang: "zh-CN" };
}

/**
 * 将探针识别到的语言码匹配到任务控制台源语言可用选项。
 */
export function resolveMatchedSourceLanguage(detectedLanguage, availableCodes = []) {
  const raw = String(detectedLanguage || "").trim();
  if (!raw) return null;
  const byLower = new Map();
  for (const item of availableCodes || []) {
    const code = String(item || "").trim();
    if (!code || code === "auto" || UNSUPPORTED_LANGUAGES.has(code.toLowerCase())) continue;
    const lower = code.toLowerCase();
    if (!byLower.has(lower)) byLower.set(lower, code);
  }
  const exact = byLower.get(raw.toLowerCase());
  if (exact) return exact;
  if (/[-_]/.test(raw)) {
    const primary = raw.split(/[-_]/)[0].trim().toLowerCase();
    if (primary && byLower.has(primary)) return byLower.get(primary);
  }
  return null;
}

export function ttsHintForTarget(targetLang, enabled) {
  if (!enabled) return "仅支持中文或英文目标语。";
  const supported = String(targetLang || "").toLowerCase().startsWith("zh")
    || String(targetLang || "").toLowerCase().startsWith("en");
  return supported
    ? "将生成单独的配音视频；原字幕视频仍会保留。"
    : "当前目标语不支持 Kokoro 配音，请改选中文或英文。";
}

export function isTaskEngineSelectable(engine) {
  if (!engine?.enabled) return false;
  if (engine.id === LOCAL_ENGINE_ID) return String(engine.modelStatus || "").toUpperCase() === "READY";
  return engine.id === "deepseek" || !engine.availability || engine.availability === "AVAILABLE";
}

export function requiresReadyLocalTranslation(engine, needSubtitle) {
  return Boolean(needSubtitle
    && engine?.id === LOCAL_ENGINE_ID
    && String(engine.modelStatus || "").toUpperCase() !== "READY");
}

export function preferredTaskEngine(items, currentValue = "") {
  const current = items.find((engine) => (engine.id || engine.value) === currentValue);
  if (current && (isTaskEngineSelectable(current) || current.id === LOCAL_ENGINE_ID)) return current;
  const local = items.find((engine) => engine.id === LOCAL_ENGINE_ID);
  if (local) return local;
  const selectable = items.filter(isTaskEngineSelectable);
  return selectable.find((engine) => engine.active) || selectable[0] || items[0] || null;
}

export function createEngineLanguageController({ engineSelect, sourceSelect, targetSelect, onLockChange = () => {} }) {
  let engines = [];
  let previous = null;
  let locked = false;

  function sync() {
    const selected = engines.find((engine) => engine.id === engineSelect.value);
    const shouldLock = selected?.id === LOCAL_ENGINE_ID
      && String(selected.modelStatus || "").toUpperCase() === "READY"
      && selected.enabled !== false;
    if (shouldLock && !locked) previous = { sourceLang: sourceSelect.value, targetLang: targetSelect.value };
    if (!shouldLock && locked && previous) {
      sourceSelect.value = previous.sourceLang;
      targetSelect.value = previous.targetLang;
      previous = null;
    }
    locked = shouldLock;
    if (locked) {
      const pair = localTranslationLanguagePair();
      sourceSelect.value = pair.sourceLang;
      targetSelect.value = pair.targetLang;
    }
    onLockChange(locked);
    return locked;
  }

  return {
    setEngines(items) { engines = items || []; return sync(); },
    sync,
    setOnLockChange(callback) { onLockChange = callback || (() => {}); onLockChange(locked); },
    isLocked() { return locked; },
    selectedEngine() { return engines.find((engine) => engine.id === engineSelect.value) || null; },
  };
}

const AUDIO_ONLY_QUALITY = "audio_only";
const QUALITY_DISPLAY_LABELS = {
  best: "原画最佳",
  "1080p": "1080P",
  "720p": "720P",
  "480p": "480P",
  "360p": "360P",
  audio_only: "仅提取音频",
};

function normalizeQualityValue(value) {
  return String(value || "").trim().toLowerCase();
}

function qualityDisplayLabel(code) {
  const normalized = normalizeQualityValue(code);
  return QUALITY_DISPLAY_LABELS[normalized] || code;
}

export function createQualityController({ qualitySelect, qualityHint = null, fallbackQuality = "480p" } = {}) {
  const baseLabels = new Map();
  let availableQualities = null;
  let availableSet = null;
  let needSubtitle = false;
  let lastVideoQuality = null;
  let switchNotice = "";

  function optionsList() {
    return Array.from(qualitySelect?.options || []);
  }

  function getBaseLabel(opt) {
    if (!baseLabels.has(opt)) {
      const base = opt.dataset?.baseLabel || opt.textContent || opt.value || "";
      baseLabels.set(opt, base);
      if (opt.dataset && !opt.dataset.baseLabel) opt.dataset.baseLabel = base;
    }
    return baseLabels.get(opt);
  }

  function resolveFallbackQuality() {
    const opts = optionsList();
    const candidates = [lastVideoQuality, normalizeQualityValue(fallbackQuality), "480p"];
    for (const candidate of candidates) {
      if (!candidate || candidate === AUDIO_ONLY_QUALITY) continue;
      const match = opts.find((opt) => normalizeQualityValue(opt.value) === candidate);
      if (match) return match.value;
    }
    const firstVideo = opts.find((opt) => normalizeQualityValue(opt.value) !== AUDIO_ONLY_QUALITY);
    return firstVideo ? firstVideo.value : fallbackQuality;
  }

  function render() {
    const opts = optionsList();
    for (const opt of opts) {
      const value = normalizeQualityValue(opt.value);
      const isAudioOnly = value === AUDIO_ONLY_QUALITY;
      const base = getBaseLabel(opt);
      opt.disabled = isAudioOnly && needSubtitle;
      let label = base;
      if (availableSet) {
        label += availableSet.has(value) ? " · 可用" : " · 站点未提供";
      }
      if (isAudioOnly && needSubtitle) {
        label += "（仅下载可用）";
      }
      opt.textContent = label;
    }
    if (!qualityHint) return;
    const parts = [];
    if (switchNotice) parts.push(switchNotice);
    if (availableQualities?.length) {
      parts.push(`该视频实测可用画质：${availableQualities.map(qualityDisplayLabel).join(" / ")}`);
      const current = normalizeQualityValue(qualitySelect?.value);
      if (current && !availableSet.has(current)) {
        parts.push("所选画质站点未直接提供，将自动回退至可用最高档位");
      }
    }
    qualityHint.textContent = parts.join("；");
  }

  // 初始化时缓存基准文案与当前合法视频画质
  optionsList().forEach(getBaseLabel);
  const initialQuality = normalizeQualityValue(qualitySelect?.value);
  if (initialQuality && initialQuality !== AUDIO_ONLY_QUALITY) {
    lastVideoQuality = initialQuality;
  }

  function clearAvailableQualities() {
    availableQualities = null;
    availableSet = null;
    render();
    return [];
  }

  function setAvailableQualities(qualities) {
    const normalized = [];
    const seen = new Set();
    for (const raw of Array.isArray(qualities) ? qualities : []) {
      const code = normalizeQualityValue(raw);
      if (!code || seen.has(code)) continue;
      seen.add(code);
      normalized.push(code);
    }
    if (!normalized.length) return clearAvailableQualities();
    availableQualities = normalized;
    availableSet = seen;
    render();
    return [...availableQualities];
  }

  function syncNeedSubtitle(nextNeed) {
    needSubtitle = Boolean(nextNeed);
    const previousQuality = normalizeQualityValue(qualitySelect?.value);
    if (previousQuality && previousQuality !== AUDIO_ONLY_QUALITY) {
      lastVideoQuality = previousQuality;
    }
    let switched = false;
    if (needSubtitle && previousQuality === AUDIO_ONLY_QUALITY) {
      const target = resolveFallbackQuality();
      if (qualitySelect) qualitySelect.value = target;
      switched = true;
      switchNotice = `开启字幕时不支持“仅提取音频”，已自动切换为 ${qualityDisplayLabel(target)}`;
    } else if (!needSubtitle) {
      switchNotice = "";
    }
    render();
    return {
      switched,
      previousQuality,
      currentQuality: normalizeQualityValue(qualitySelect?.value),
    };
  }

  function onQualityChange() {
    const current = normalizeQualityValue(qualitySelect?.value);
    if (current && current !== AUDIO_ONLY_QUALITY) {
      lastVideoQuality = current;
    }
    switchNotice = "";
    render();
  }

  return {
    setAvailableQualities,
    clearAvailableQualities,
    syncNeedSubtitle,
    onQualityChange,
    getAvailableQualities() { return availableQualities ? [...availableQualities] : []; },
  };
}

export function collectTaskPayload(form) {
  const payload = {
    sourceLang: $("#sourceLang").value,
    targetLang: $("#targetLang").value,
    mode: form.elements.mode.value,
    burn: form.elements.burn.value,
    model: $("#model").value,
    engine: $("#engine").value,
    needSubtitle: form.elements.needSubtitle.value === "on",
    quality: $("#quality")?.value || "480p",
    ttsEnabled: form.elements.ttsEnabled.checked,
    ttsVoice: form.elements.ttsVoice.value,
    originalVoiceMode: form.elements.originalVoiceMode.value,
    pluginInstances: collectTaskPluginInstances(form),
  };
  if (payload.needSubtitle && form.elements.autoSegment) {
    payload.autoSegment = form.elements.autoSegment.checked;
  }
  const subtitleStyle = ($("#subtitleStyle")?.value ?? form.elements?.subtitleStyle?.value ?? "").trim();
  if (payload.needSubtitle && payload.burn === "hard" && subtitleStyle) {
    payload.subtitleStyle = subtitleStyle;
  }
  if (!payload.needSubtitle) {
    if (!payload.model) delete payload.model;
    if (!payload.engine) delete payload.engine;
  }
  return payload;
}

function normalizeTaskEngines(engines) {
  const items = [...(engines || [])];
  if (!items.some((engine) => engine.id === LOCAL_ENGINE_ID)) items.unshift({ ...LOCAL_ENGINE_FALLBACK });
  return items.sort((left, right) => (left.id === LOCAL_ENGINE_ID ? -1 : right.id === LOCAL_ENGINE_ID ? 1 : 0));
}

function initEngines(engines = null) {
  // 初始化翻译引擎下拉框；引擎来自高级设置中的持久化配置。
  const sel = $("#engine");
  const previousValue = sel.value;
  sel.innerHTML = "";
  const items = normalizeTaskEngines(engines?.length ? engines : [LOCAL_ENGINE_FALLBACK]);
  items.forEach((e) => {
    const o = el("option");
    o.value = e.id || e.value;
    const isLocal = e.id === LOCAL_ENGINE_ID;
    const localReady = String(e.modelStatus || "").toUpperCase() === "READY";
    const unavailable = !isTaskEngineSelectable(e);
    const localState = !e.enabled ? "已停用" : !localReady ? (String(e.modelStatus || "").toUpperCase() === "FAILED" ? "模型失败" : "请先下载模型") : "";
    o.textContent = unavailable ? `${e.name || e.label}（${isLocal ? localState : e.availability === "UNCONFIGURED" ? "未配置" : "不可用"}）` : (e.name || e.label);
    o.disabled = unavailable;
    sel.append(o);
  });
  const selected = preferredTaskEngine(items, previousValue);
  if (selected) sel.value = selected.id || selected.value;
}

async function loadEngines() {
  try {
    // 检测由高级设置模块在应用启动时统一执行，任务页只读取最新状态。
    const items = normalizeTaskEngines(await Api.listTranslationEngines());
    initEngines(items);
    engineLanguageController?.setEngines(items);
  } catch (_) {
    initEngines();
    engineLanguageController?.setEngines([LOCAL_ENGINE_FALLBACK]);
  }
  taskPluginController?.applyControls();
  engineLanguageController?.sync();
}

function option(value, label = value) {
  // 构造一个 select option 元素。
  const item = el("option");
  item.value = value;
  item.textContent = label;
  return item;
}

function languageLabel(code) {
  // 把语言代码转换为中文展示文案，提交时仍使用原始代码。
  if (LANG_LABEL[code]) return LANG_LABEL[code];
  try {
    return LANGUAGE_DISPLAY?.of(code) || code;
  } catch (e) {
    return code;
  }
}

function isValidUrl(url) {
  // 判断输入是否是后端可接受的 http(s) 页面地址。
  return URL_RE.test(url);
}

function isVideoFile(file) {
  // 判断拖入或选择的文件是否属于后端支持的视频类型。
  return !!file && (file.type.startsWith("video/") || VIDEO_EXT_RE.test(file.name || ""));
}

function probeOkMessage(result) {
  // 根据探针成功结果生成控制台提示文案。
  return result.title
    ? `已解析到媒体格式：${result.title}；正式下载时仍可能被站点拒绝`
    : "已解析到媒体格式；正式下载时仍可能被站点拒绝";
}

function probeFailMessage(result) {
  // 根据探针失败结果生成控制台提示文案。
  return result.reason || result.detail || "这个链接暂时无法下载";
}

function renderSourceLanguages(languages) {
  // 渲染源语言下拉框，保留自动检测作为本地特殊选项。
  const sel = $("#sourceLang");
  const current = sel.value || DEFAULT_SOURCE_LANGUAGE;
  sel.innerHTML = "";
  sel.append(option("auto", "自动检测"));
  languages.filter((code) => !UNSUPPORTED_LANGUAGES.has(code)).forEach((code) => {
    sel.append(option(code, languageLabel(code)));
  });
  sel.value = [...sel.options].some((item) => item.value === current)
    ? current
    : DEFAULT_SOURCE_LANGUAGE;
}

function renderTargetLanguages(languages) {
  // 渲染目标语言下拉框。
  const sel = $("#targetLang");
  const current = sel.value || "zh-CN";
  const available = languages.filter((code) => !UNSUPPORTED_LANGUAGES.has(code));
  sel.innerHTML = "";
  available.forEach((code) => {
    sel.append(option(code, languageLabel(code)));
  });
  sel.value = [...sel.options].some((item) => item.value === current)
    ? current
    : (available[0] || "zh-CN");
}

export function modelLabel(model) {
  // 生成 Whisper 模型下拉框展示文案。
  const [backend, rawModel] = String(model).includes(":") ? String(model).split(":", 2) : ["local", model];
  const labels = {
    "tiny.en": "tiny.en · 英语最快",
    tiny: "tiny · 最快",
    "base.en": "base.en · 英语快",
    base: "base · 快",
    "small.en": "small.en · 英语推荐",
    small: "small · 推荐",
    "medium.en": "medium.en · 英语较准",
    medium: "medium · 较准",
    "large-v1": "large-v1 · 高精度",
    "large-v2": "large-v2 · 高精度",
    "large-v3": "large-v3 · 高精度",
    "large-v3-turbo": "large-v3-turbo · 高精度快",
  };
  const label = labels[rawModel] || rawModel;
  return `${backend === "local" ? "本地" : backend} · ${label}`;
}

export function renderModelWeights(state) {
  // 任务页只显示库存中的 READY 模型；托管配置始终服从运行时有效配置。
  const sel = $("#model");
  if (!sel) return;
  const current = sel.value || lastWhisperSelection;
  sel.innerHTML = "";
  (state?.options || []).forEach((model) => sel.append(option(model.value, model.label || modelLabel(model.value))));
  let renderedState = state;
  const explicitlyMissing = !state?.locked && lastWhisperSelection === current && current
    && !(state?.options || []).some((item) => item.value === current);
  const missingModel = explicitlyMissing ? current : state?.model;
  if (missingModel && ![...sel.options].some((item) => item.value === missingModel)) {
    const missing = option(missingModel, `${modelLabel(missingModel)}（未就绪或不存在）`);
    missing.disabled = true;
    sel.append(missing);
  }
  const preferred = state?.locked ? state.model
    : explicitlyMissing ? current
      : ([...sel.options].some((item) => item.value === current) ? current : (state?.model || ""));
  sel.value = preferred;
  if (explicitlyMissing) renderedState = { ...state, ok: false, message: "所选 Whisper 模型已不可用，请在模型设置中修复。" };
  else if (preferred && !state?.locked) lastWhisperSelection = preferred;
  sel.disabled = !renderedState?.ok || renderedState?.locked;
  const hint = $("#whisperModelHint");
  if (hint) {
    hint.textContent = renderedState?.message || "";
    hint.classList.toggle("is-error", !renderedState?.ok);
  }
  taskWhisperState = renderedState;
  taskPluginController?.applyControls();
  taskSubmitSync();
}

function taskViewIsVisible() {
  return !document.body?.dataset?.route || document.body.dataset.route === "tasks";
}

function refreshTaskWhisperState({ force = false } = {}) {
  if (whisperRefreshPromise) {
    if (force) return whisperRefreshPromise.then(() => refreshTaskWhisperState({ force: true }));
    whisperRefreshDirty = true;
    return whisperRefreshPromise;
  }
  whisperRefreshDirty = true;
  if (!force && !taskViewIsVisible()) {
    whisperRefreshSeq += 1;
    return Promise.resolve(taskWhisperState);
  }
  const run = async () => {
    let result = taskWhisperState;
    while (whisperRefreshDirty && (force || taskViewIsVisible())) {
      force = false;
      whisperRefreshDirty = false;
      const sequence = ++whisperRefreshSeq;
      try {
        const [items, settings] = await Promise.all([Api.listLocalModels(), Api.getModelSettings()]);
        let readiness = null;
        if (typeof settings?.whisper?.runtimeManaged !== "boolean") {
          readiness = await Api.getRuntimeReadiness();
        }
        if (sequence !== whisperRefreshSeq) continue;
        result = resolveTaskWhisperState({ items, settings, readiness });
      } catch (error) {
        if (sequence !== whisperRefreshSeq) continue;
        result = { ok: false, options: [], message: error.message || "读取 Whisper 模型状态失败，请检查服务连接。" };
      }
      if (sequence === whisperRefreshSeq) renderModelWeights(result);
    }
    return result;
  };
  whisperRefreshPromise = run().finally(() => {
    whisperRefreshPromise = null;
    if (whisperRefreshDirty && taskViewIsVisible()) queueTaskWhisperRefresh();
  });
  return whisperRefreshPromise;
}

function queueTaskWhisperRefresh() {
  whisperRefreshDirty = true;
  whisperRefreshSeq += 1;
  if (!taskViewIsVisible() || whisperRefreshScheduled) return;
  whisperRefreshScheduled = true;
  queueMicrotask(() => {
    whisperRefreshScheduled = false;
    refreshTaskWhisperState();
  });
}

async function initSrtOptions() {
  // 语言选项可以本地回退；模型状态必须来自实时库存和有效配置。
  renderSourceLanguages(FALLBACK_LANGUAGES);
  renderTargetLanguages(CFG.TARGET_LANGUAGES || FALLBACK_TARGET_LANGUAGES);
  renderModelWeights({ ok: false, options: [], message: "正在读取 Whisper 模型状态…" });
  const languageResults = await Promise.allSettled([Api.listVideoLanguages(), Api.listTargetLanguages()]);
  if (languageResults[0].status === "fulfilled") renderSourceLanguages(languageResults[0].value);
  if (languageResults[1].status === "fulfilled") renderTargetLanguages(languageResults[1].value);
  if (languageResults.some((result) => result.status === "rejected")) {
    toast("部分语言选项读取失败，已保留语言默认值", "ph-warning-circle");
  }
  await refreshTaskWhisperState();
  engineLanguageController?.sync();
}


export function initConsole({ desktop = null } = {}) {
  initStyleSample();
  // 初始化控制台表单交互。
  engineLanguageController = createEngineLanguageController({
    engineSelect: $("#engine"),
    sourceSelect: $("#sourceLang"),
    targetSelect: $("#targetLang"),
  });
  if (!desktop) {
    initEngines();
    engineLanguageController.setEngines([LOCAL_ENGINE_FALLBACK]);
    document.addEventListener("translation-engines-change", () => loadEngines());
    document.addEventListener("viewchange", (event) => {
      if (event.detail?.view === "tasks") {
        loadEngines();
        refreshTaskWhisperState({ force: true });
      }
    });
    document.addEventListener("whisper-models-change", queueTaskWhisperRefresh);
    document.addEventListener("model-settings-change", queueTaskWhisperRefresh);
    initSrtOptions();
  }

  const form = $("#taskForm");
  const qualitySelect = $("#quality");
  if (desktop && qualitySelect) qualitySelect.value = "1080p";
  const qualityController = createQualityController({
    qualitySelect,
    qualityHint: $("#qualityHint"),
    fallbackQuality: desktop ? "1080p" : "480p",
  });
  const urlInput = $("#url");
  const fileInput = $("#videoFile");
  const uploadBtn = $("#uploadBtn");
  const hint = $("#urlHint");
  const bar = $("#consoleBar");
  const submitBtn = $("#submitBtn");
  const uploadProgressEl = $("#uploadProgress");
  const uploadProgressNameEl = $("#uploadProgressName");
  const uploadProgressPercentEl = $("#uploadProgressPercent");
  const uploadProgressBarEl = $("#uploadProgressBar");
  const uploadProgressBytesEl = $("#uploadProgressBytes");
  const uploadCancelBtn = $("#uploadCancelBtn");
  let probeTimer = null;
  let probeSeq = 0;
  let submitting = false;
  let selectedFile = null;
  let uploadAbortController = null;
  let dragDepth = 0;
  const probeState = { status: "idle", url: "", key: "", result: null };

  function showUploadProgress(file) {
    const total = Number(file?.size) || 0;
    if (uploadProgressNameEl) uploadProgressNameEl.textContent = file?.name || "本地视频";
    if (uploadProgressPercentEl) uploadProgressPercentEl.textContent = "0%";
    if (uploadProgressBarEl?.style) uploadProgressBarEl.style.width = "0%";
    if (uploadProgressBytesEl) {
      uploadProgressBytesEl.textContent = total > 0 ? `0 B / ${formatBytes(total)}` : "0 B";
    }
    if (uploadCancelBtn) uploadCancelBtn.disabled = false;
    if (uploadProgressEl) uploadProgressEl.hidden = false;
  }

  function updateUploadProgress(progress = {}, fallbackTotal = 0) {
    const total = Number(progress.total) > 0 ? Number(progress.total) : (Number(fallbackTotal) || 0);
    const loaded = Math.max(0, Number(progress.loaded) || 0);
    const percent = Math.max(0, Math.min(100, Number(progress.percent) || 0));
    if (uploadProgressPercentEl) {
      uploadProgressPercentEl.textContent = progress.phase === "processing"
        ? "100% · 正在创建任务..."
        : `${percent}%`;
    }
    if (uploadProgressBarEl?.style) uploadProgressBarEl.style.width = `${percent}%`;
    if (uploadProgressBytesEl) {
      if (progress.phase === "processing") {
        uploadProgressBytesEl.textContent = total > 0
          ? `${formatBytes(total)} / ${formatBytes(total)} · 正在探测视频`
          : "上传完成，正在创建任务";
      } else {
        uploadProgressBytesEl.textContent = total > 0
          ? `${formatBytes(loaded)} / ${formatBytes(total)}`
          : formatBytes(loaded);
      }
    }
  }

  function hideUploadProgress() {
    if (uploadProgressEl) uploadProgressEl.hidden = true;
    if (uploadCancelBtn) uploadCancelBtn.disabled = false;
    if (uploadProgressBarEl?.style) uploadProgressBarEl.style.width = "0%";
    if (uploadProgressPercentEl) uploadProgressPercentEl.textContent = "0%";
    if (uploadProgressBytesEl) uploadProgressBytesEl.textContent = "准备上传";
  }

  uploadCancelBtn?.addEventListener("click", () => {
    if (!uploadAbortController) return;
    uploadCancelBtn.disabled = true;
    uploadAbortController.abort();
  });

  function syncSubmitDisabled() {
    // 有字幕时必须确认最新 Whisper 模型状态后才允许提交。
    const needsSubtitle = form.elements.needSubtitle.value === "on";
    submitBtn.disabled = submitting
      || probeState.status === "checking"
      || probeState.status === "failed"
      || (desktop ? !desktop.snapshot.ready : (
        (taskPluginController && !taskPluginController.isReady())
        || (needsSubtitle && !(taskPluginController ? taskPluginController.whisperReady() : taskWhisperState?.ok))
      ));
  }
  taskSubmitSync = syncSubmitDisabled;
  syncSubmitDisabled();

  function clearProbeTimer() {
    // 清理尚未触发的自动探测定时器。
    if (probeTimer) clearTimeout(probeTimer);
    probeTimer = null;
  }

  function setUrlHint(message, isError = false) {
    // 更新 URL 提示区域及错误样式。
    bar.classList.toggle("is-error", isError);
    hint.classList.toggle("is-error", isError);
    setTranslatedText(hint, message);
  }

  function setProbeState(status, message, isError = false, result = null) {
    // 更新当前探针状态并刷新按钮与提示。
    probeState.status = status;
    probeState.result = result;
    setUrlHint(downloadHintSource(result?.errorCode) || message, isError);
    if (isError) appendDownloadLink(hint, result?.errorCode);
    syncSubmitDisabled();
  }

  function resetProbeState(message = "粘贴单个视频页面地址，或把本地视频拖进输入框") {
    // 重置探针状态到空闲。
    clearProbeTimer();
    probeSeq += 1;
    probeState.status = "idle";
    probeState.url = "";
    probeState.key = "";
    probeState.result = null;
    qualityController.clearAvailableQualities();
    setUrlHint(message, false);
    syncSubmitDisabled();
  }

  function clearSelectedFile() {
    // 清空已选择的本地视频，恢复 URL 输入模式。
    selectedFile = null;
    fileInput.value = "";
    urlInput.dataset.sourceType = "url";
    urlInput.placeholder = "粘贴视频页面地址，或拖入本地视频";
    taskPluginController?.sync();
  }

  function setSelectedFile(file) {
    // 记录本地视频并切换到上传模式。
    selectedFile = file;
    clearProbeTimer();
    probeSeq += 1;
    probeState.status = "idle";
    probeState.url = "";
    probeState.key = "";
    probeState.result = null;
    qualityController.clearAvailableQualities();
    urlInput.dataset.sourceType = "upload";
    urlInput.value = file.name;
    urlInput.placeholder = "已选择本地视频";
    taskPluginController?.sync();
    setUrlHint(`已选择本地视频：${file.name}，会跳过在线下载并按当前参数继续处理`, false);
    syncSubmitDisabled();
  }

  function currentProbeOptions() {
    const download = collectTaskPluginInstances(form).download;
    return {
      ...(download ? { pluginInstances: { download } } : {}),
      quality: $("#quality").value || "480p",
    };
  }

  function currentProbeKey(options = currentProbeOptions()) {
    return JSON.stringify([options, taskPluginController?.downloadFingerprint?.() || ""]);
  }

  async function runProbe(url, options = currentProbeOptions()) {
    // 对当前 URL 和下载配置执行探测，并忽略过期返回。
    const seq = ++probeSeq;
    const key = currentProbeKey(options);
    probeState.url = url;
    probeState.key = key;
    setProbeState("checking", "正在检查链接是否可下载...");
    try {
      const result = await Api.probeVideo(url, options);
      if (seq !== probeSeq || key !== currentProbeKey()) return { ok: false, stale: true };
      probeState.url = url;
      if (result.ok) {
        qualityController.setAvailableQualities(result.availableQualities);
        setProbeState("ok", probeOkMessage(result), false, result);
      } else {
        qualityController.clearAvailableQualities();
        setProbeState("failed", probeFailMessage(result), true, result);
      }
      return result;
    } catch (err) {
      if (seq !== probeSeq || key !== currentProbeKey()) return { ok: false, stale: true };
      const result = {
        ok: false,
        reason: err.message || "链接校验失败",
      };
      qualityController.clearAvailableQualities();
      setProbeState("failed", probeFailMessage(result), true, result);
      return result;
    }
  }

  function scheduleProbe() {
    // URL 输入变化后延迟触发探针，避免每次按键都请求后端。
    if (currentVideoFile()) {
      clearProbeTimer();
      probeSeq += 1;
      probeState.status = "idle";
      probeState.url = "";
      probeState.key = "";
      probeState.result = null;
      qualityController.clearAvailableQualities();
      setUrlHint(`已选择本地视频：${currentVideoFile().name}，会跳过在线下载并按当前参数继续处理`, false);
      syncSubmitDisabled();
      return;
    }
    const url = urlInput.value.trim();
    clearProbeTimer();
    probeSeq += 1;
    probeState.key = currentProbeKey();
    if (!url) {
      resetProbeState();
      return;
    }
    if (!isValidUrl(url)) {
      probeSeq += 1;
      probeState.url = url;
      qualityController.clearAvailableQualities();
      setProbeState("failed", "请输入有效的视频链接（以 http(s):// 开头）", true);
      return;
    }
    if (probeState.url !== url) {
      qualityController.clearAvailableQualities();
    }
    probeState.url = url;
    setProbeState("checking", "等待链接输入完成后自动检查...");
    probeTimer = setTimeout(() => runProbe(url), PROBE_DEBOUNCE_MS);
  }

  async function ensureProbeOk(url) {
    // 提交前确保当前 URL 已通过探针，防止绕过自动校验。
    clearProbeTimer();
    if (probeState.url === url && probeState.key === currentProbeKey() && probeState.status === "ok" && probeState.result?.ok) {
      return probeState.result;
    }
    return runProbe(url);
  }

  function currentVideoFile() {
    // 读取当前上传视频；即使组件状态被重建，也以 file input 中的文件为准。
    const file = selectedFile || Array.from(fileInput.files || []).find(isVideoFile);
    return isVideoFile(file) ? file : null;
  }

  function pickDroppedFile(dt) {
    // 从拖拽数据中选出第一个视频文件。
    return Array.from(dt?.files || []).find(isVideoFile) || null;
  }

  function useDroppedUrl(dt) {
    // 支持把文本 URL 拖进输入框，行为与手动粘贴一致。
    const text = (dt?.getData("text/uri-list") || dt?.getData("text/plain") || "").trim();
    if (!text) return false;
    clearSelectedFile();
    urlInput.value = text.split(/\s+/)[0];
    scheduleProbe();
    return true;
  }

  function applyProbePrefill(detail) {
    const url = String(detail?.url || "").trim();
    if (!url || !isValidUrl(url) || detail?.probe?.ok !== true) return false;

    if (currentVideoFile() || selectedFile || urlInput.dataset?.sourceType === "upload") {
      clearSelectedFile();
    }
    clearProbeTimer();
    probeSeq += 1;

    urlInput.value = url;
    probeState.url = url;
    probeState.key = currentProbeKey();
    qualityController.setAvailableQualities(detail.probe.availableQualities);
    setProbeState("ok", probeOkMessage(detail.probe), false, detail.probe);

    const sourceSelect = $("#sourceLang");
    const availableCodes = Array.from(sourceSelect?.options || []).map((item) => item.value);
    const matchedLang = resolveMatchedSourceLanguage(detail.probe.language, availableCodes);
    const locked = Boolean(engineLanguageController?.isLocked());
    if (matchedLang && !locked && sourceSelect) {
      sourceSelect.value = matchedLang;
    }

    if (matchedLang && locked && sourceSelect && matchedLang !== sourceSelect.value) {
      toast("已从探针带入链接；源语言因本地翻译引擎保持锁定", "ph-info");
    } else if (matchedLang && !locked) {
      toast(`已从探针带入链接并预选源语言（${languageLabel(matchedLang)}）`, "ph-check-circle");
    } else {
      toast("已从探针带入链接", "ph-check-circle");
    }
    if (typeof urlInput.focus === "function") urlInput.focus();
    return true;
  }

  document.addEventListener?.(PROBE_PREFILL_EVENT, (event) => {
    applyProbePrefill(event?.detail);
  });

  urlInput.addEventListener("input", scheduleProbe);
  qualitySelect?.addEventListener("change", () => {
    qualityController.onQualityChange();
    scheduleProbe();
  });
  uploadBtn.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    fileInput.click();
  });
  fileInput.addEventListener("change", () => {
    const file = Array.from(fileInput.files || []).find(isVideoFile);
    if (!file) {
      clearSelectedFile();
      setProbeState("failed", "请选择后端支持的视频文件", true);
      return;
    }
    setSelectedFile(file);
  });

  ["dragenter", "dragover"].forEach((type) => {
    bar.addEventListener(type, (e) => {
      e.preventDefault();
      dragDepth += type === "dragenter" ? 1 : 0;
      bar.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((type) => {
    bar.addEventListener(type, (e) => {
      e.preventDefault();
      dragDepth = type === "drop" ? 0 : Math.max(0, dragDepth - 1);
      if (dragDepth === 0) bar.classList.remove("is-dragover");
    });
  });
  bar.addEventListener("drop", (e) => {
    const file = pickDroppedFile(e.dataTransfer);
    if (file) {
      setSelectedFile(file);
      return;
    }
    if (useDroppedUrl(e.dataTransfer)) return;
    setProbeState("failed", "请拖入视频文件，或粘贴有效的视频链接", true);
  });

  // 「是否需要字幕」：选“仅下载”时禁用字幕相关参数（源/目标语言、模式、烧录、模型、引擎），但保留画质选项
  const paramsBox = form.querySelector(".params");
  function syncSubtitleParams() {
    if (desktop) {
      applyDesktopDefaults(form, desktop.snapshot.defaults);
      const qualitySync = qualityController.syncNeedSubtitle(true);
      if (qualitySync.switched && !currentVideoFile() && isValidUrl(urlInput.value.trim())) {
        scheduleProbe();
      }
      return;
    }
    const need = form.elements.needSubtitle.value === "on";
    const qualitySync = qualityController.syncNeedSubtitle(need);
    if (qualitySync.switched && !currentVideoFile() && isValidUrl(urlInput.value.trim())) {
      scheduleProbe();
    }
    if (!need && ttsEnabledInput.checked) {
      ttsEnabledInput.checked = false;
      syncTtsHint();
    }
    paramsBox.querySelectorAll(".param").forEach((p) => {
      if (p.querySelector('[name="needSubtitle"]')) return; // 跳过开关自身
      if (p.id === "qualityParam") return; // 下载画质始终保持可用
      p.classList.toggle("is-disabled", !need);
      p.querySelectorAll("select, input").forEach((c) => {
        c.disabled = !need
          || (c.id === "model" && (!taskWhisperState?.ok || taskWhisperState?.locked))
          || (engineLanguageController?.isLocked() && ["sourceLang", "targetLang"].includes(c.id));
      });
    });
    taskPluginController?.applyControls();
  }
  const ttsEnabledInput = form.elements.ttsEnabled;
  const ttsHint = $("#ttsHint");
  function syncTtsHint() {
    const targetLang = $("#targetLang").value;
    const supported = String(targetLang).toLowerCase().startsWith("zh")
      || String(targetLang).toLowerCase().startsWith("en");
    ttsHint.textContent = ttsHintForTarget(targetLang, ttsEnabledInput.checked);
    ttsHint.classList.toggle("is-error", ttsEnabledInput.checked && !supported);
    return supported;
  }
  ttsEnabledInput.addEventListener("change", syncTtsHint);
  $("#targetLang").addEventListener("change", syncTtsHint);
  syncTtsHint();
  form.querySelectorAll('input[name="needSubtitle"]').forEach((r) =>
    r.addEventListener("change", syncSubtitleParams)
  );
  engineLanguageController.setOnLockChange(() => {
    syncSubtitleParams();
    syncTtsHint();
  });
  syncSubtitleParams();
  taskPluginController = desktop ? null : createTaskPluginController({
    root: $("#taskPluginOptions"), form,
    getWhisperState: () => taskWhisperState,
    onChange: () => {
      engineLanguageController.sync();
      syncSubtitleParams();
      syncTtsHint();
      if (probeState.key && probeState.key !== currentProbeKey()) scheduleProbe();
      syncSubmitDisabled();
    },
  });
  taskPluginController?.refresh();
  $("#model").addEventListener("change", () => {
    lastWhisperSelection = $("#model").value;
    syncSubmitDisabled();
  });
  if (!desktop) loadEngines();
  if (desktop) {
    desktop.subscribe((state) => {
      applyDesktopDefaults(form, state.defaults);
      syncSubmitDisabled();
    });
  }

  $("#engine").addEventListener("change", () => {
    if (engineLanguageController.sync()) toast("本地引擎仅支持英语 → 简体中文", "ph-info");
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (submitting) return;
    submitting = true;
    syncSubmitDisabled();
    try {
      if (desktop) {
        await desktop.refresh();
        if (!desktop.snapshot.ready) {
          toast("基础模型尚未就绪，请先完成模型准备。", "ph-warning-circle");
          return;
        }
      }
      if (!desktop && taskPluginController) {
        await taskPluginController.refresh({ force: true });
        if (!taskPluginController.isReady()) {
          toast(taskPluginController.error() || "请先修复插件选择", "ph-warning-circle");
          return;
        }
      }
      const videoFile = currentVideoFile();
      const url = urlInput.value.trim();
      const selectedEngine = engineLanguageController.selectedEngine();

      if (!desktop && form.elements.needSubtitle.value === "on"
          && (!taskPluginController || taskPluginController.requiresWhisperInventory())) {
        const whisperState = await refreshTaskWhisperState({ force: true });
        if (!whisperState?.ok) {
          toast(whisperState?.message || "无法确认 Whisper 模型状态，请稍后重试。", "ph-warning-circle");
          return;
        }
        const selectedModel = $("#model").value;
        if (!whisperState.options.some((item) => item.value === selectedModel)) {
          toast("所选 Whisper 模型已不可用，请在模型设置中修复。", "ph-warning-circle");
          return;
        }
      }

      if (!desktop && !taskPluginController?.llmBound()
          && requiresReadyLocalTranslation(selectedEngine, form.elements.needSubtitle.value === "on")) {
        toast("本地模型尚未就绪，请先下载并转换模型", "ph-warning-circle");
        return;
      }

      if (ttsEnabledInput.checked && !syncTtsHint()) {
        $("#targetLang").focus();
        return;
      }

      if (!videoFile && (!url || !isValidUrl(url))) {
        setProbeState("failed", "请输入有效的视频链接（以 http(s):// 开头）", true);
        urlInput.focus();
        return;
      }

      if (!videoFile) {
        const probe = await ensureProbeOk(url);
        if (!probe.ok) {
          urlInput.focus();
          return;
        }
      }

      const collectedPayload = collectTaskPayload(form);
      if (collectedPayload.needSubtitle && normalizeQualityValue(collectedPayload.quality) === AUDIO_ONLY_QUALITY) {
        toast("仅音频画质（audio_only）不支持字幕烧录或配音封装，请关闭字幕或选择包含视频轨的画质", "ph-warning-circle");
        qualitySelect?.focus();
        return;
      }
      let payload = {
        ...(!desktop && taskPluginController ? taskPluginController.applyPayload(collectedPayload) : collectedPayload),
        ...(videoFile ? { file: videoFile } : { url }),
      };

      // Recheck after an asynchronous URL probe; preparation may have restarted.
      if (desktop) payload = desktopTaskPayload(payload, desktop.snapshot);
      if (videoFile) {
        uploadAbortController = new AbortController();
        showUploadProgress(videoFile);
        setUrlHint(`正在上传本地视频：${videoFile.name}`, false);
        await createTask(payload, {
          signal: uploadAbortController.signal,
          onProgress: (progress) => updateUploadProgress(progress, videoFile.size),
        });
      } else {
        await createTask(payload);
      }
      toast("任务已加入队列", "ph-check-circle");
      urlInput.value = "";
      clearSelectedFile();
      resetProbeState();
    } catch (err) {
      const activeFile = currentVideoFile();
      if (activeFile) {
        setUrlHint(`已选择本地视频：${activeFile.name}，会跳过在线下载并按当前参数继续处理`, false);
      }
      if (err?.cancelled || err?.name === "AbortError") {
        toast("已取消上传", "ph-info");
      } else {
        toast(err.message || "创建任务失败", "ph-warning-circle");
      }
    } finally {
      uploadAbortController = null;
      hideUploadProgress();
      submitting = false;
      syncSubmitDisabled();
    }
  });
}
