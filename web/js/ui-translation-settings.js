/* 高级设置：多服务商引擎配置、脱敏状态与连接检测。 */

import { $, escapeHtml } from "./utils.js";
import { Api } from "./api.js";
import { toast } from "./toast.js";
import { state } from "./store.js";

const STATUS = {
  AVAILABLE: ["available", "检测成功"],
  CHECKING: ["checking", "检测中"],
  UNKNOWN: ["unknown", "待检测"],
  UNAVAILABLE: ["unavailable", "检测失败"],
  UNCONFIGURED: ["unconfigured", "未配置"],
};

const LOCAL_ENGINE_ID = "local-opus-en-zh";
const LOCAL_MODEL_STATUS = {
  NOT_INSTALLED: ["idle", "尚未下载"],
  DOWNLOADING: ["busy", "下载中"],
  CONVERTING: ["busy", "转换中"],
  CHECKING: ["busy", "离线检测中"],
  READY: ["ready", "已就绪"],
  FAILED: ["error", "处理失败"],
};
const LOCAL_ENGINE_DEFAULT = {
  id: LOCAL_ENGINE_ID,
  name: "本地 CPU 英译中",
  apiType: "local_ct2",
  model: "Helsinki-NLP/opus-mt-en-zh",
  baseUrl: "",
  enabled: true,
  hasApiKey: false,
  availability: "UNAVAILABLE",
  modelStatus: "NOT_INSTALLED",
  installedBytes: 0,
  supportedSourceLanguages: ["en"],
  supportedTargetLanguages: ["zh-CN", "zh"],
};
const INSTALLING_STATES = new Set(["DOWNLOADING", "CONVERTING", "CHECKING"]);
const POLL_INTERVAL_MS = 1500;

const DEFAULT_DEEPSEEK = {
  id: "deepseek",
  name: "DeepSeek",
  apiType: "openai_compatible",
  baseUrl: "https://api.deepseek.com",
  model: "deepseek-chat",
  enabled: true,
  hasApiKey: false,
  availability: "UNCONFIGURED",
};

let engines = [];
let modelPollTimer = null;

// 未保存的输入只保存在内存里（包括 API Key 草稿），绝不写入 localStorage/sessionStorage。
const drafts = new Map(); // cardKey -> 用户编辑后的字段值
const baselines = new Map(); // cardKey -> 上次渲染时卡片展示的字段值
let pendingNewEngines = []; // 新增但尚未保存的引擎卡片
let newEngineSeq = 0;
let clearDraftOnRender = null;

export function statusView(value) {
  return STATUS[String(value || "").toUpperCase()] || STATUS.UNKNOWN;
}

function typeLabel(value) {
  if (value === "local_ct2") return "本地模型 · CPU";
  return value === "anthropic_compatible" ? "Anthropic Compatible" : "OpenAI Compatible";
}

export function localModelStatusView(value) {
  return LOCAL_MODEL_STATUS[String(value || "NOT_INSTALLED").toUpperCase()] || LOCAL_MODEL_STATUS.NOT_INSTALLED;
}

export function isLocalEngineReady(engine) {
  return engine?.id === LOCAL_ENGINE_ID && String(engine.modelStatus || "").toUpperCase() === "READY";
}

export function formatInstalledModelSize(value) {
  const bytes = Number(value) || 0;
  if (!bytes) return "未安装";
  if (bytes >= 1024 ** 3) return `${(bytes / (1024 ** 3)).toFixed(1)} GB`;
  return `${(bytes / (1024 ** 2)).toFixed(0)} MB`;
}

export function localEngineStateChanged(previous, next) {
  return Boolean(previous && next && (
    previous.modelStatus !== next.modelStatus || previous.availability !== next.availability
  ));
}

export function dispatchLocalEngineStateChange(previous, next, dispatch) {
  if (!localEngineStateChanged(previous, next)) return false;
  dispatch();
  return true;
}

function notifyLocalEngineStateChange(previous, next) {
  dispatchLocalEngineStateChange(previous, next, () => {
    document.dispatchEvent(new CustomEvent("translation-engines-change"));
  });
}

function isValidationSuccess(result) {
  return result?.available === true || String(result?.availability || "").toUpperCase() === "AVAILABLE";
}

export function localEngineCardTemplate(engine) {
  const [statusClass, statusText] = localModelStatusView(engine.modelStatus);
  const busy = INSTALLING_STATES.has(String(engine.modelStatus || "").toUpperCase());
  const size = formatInstalledModelSize(engine.installedBytes);
  const detail = engine.modelError || (isLocalEngineReady(engine) ? "可在任务页选择此引擎" : "首次使用需要下载模型文件");
  const enabledId = `${fieldIdPrefix(LOCAL_ENGINE_ID)}-enabled`;
  return `<article class="engine-card local-engine-card" data-engine-id="${LOCAL_ENGINE_ID}" data-draft-key="${LOCAL_ENGINE_ID}">
    <div class="engine-card__top"><div class="engine-card__identity"><span class="engine-card__icon"><i class="ph ph-cpu"></i></span><div><h3 class="engine-card__name">本地 CPU 英译中</h3><div class="engine-card__type">Helsinki-NLP/opus-mt-en-zh</div></div></div><span class="engine-status engine-status--${statusClass}">${statusText}</span></div>
    <div class="local-engine-card__details"><span>英语 → 简体中文</span><span>CPU 推理 · ${size}</span></div>
    <p class="local-engine-card__message"${engine.modelError ? ' role="alert"' : ''}>${escapeHtml(detail)}</p>
    <div class="engine-card__foot"><label class="engine-card__meta" for="${enabledId}"><input id="${enabledId}" data-field="enabled" type="checkbox" ${engine.enabled !== false ? "checked" : ""} /> 在任务页启用</label><div class="engine-card__actions">
      <button class="btn btn--ghost btn--sm" data-action="download" type="button"${busy || isLocalEngineReady(engine) ? " disabled" : ""}><i class="ph ph-download-simple"></i><span>${busy ? statusText : isLocalEngineReady(engine) ? "已下载" : "下载并转换"}</span></button>
      <button class="btn btn--ghost btn--sm" data-action="validate" type="button"${busy ? ' disabled aria-busy="true"' : ""}><i class="ph ph-plugs-connected"></i><span>${String(engine.modelStatus || "").toUpperCase() === "CHECKING" ? "检测中" : "离线检测"}</span></button>
      <button class="btn btn--primary btn--sm" data-action="save" type="button"><i class="ph ph-floppy-disk"></i><span>保存</span></button>
    </div></div>
  </article>`;
}

function cardKey(engine) {
  return engine.id || engine._draftKey;
}

// 生成合法且唯一的 id 片段：非字母数字字符编码为 _xx，避免 "a/b" 与 "a-b" 冲突。
function fieldIdPrefix(key) {
  return "engine-" + String(key ?? "").replace(/[^A-Za-z0-9-]/g, (ch) => `_${ch.charCodeAt(0).toString(16)}`);
}

function isLocalEngine(engine) {
  return engine.id === LOCAL_ENGINE_ID || engine.apiType === "local_ct2";
}

function serverValues(engine) {
  if (isLocalEngine(engine)) return { enabled: engine.enabled !== false };
  return {
    name: engine.name || "",
    apiType: engine.apiType === "anthropic_compatible" ? "anthropic_compatible" : "openai_compatible",
    model: engine.model || "",
    baseUrl: engine.baseUrl || "",
    apiKey: "",
    enabled: engine.enabled !== false,
  };
}

function readCardValues(card) {
  const get = (name) => card.querySelector(`[data-field="${name}"]`);
  const enabled = get("enabled");
  const name = get("name");
  if (!name) return { enabled: enabled ? enabled.checked !== false : true };
  return {
    name: name.value,
    apiType: get("apiType")?.value ?? "openai_compatible",
    model: get("model")?.value ?? "",
    baseUrl: get("baseUrl")?.value ?? "",
    apiKey: get("apiKey")?.value ?? "",
    enabled: enabled ? enabled.checked !== false : true,
  };
}

function sameValues(a, b) {
  if (!a || !b) return false;
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) if (a[key] !== b[key]) return false;
  return true;
}

function listCards(list) {
  return Array.from(list.querySelectorAll(".engine-card"));
}

function keyOfCard(card) {
  return card.dataset.draftKey || card.dataset.engineId;
}

// 重绘前把 DOM 中的当前输入与上次渲染值比较，记录用户改动过的卡片草稿。
function captureDrafts() {
  const list = $("#engineList");
  if (!list || typeof list.querySelectorAll !== "function") return;
  for (const card of listCards(list)) {
    const key = keyOfCard(card);
    if (!key || !baselines.has(key)) continue;
    const current = readCardValues(card);
    if (sameValues(current, baselines.get(key))) continue;
    const engine = engines.find((item) => cardKey(item) === key);
    if (engine && sameValues(current, serverValues(engine))) drafts.delete(key);
    else drafts.set(key, current);
  }
}

function captureFocus(list) {
  const active = typeof document !== "undefined" ? document.activeElement : null;
  if (!active || typeof active.closest !== "function" || active === list) return null;
  if (active.closest("#engineList") !== list) return null;
  const card = active.closest(".engine-card");
  if (!card) return null;
  return {
    key: keyOfCard(card),
    field: active.dataset?.field || "",
    action: active.dataset?.action || "",
    start: active.selectionStart,
    end: active.selectionEnd,
    direction: active.selectionDirection,
  };
}

function restoreFocus(list, snapshot) {
  if (!snapshot) return;
  const card = listCards(list).find((item) => keyOfCard(item) === snapshot.key);
  if (!card) return;
  let target = null;
  if (snapshot.field) target = card.querySelector(`[data-field="${snapshot.field}"]`);
  else if (snapshot.action) target = card.querySelector(`[data-action="${snapshot.action}"]`);
  if (!target || typeof target.focus !== "function") return;
  try { target.focus({ preventScroll: true }); } catch { target.focus(); }
  if (typeof snapshot.start === "number" && typeof target.setSelectionRange === "function") {
    try { target.setSelectionRange(snapshot.start, snapshot.end, snapshot.direction); } catch { /* 不支持选区的控件忽略 */ }
  }
}

function applyDrafts(list) {
  const liveKeys = new Set(engines.map(cardKey));
  for (const key of [...drafts.keys()]) if (!liveKeys.has(key)) drafts.delete(key);
  baselines.clear();
  for (const card of listCards(list)) {
    const key = keyOfCard(card);
    const draft = drafts.get(key);
    if (draft) {
      for (const [field, value] of Object.entries(draft)) {
        const input = card.querySelector(`[data-field="${field}"]`);
        if (!input) continue;
        if (field === "enabled") input.checked = Boolean(value);
        else input.value = value;
      }
    }
    baselines.set(key, readCardValues(card));
  }
}

function attachPendingNewEngines() {
  for (const pending of pendingNewEngines) {
    if (!engines.includes(pending)) engines.push(pending);
  }
}

function forgetDraft(key) {
  drafts.delete(key);
  baselines.delete(key);
}

function updateEngine(id, patch) {
  const previous = engines.find((engine) => engine.id === id);
  engines = engines.map((engine) => engine.id === id ? { ...engine, ...patch } : engine);
  render();
  if (id === LOCAL_ENGINE_ID) notifyLocalEngineStateChange(previous, engines.find((engine) => engine.id === id));
}

async function validateEngine(id) {
  updateEngine(id, { availability: "CHECKING", lastError: null });
  try {
    const result = await Api.validateTranslationEngine(id);
    const availability = String(
      result?.availability || (result?.available ? "AVAILABLE" : "UNAVAILABLE"),
    ).toUpperCase();
    updateEngine(id, {
      availability,
      lastCheckedAt: result?.checkedAt || Date.now(),
      lastError: result?.message || null,
    });
    return { ...result, availability };
  } catch (err) {
    updateEngine(id, {
      availability: "UNAVAILABLE",
      lastCheckedAt: Date.now(),
      lastError: err.message || "检测请求失败",
    });
    throw new Error(`检测失败：${err.message || "请求未完成"}`);
  }
}

function notifyValidation(result) {
  const success = isValidationSuccess(result);
  const detail = result?.message ? `：${result.message}` : "";
  toast(`${success ? "检测成功" : "检测失败"}${detail}`, success ? "ph-check-circle" : "ph-warning-circle");
}

function cardTemplate(engine) {
  if (engine.id === LOCAL_ENGINE_ID || engine.apiType === "local_ct2") {
    return localEngineCardTemplate(engine);
  }
  const status = statusView(engine.availability);
  const id = engine.id || "new";
  const isNew = !engine.id;
  const key = cardKey(engine);
  const prefix = fieldIdPrefix(key);
  const fid = (field) => `${prefix}-${field}`;
  return `<article class="engine-card" data-engine-id="${escapeHtml(id)}" data-draft-key="${escapeHtml(key)}">
    <div class="engine-card__top">
      <div class="engine-card__identity">
        <span class="engine-card__icon"><i class="ph ${engine.apiType === "anthropic_compatible" ? "ph-aperture" : "ph-brackets-curly"}"></i></span>
        <div><h3 class="engine-card__name">${escapeHtml(engine.name || "新翻译引擎")}</h3><div class="engine-card__type">${typeLabel(engine.apiType)}</div></div>
      </div>
        <span class="engine-status engine-status--${status[0]}">${engine.active ? "当前运行配置 · " : ""}${status[1]}</span>
    </div>
    <div class="engine-card__form">
      <div class="engine-field"><label for="${fid("name")}">显示名称</label><input id="${fid("name")}" data-field="name" value="${escapeHtml(engine.name || "")}" placeholder="例如：DeepSeek 主力" /></div>
      <div class="engine-card__grid">
        <div class="engine-field"><label for="${fid("apiType")}">API 接入类型</label><select id="${fid("apiType")}" data-field="apiType"><option value="openai_compatible" ${engine.apiType !== "anthropic_compatible" ? "selected" : ""}>OpenAI Compatible</option><option value="anthropic_compatible" ${engine.apiType === "anthropic_compatible" ? "selected" : ""}>Anthropic Compatible</option></select></div>
        <div class="engine-field"><label for="${fid("model")}">模型</label><input id="${fid("model")}" data-field="model" value="${escapeHtml(engine.model || "")}" placeholder="例如：gpt-4.1-mini" /></div>
      </div>
      <div class="engine-field"><label for="${fid("baseUrl")}">Base URL</label><input id="${fid("baseUrl")}" data-field="baseUrl" value="${escapeHtml(engine.baseUrl || "")}" placeholder="https://api.openai.com/v1" /></div>
      <div class="engine-field"><label for="${fid("apiKey")}">API Key ${engine.hasApiKey ? "<span style=\"color:var(--ok-text)\">· 已配置，留空保持不变</span>" : ""}</label><input id="${fid("apiKey")}" data-field="apiKey" type="password" autocomplete="new-password" placeholder="${engine.hasApiKey ? "已配置 · 不修改" : "粘贴 API Key"}" /></div>
    </div>
    <div class="engine-card__foot">
      <label class="engine-card__meta" for="${fid("enabled")}"><input id="${fid("enabled")}" data-field="enabled" type="checkbox" ${engine.enabled !== false ? "checked" : ""} /> 在任务页启用</label>
      <div class="engine-card__actions">
        ${!isNew ? `<button class="btn btn--ghost btn--sm" data-action="validate" type="button"${status[0] === "checking" ? " disabled aria-busy=\"true\"" : ""}><i class="ph ph-plugs-connected"></i><span>${status[0] === "checking" ? "检测中" : "检测"}</span></button>` : ""}
        <button class="btn btn--primary btn--sm" data-action="save" type="button"><i class="ph ph-floppy-disk"></i><span>保存</span></button>
        ${!isNew ? `<button class="iconbtn" data-action="delete" type="button" title="删除配置"><i class="ph ph-trash"></i></button>` : ""}
      </div>
    </div>
  </article>`;
}

function values(card) {
  const get = (name) => card.querySelector(`[data-field="${name}"]`);
  return {
    name: get("name").value.trim(), apiType: get("apiType").value,
    baseUrl: get("baseUrl").value.trim(), model: get("model").value.trim(),
    apiKey: get("apiKey").value.trim(), enabled: get("enabled").checked,
  };
}

function normalizedBaseUrl(value) {
  return (value || "").trim().replace(/\/+$/, "");
}

function isValidBaseUrl(value) {
  // URL 构造器会自动修正缺失的斜杠、反斜杠和部分空白字符。
  if (!/^https?:\/\/[^/]/i.test(value) || /[\s\\\x00-\x1f\x7f]/.test(value)) return false;
  try {
    return Boolean(new URL(value).hostname);
  } catch {
    return false;
  }
}

async function refresh(autoCheck = false) {
  try {
    const previousLocal = engines.find((engine) => engine.id === LOCAL_ENGINE_ID);
    engines = await Api.listTranslationEngines();
    if (!engines.length) engines = [{ ...DEFAULT_DEEPSEEK }];
    if (!engines.some((engine) => engine.id === LOCAL_ENGINE_ID)) engines.push({ ...LOCAL_ENGINE_DEFAULT });
    attachPendingNewEngines();
    const nextLocal = engines.find((engine) => engine.id === LOCAL_ENGINE_ID);
    // DeepSeek 是内置引擎；旧数据库或服务暂时不可用时也保持稳定的界面入口。
    render();
    syncModelPolling();
    notifyLocalEngineStateChange(previousLocal, nextLocal);
    if (autoCheck) {
      // 每次应用启动都重新检测已配置引擎，避免把上一次启动的结果当成当前状态。
      const configured = engines.filter((e) => e.id && e.hasApiKey);
      await Promise.allSettled(configured.map((engine) => validateEngine(engine.id)));
    }
  } catch (err) {
    const previousLocal = engines.find((engine) => engine.id === LOCAL_ENGINE_ID);
    engines = [{ ...DEFAULT_DEEPSEEK }, { ...LOCAL_ENGINE_DEFAULT }];
    attachPendingNewEngines();
    const nextLocal = engines.find((engine) => engine.id === LOCAL_ENGINE_ID);
    render();
    notifyLocalEngineStateChange(previousLocal, nextLocal);
    toast(err.message || "无法读取翻译引擎配置", "ph-warning-circle");
  }
}

function stopModelPolling() {
  if (modelPollTimer) clearTimeout(modelPollTimer);
  modelPollTimer = null;
}

function syncModelPolling() {
  stopModelPolling();
  const local = engines.find((engine) => engine.id === LOCAL_ENGINE_ID);
  const settingsVisible = state.view === "other-settings";
  if (!settingsVisible || !INSTALLING_STATES.has(String(local?.modelStatus || "").toUpperCase())) return;
  modelPollTimer = setTimeout(async () => {
    modelPollTimer = null;
    await refresh(false);
  }, POLL_INTERVAL_MS);
}

async function startLocalAction(id, action) {
  updateEngine(id, { modelStatus: action === "download" ? "DOWNLOADING" : "CHECKING", modelError: null });
  try {
    if (action === "download") await Api.downloadTranslationEngine(id);
    else {
      const result = await Api.validateTranslationEngine(id);
      if (result?.modelStatus) updateEngine(id, result);
      else await refresh(false);
      const current = engines.find((engine) => engine.id === id);
      const success = current?.modelStatus === "READY" || result?.available === true || String(result?.availability || "").toUpperCase() === "AVAILABLE";
      const detail = result?.message ? `：${result.message}` : success ? "：本地模型可用" : "：请先下载并转换模型";
      toast(`${success ? "离线检测成功" : "离线检测失败"}${detail}`, success ? "ph-check-circle" : "ph-warning-circle");
    }
    if (action === "download") await refresh(false);
    syncModelPolling();
  } catch (err) {
    updateEngine(id, { modelStatus: "FAILED", modelError: err.message || "请求未完成" });
    toast(err.message || "本地模型操作失败", "ph-warning-circle");
  }
}

function render() {
  const list = $("#engineList");
  if (!list) return;
  captureDrafts();
  if (clearDraftOnRender) {
    forgetDraft(clearDraftOnRender);
    clearDraftOnRender = null;
  }
  const focus = captureFocus(list);
  list.innerHTML = engines.map(cardTemplate).join("");
  if (typeof list.querySelectorAll === "function") {
    applyDrafts(list);
    restoreFocus(list, focus);
  }
}

async function onAction(event) {
  const action = event.target.closest("[data-action]")?.dataset.action;
  const card = event.target.closest(".engine-card");
  if (!action || !card) return;
  const id = card.dataset.engineId;
  try {
    if (action === "save") {
      if (id === LOCAL_ENGINE_ID) {
        await Api.updateTranslationEngine(id, {
          name: LOCAL_ENGINE_DEFAULT.name,
          apiType: "local_ct2",
          model: LOCAL_ENGINE_DEFAULT.model,
          baseUrl: "",
          apiKey: null,
          enabled: card.querySelector('[data-field="enabled"]')?.checked !== false,
        });
        forgetDraft(id);
        clearDraftOnRender = id;
        try {
          await refresh(false);
        } finally {
          clearDraftOnRender = null;
        }
        document.dispatchEvent(new CustomEvent("translation-engines-change"));
        toast("本地翻译引擎设置已保存", "ph-check-circle");
        return;
      }
      const payload = values(card);
      if (!payload.name || !payload.baseUrl || !payload.model) throw new Error("请填写名称、Base URL 和模型");
      if (!isValidBaseUrl(payload.baseUrl)) throw new Error("请填写有效的接口地址（Base URL），以 http:// 或 https:// 开头");
      // 重绘后的 baselines 可能已经包含草稿，必须与服务端保存的地址比较。
      const engine = engines.find(item => item.id === id);
      if (engine?.hasApiKey && !payload.apiKey && normalizedBaseUrl(engine.baseUrl) !== normalizedBaseUrl(payload.baseUrl)) {
        toast("修改接口地址（Base URL）时必须同时重新填写 API Key，以防已有密钥被发送到新地址", "ph-warning-circle");
        card.querySelector('[data-field="apiKey"]').focus();
        return;
      }
      const savedKey = keyOfCard(card) || id;
      const saved = id === "new" ? await Api.createTranslationEngine(payload) : await Api.updateTranslationEngine(id, payload);
      // 保存成功后丢弃该卡片草稿，让它显示服务端保存后的值；其他卡片的草稿保留。
      if (id === "new") pendingNewEngines = pendingNewEngines.filter((engine) => engine._draftKey !== savedKey);
      forgetDraft(savedKey);
      clearDraftOnRender = savedKey;
      // 重新读取列表，拿到后端计算的当前运行配置标记。
      try {
        await refresh(false);
      } finally {
        clearDraftOnRender = null;
      }
      if (saved.hasApiKey) {
        const result = await validateEngine(saved.id);
        notifyValidation(result);
      } else {
        toast("翻译引擎已保存，未配置 API Key", "ph-info");
      }
      document.dispatchEvent(new CustomEvent("translation-engines-change"));
      return;
    }
    if (action === "validate") {
      if (id === LOCAL_ENGINE_ID) {
        await startLocalAction(id, "validate");
        document.dispatchEvent(new CustomEvent("translation-engines-change"));
        return;
      }
      const result = await validateEngine(id);
      notifyValidation(result);
      document.dispatchEvent(new CustomEvent("translation-engines-change"));
      return;
    }
    if (action === "download" && id === LOCAL_ENGINE_ID) {
      await startLocalAction(id, "download");
      return;
    }
    if (action === "delete" && window.confirm("删除这个翻译引擎配置？")) {
      await Api.deleteTranslationEngine(id);
      engines = engines.filter((e) => e.id !== id);
      pendingNewEngines = pendingNewEngines.filter((e) => e._draftKey !== id);
      forgetDraft(id);
      clearDraftOnRender = id;
      try {
        render();
      } finally {
        clearDraftOnRender = null;
      }
      document.dispatchEvent(new CustomEvent("translation-engines-change"));
    }
  } catch (err) {
    toast(err.message || "操作失败", "ph-warning-circle");
  }
}

export function initTranslationSettings() {
  const add = $("#engineAdd");
  const list = $("#engineList");
  if (!add || !list) return;
  add.addEventListener("click", () => {
    const created = { apiType: "openai_compatible", availability: "UNCONFIGURED", enabled: true, _draftKey: `new-${++newEngineSeq}` };
    pendingNewEngines.push(created);
    engines.push(created);
    render();
    list.lastElementChild?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  list.addEventListener("click", onAction);
  let startupCheckPromise = refresh(true);
  document.addEventListener("viewchange", (event) => {
    if (event.detail?.view !== "other-settings" || event.detail?.settingsTab !== "engines" || state.view !== "other-settings") {
      stopModelPolling();
      return;
    }
    // 如果用户在启动检测完成前打开设置页，等待它结束，避免旧列表覆盖检测中的状态。
    startupCheckPromise.then(() => refresh(false));
  });
}
