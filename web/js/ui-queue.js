/* 处理队列：横向任务单元；按 id 复用行节点，保证进度平滑、入场只触发一次。 */

import { STEPS, STATUS_META, LANG_LABEL, TERMINAL } from "./constants.js";
import { $, el, escapeHtml, shortUrl, progressToStepIndex } from "./utils.js";
import {
  state, subscribe, visibleTasks,
  cancelTask, retryTask, deleteTask, loadTasks, loadMoreTasks,
  setView, setPreviewId, setSearchQuery, setLangFilter,
} from "./store.js";
import { Api, USE_MOCK } from "./api.js";
import { toast } from "./toast.js";
import { getLocale, translate } from "./i18n.js";

export const SEARCH_DEBOUNCE_MS = 250;

const queues = new Set();
let localeListenerBound = false;

export function initQueue({
  listSelector = "#taskList",
  origin = "web",
  searchSelector,
  clearSelector,
  langSelector,
  moreSelector,
  loadMoreSelector,
  debounceMs = SEARCH_DEBOUNCE_MS,
} = {}) {
  const isMcp = listSelector === "#mcpTaskList";
  const queue = {
    listEl: $(listSelector),
    searchEl: $(searchSelector || (isMcp ? "#mcpTaskSearch" : "#taskSearch")),
    clearEl: $(clearSelector || (isMcp ? "#mcpTaskSearchClear" : "#taskSearchClear")),
    langEl: $(langSelector || (isMcp ? "#mcpTaskLangFilter" : "#taskLangFilter")),
    moreEl: $(moreSelector || (isMcp ? "#mcpTaskListMore" : "#taskListMore")),
    loadMoreBtn: $(loadMoreSelector || (isMcp ? "#mcpTaskLoadMore" : "#taskLoadMore")),
    rows: new Map(),
    renderedSpecial: false,
    origin,
  };
  queues.add(queue);
  bindQueueControls(queue, debounceMs);
  subscribe(() => renderQueue(queue));
  if (!localeListenerBound) {
    localeListenerBound = true;
    document?.addEventListener?.("localechange", () => {
      for (const q of queues) renderQueue(q, { forceLocaleRefresh: true });
    });
  }
  renderQueue(queue);
}

function bindQueueControls(queue, debounceMs) {
  let searchTimer = null;
  const clearPendingSearch = () => {
    if (searchTimer !== null) {
      clearTimeout(searchTimer);
      searchTimer = null;
    }
  };

  if (queue.searchEl) {
    queue.searchEl.addEventListener("input", async () => {
      const value = String(queue.searchEl.value || "");
      if (queue.clearEl) queue.clearEl.hidden = !value.trim();
      clearPendingSearch();
      if (debounceMs <= 0) {
        await setSearchQuery(value);
        return;
      }
      searchTimer = setTimeout(() => {
        searchTimer = null;
        setSearchQuery(value);
      }, debounceMs);
    });
    queue.searchEl.addEventListener("keydown", async (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault?.();
      clearPendingSearch();
      await setSearchQuery(queue.searchEl.value || "");
    });
  }

  if (queue.clearEl && queue.searchEl) {
    queue.clearEl.addEventListener("click", async () => {
      clearPendingSearch();
      queue.searchEl.value = "";
      queue.clearEl.hidden = true;
      await setSearchQuery("");
      queue.searchEl.focus?.();
    });
  }

  if (queue.langEl) {
    populateLanguageOptions(queue);
    queue.langEl.addEventListener("change", async () => {
      await setLangFilter(queue.langEl.value || "all");
    });
  }

  if (queue.loadMoreBtn) {
    queue.loadMoreBtn.addEventListener("click", async () => {
      try {
        await loadMoreTasks();
      } catch (e) {
        toast(e.message || translate("加载更多任务失败"), "ph-warning-circle");
      }
    });
  }
}

function populateLanguageOptions(queue) {
  const langEl = queue.langEl;
  if (!langEl || typeof langEl.replaceChildren !== "function") return;
  const knownCodes = new Set(Object.keys(LANG_LABEL).filter((code) => code !== "auto"));
  for (const t of state.tasks) {
    if (t?.targetLang) knownCodes.add(t.targetLang);
  }
  const makeOption = (value, label) => {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    return opt;
  };
  const opts = [makeOption("all", translate("全部语言"))];
  for (const code of knownCodes) {
    opts.push(makeOption(code, translate(LANG_LABEL[code] || code)));
  }
  langEl.replaceChildren(...opts);
  if (langEl.dataset) langEl.dataset.populated = "1";
  langEl.value = state.langFilter || "all";
}

function syncQueueControls(queue, { forceLocaleRefresh = false } = {}) {
  if (queue.searchEl && String(queue.searchEl.value || "").trim() !== state.searchQuery) {
    queue.searchEl.value = state.searchQuery;
  }
  if (queue.clearEl) {
    const raw = queue.searchEl ? queue.searchEl.value : state.searchQuery;
    queue.clearEl.hidden = !String(raw || "").trim();
  }
  if (queue.langEl) {
    if (forceLocaleRefresh || queue.langEl.dataset?.populated !== "1") {
      populateLanguageOptions(queue);
    } else {
      const existingValues = new Set([...(queue.langEl.children || [])].map((opt) => opt.value));
      const hasMissing = state.tasks.some((t) => t?.targetLang && !existingValues.has(t.targetLang));
      if (hasMissing) populateLanguageOptions(queue);
    }
    queue.langEl.value = state.langFilter || "all";
  }
  const showMore = !state.loading && !state.loadError && Boolean(state.hasMore);
  if (queue.moreEl) queue.moreEl.hidden = !showMore;
  if (queue.loadMoreBtn) {
    queue.loadMoreBtn.disabled = Boolean(state.loadingMore);
    queue.loadMoreBtn.textContent = translate(state.loadingMore ? "加载中" : "加载更多");
  }
}

/* ---------- 整体渲染（复用节点） ---------- */
function renderQueue(queue, { forceLocaleRefresh = false } = {}) {
  syncQueueControls(queue, { forceLocaleRefresh });
  const { listEl, rows } = queue;
  if (state.loading) {
    listEl.replaceChildren(skeleton());
    rows.clear();
    queue.renderedSpecial = true;
    return;
  }
  if (state.loadError) {
    listEl.replaceChildren(loadErrorState());
    rows.clear();
    queue.renderedSpecial = true;
    return;
  }
  const visible = visibleTasks(queue.origin);
  if (visible.length === 0) {
    listEl.replaceChildren(emptyState());
    rows.clear();
    queue.renderedSpecial = true;
    return;
  }
  if (queue.renderedSpecial) {
    listEl.replaceChildren();
    queue.renderedSpecial = false;
  }

  // 更新或新建
  for (const t of visible) {
    let row = rows.get(t.id);
    if (row) {
      updateRow(row, t, { forceLocaleRefresh });
    } else {
      row = buildRow(t);
      rows.set(t.id, row);
    }
  }
  // 移除已不在列表中的行
  for (const [id, row] of [...rows]) {
    if (!visible.some((t) => t.id === id)) {
      row.remove();
      rows.delete(id);
    }
  }
  // 同步顺序（仅在位置不符时移动，避免重放入场动画）
  visible.forEach((t, i) => {
    const node = rows.get(t.id);
    if (listEl.children[i] !== node) listEl.insertBefore(node, listEl.children[i] || null);
  });
}

/* ---------- 单行构建 / 更新 ---------- */
export function ttsStatusLabel(status) {
  if (status === "SUCCESS") return translate("配音已生成");
  if (status === "MISSING") return translate("配音已清理");
  if (status === "FAILED") return translate("配音失败");
  return translate("配音中");
}

function hasDubbedDownload(t) {
  if (t.outputs !== undefined) {
    return Boolean(t.outputs?.dubbedVideo);
  }
  return t.ttsStatus === "SUCCESS" && t.resourceStatus !== "MISSING";
}

function buildRow(t) {
  const row = el("article", "qrow entering");
  row.dataset.id = t.id;
  row.innerHTML = `
    <div class="qrow__status"><i class="ph"></i></div>
    <div class="qrow__main">
      <div class="qrow__titleline">
        <span class="qrow__title"></span>
        <span class="qrow__badge"></span>
      </div>
      <div class="qrow__url"></div>
      <div class="qrow__meta"></div>
      <div class="qrow__dyn"></div>
    </div>
    <div class="qrow__actions"></div>`;
  row.addEventListener("animationend", () => row.classList.remove("entering"), { once: true });

  renderMetaTags(row, t);
  row.dataset.locale = getLocale();
  setHeader(row, t);
  applyDynamic(row, t);
  return row;
}

function renderMetaTags(row, t) {
  const metaBox = row.querySelector(".qrow__meta");
  if (t.needSubtitle === false) {
    metaBox.replaceChildren(tag(translate("仅下载视频")));
    return;
  }
  const ttsNodes = [];
  if (t.ttsEnabled) {
    const ttsTag = tag(ttsStatusLabel(t.ttsStatus));
    ttsTag.dataset.ttsTag = "1";
    ttsNodes.push(ttsTag);
  }
  const srcLabel = LANG_LABEL[t.sourceLang] || t.sourceLang;
  const dstLabel = LANG_LABEL[t.targetLang] || t.targetLang;
  metaBox.replaceChildren(
    tag(translate(`${srcLabel} → ${dstLabel}`)),
    tag(translate(t.mode === "bilingual" ? "双语对照" : "仅译文")),
    tag(translate(t.burn === "hard" ? "硬烧录" : "软字幕（可开关）")),
    ...ttsNodes,
    tag("whisper " + t.model),
  );
}

function updateRow(row, t, { forceLocaleRefresh = false } = {}) {
  setHeader(row, t);
  applyDynamic(row, t, { forceLocaleRefresh });
}

export function downgradeReasonText(reason, errno) {
  let text = "";
  if (reason === "USER_CLEANED") {
    text = translate("资源已被用户或系统清理");
  } else if (reason === "DISK_FAILURE") {
    text = translate("磁盘故障或读写错误");
  } else if (reason === "VOLUME_MIGRATED") {
    text = translate("存储卷已迁移或卸载");
  } else {
    text = translate("存储资源丢失");
  }
  if (errno != null && errno !== "") {
    text += ` (errno: ${errno})`;
  }
  return text;
}

function setHeader(row, t) {
  const meta = STATUS_META[t.status] || STATUS_META.PENDING;
  ["pending", "active", "success", "failed"].forEach((c) => row.classList.remove("is-" + c));
  row.classList.add("is-" + meta.cls);
  row.querySelector(".qrow__status i").className = "ph " + meta.icon;
  row.querySelector(".qrow__title").textContent = t.title || translate("处理中的视频");
  row.querySelector(".qrow__url").textContent = shortUrl(t.url);
  let badgeLabel = translate(meta.label);
  if (t._streamStatus === "reconnecting") {
    badgeLabel = translate("重连中");
  }
  const badgeContainer = row.querySelector(".qrow__badge");
  if (t.resourceStatus === "MISSING") {
    const reasonText = downgradeReasonText(t.downgradeReason, t.downgradeErrno);
    const reasonTitle = translate(`资源缺失原因：${reasonText}`);
    badgeContainer.innerHTML =
      `<span class="badge badge--${meta.cls}" title="${escapeHtml(reasonTitle)}"><i class="ph ${meta.icon}"></i>${escapeHtml(badgeLabel)}</span>`;
  } else {
    badgeContainer.innerHTML =
      `<span class="badge badge--${meta.cls}"><i class="ph ${meta.icon}"></i>${escapeHtml(badgeLabel)}</span>`;
  }
}

function categoryOf(status) {
  if (status === "FAILED" || status === "CANCELLED") return "failed";
  if (status === "SUCCESS") return "success";
  return "progress"; // pending / active
}

function applyDynamic(row, t, { forceLocaleRefresh = false } = {}) {
  const cat = categoryOf(t.status);
  const dubbedAvail = hasDubbedDownload(t) ? "1" : "0";
  const currentLocale = getLocale();
  const localeChanged = forceLocaleRefresh || row.dataset.locale !== currentLocale;
  const dyn = row.querySelector(".qrow__dyn");
  const actions = row.querySelector(".qrow__actions");
  if (localeChanged) {
    row.dataset.locale = currentLocale;
    renderMetaTags(row, t);
  }
  const ttsTag = row.querySelector("[data-tts-tag]");
  if (ttsTag) ttsTag.textContent = ttsStatusLabel(t.ttsStatus);

  if (row.dataset.cat !== cat || localeChanged) {
    row.dataset.cat = cat;
    row.dataset.dubbedAvail = dubbedAvail;
    dyn.innerHTML = dynMarkup(cat, t);
    if (cat === "failed") fillError(dyn, t);
    actions.replaceChildren(...buildActions(t, cat));
  } else if (row.dataset.dubbedAvail !== dubbedAvail) {
    row.dataset.dubbedAvail = dubbedAvail;
    actions.replaceChildren(...buildActions(t, cat));
  }
  if (cat === "progress") updateTrack(row, t);
  if (cat === "failed") fillError(dyn, t); // 错误文案可能更新
}

function dynMarkup(cat, task) {
  if (cat === "success") return `<div class="donebar"></div>`;
  if (cat === "failed") return `<div class="qrow__error"></div>`;
  const steps = task.ttsEnabled ? [...STEPS, { label: "生成配音" }, { label: "封装配音" }] : STEPS;
  const segs = steps.map(
    (s) => `<div class="track__seg"><div class="track__bar"></div><div class="track__label">${escapeHtml(translate(s.label))}</div></div>`
  ).join("");
  return `
    <div class="progress-line">
      <span class="progress-line__step"></span>
      <span class="progress-line__pct num"></span>
    </div>
    <div class="track">${segs}</div>`;
}

function updateTrack(row, t) {
  const meta = STATUS_META[t.status] || STATUS_META.PENDING;
  const isActive = !TERMINAL.has(t.status) && t.status !== "PENDING";
  const curIdx = t.status === "SYNTHESIZING" ? STEPS.length : t.status === "DUBBING" ? STEPS.length + 1 : progressToStepIndex(t.progress);
  const segs = row.querySelectorAll(".track__seg");
  segs.forEach((s, i) => {
    s.classList.toggle("is-done", t.status !== "PENDING" && i < curIdx);
    s.classList.toggle("is-current", isActive && i === curIdx);
  });
  let stepText = t.status === "PENDING" ? translate("排队中") : translate(meta.label);
  if (t._streamStatus === "reconnecting") {
    const reconnectText = translate(` (重连中 ${t._retryCount || 1} 次...)`);
    stepText += reconnectText.startsWith(" ") ? reconnectText : ` ${reconnectText}`;
  } else if (t._streamStatus === "timeout") {
    stepText += ` ${translate("(进度流已超时)")}`;
  }
  row.querySelector(".progress-line__step").textContent = stepText;
  row.querySelector(".progress-line__pct").textContent = Math.round(t.progress) + "%";
}

function fillError(dyn, t) {
  const box = dyn.querySelector(".qrow__error");
  if (!box) return;
  const hint = errorHint(t.error, t.errorCode);
  box.innerHTML =
    `<b>${escapeHtml(t.error || translate("处理失败"))}</b>` +
    (hint ? `<div class="qrow__hint">${hint}</div>` : "");
}

export function errorHint(msg, code) {
  if (code === "unauthorized" || code === "missing_api_key")
    return translate("API Key 无效或未设置，请检查设置页中的业务配置或翻译引擎设置");
  if (code === "rate_limited")
    return translate("翻译 API 达到调用频率限制，请稍后重试或更换 API Key");
  if (code === "network_error")
    return translate("连接翻译 API 超时或网络异常，请检查网络设置或代理");
  if (code === "invalid_response")
    return translate("翻译 API 返回数据格式无法解析，请尝试更换模型或稍后重试");
  if (code === "internal_error")
    return translate("处理过程中发生内部错误，请检查任务日志并稍后重试");

  const m = (msg || "").toLowerCase();
  if (m.includes("403") && (m.includes("下载") || m.includes("download")))
    return translate("站点拒绝了媒体文件请求（403）。链接解析成功不代表媒体可下载；请检查 yt-dlp 版本、站点要求的登录态或播放令牌后重试");
  if (m.includes("模型") || m.includes("whisper"))
    return translate("请在本地模型设置中下载并检查 Whisper 模型");
  if (m.includes("deepseek") || m.includes("api key"))
    return translate("检查设置页中的模型密钥或已保存的翻译引擎配置");
  if (m.includes("libass") || m.includes("ffmpeg"))
    return translate("检查 ffmpeg 是否安装且带 <code>libass</code>");
  if (m.includes("下载") || m.includes("download") || m.includes("404"))
    return translate("检查链接是否有效，或该站点是否需要 cookies");
  return "";
}

/* ---------- 行操作 ---------- */
function buildActions(t, cat) {
  if (cat === "success") {
    return [
      iconBtn("ph-play", "预览", "iconbtn--accent", () => {
        setPreviewId(t.id);
        setView("preview");
      }),
      iconBtn("ph-folder-open", "打开文件夹", "", () => openFolder(t)),
      iconBtn("ph-download-simple", "下载视频", "", () => download(t, "video")),
      ...(hasDubbedDownload(t) ? [iconBtn("ph-speaker-high", "下载配音视频", "", () => download(t, "dubbed"))] : []),
      subtitleBtn(t),
      iconBtn("ph-trash", "删除", "iconbtn--danger", () => remove(t)),
    ];
  }
  if (cat === "failed") {
    return [
      iconBtn("ph-folder-open", "打开文件夹", "", () => openFolder(t)),
      iconBtn("ph-arrow-clockwise", "重试", "iconbtn--accent", () => retry(t)),
      iconBtn("ph-trash", "删除", "iconbtn--danger", () => remove(t)),
    ];
  }
  return [
    iconBtn("ph-folder-open", "打开文件夹", "", () => openFolder(t)),
    iconBtn("ph-stop-circle", "取消", "iconbtn--danger", () => cancel(t)),
    iconBtn("ph-trash", "删除", "iconbtn--danger", () => remove(t)),
  ];
}

// 「下载字幕」按钮：仅下载视频任务（needSubtitle=false）保留占位但禁用，
// 与 ui-preview.js 的 hasSubtitledVideo 处理对齐，避免误触打开错误响应的新标签页。
export function subtitleBtn(t) {
  const b = iconBtn("ph-closed-captioning", "下载字幕", "", () => download(t, "subtitle"));
  if (t.needSubtitle === false) {
    b.disabled = true;
    b.title = translate("该任务未生成字幕");
  }
  return b;
}

function iconBtn(icon, label, extra, onClick) {
  const b = el("button", "iconbtn" + (extra ? " " + extra : ""));
  b.type = "button";
  const text = translate(label);
  b.title = text;
  b.setAttribute("aria-label", text);
  b.innerHTML = `<i class="ph ${icon}" aria-hidden="true"></i>`;
  b.addEventListener("click", onClick);
  return b;
}

export function download(t, kind) {
  if (kind === "subtitle" && t.needSubtitle === false) {
    toast(translate("该任务未生成字幕"), "ph-closed-captioning");
    return;
  }
  if (USE_MOCK) {
    toast(translate(kind === "video" ? "示例模式：成品下载占位" : "示例模式：字幕下载占位"));
    return;
  }
  window.open(Api.downloadUrl(t.id, kind), "_blank");
}

// 打开当前任务对应的本地产物文件夹。
async function openFolder(t) {
  try {
    await Api.openFolder(t.id);
    toast(translate(USE_MOCK ? "示例模式：文件夹打开占位" : "已打开任务文件夹"), "ph-folder-open");
  } catch (e) {
    toast(e.message || translate("打开文件夹失败"), "ph-warning-circle");
  }
}

async function cancel(t) {
  try {
    await cancelTask(t.id);
    toast(translate("已取消任务"), "ph-stop-circle");
  } catch (e) {
    toast(e.message || translate("取消失败"), "ph-warning-circle");
  }
}

async function retry(t) {
  try {
    await retryTask(t.id);
    toast(translate("已重新加入队列"), "ph-arrow-clockwise");
  } catch (e) {
    toast(e.message || translate("重试失败"), "ph-warning-circle");
  }
}

async function remove(t) {
  try {
    await deleteTask(t.id);
    toast(translate("已删除任务"), "ph-trash");
  } catch (e) {
    toast(e.message || translate("删除失败"), "ph-warning-circle");
  }
}

/* ---------- 特殊态 ---------- */
function tag(text) {
  const s = el("span", "tag");
  s.textContent = text;
  return s;
}

function skeleton() {
  const frag = document.createDocumentFragment();
  for (let i = 0; i < 3; i++) {
    const s = el("div", "skel");
    s.innerHTML = `
      <div class="skel__tile sk"></div>
      <div class="skel__lines">
        <div class="sk" style="width:46%"></div>
        <div class="sk" style="width:28%;height:9px"></div>
        <div class="sk" style="width:100%;height:6px;margin-top:4px"></div>
      </div>`;
    frag.append(s);
  }
  const wrap = el("div");
  wrap.style.display = "flex";
  wrap.style.flexDirection = "column";
  wrap.style.gap = "10px";
  wrap.append(frag);
  return wrap;
}

function emptyState() {
  const hasActiveCriteria = state.filter !== "all"
    || Boolean(String(state.searchQuery || "").trim())
    || (Boolean(state.langFilter) && state.langFilter !== "all");
  const filtered = state.tasks.length > 0 || hasActiveCriteria;
  const e = el("div", "state");
  const title = translate(filtered ? "该筛选下没有任务" : "队列为空");
  const desc = translate(
    filtered ? "切换上方筛选查看其它任务。" : "在上方命令栏粘贴视频链接，点击开始处理即可加入队列。"
  );
  e.innerHTML = `
    <div class="state__icon"><i class="ph ${filtered ? "ph-funnel" : "ph-tray"}" aria-hidden="true"></i></div>
    <div class="state__title">${escapeHtml(title)}</div>
    <div class="state__desc">${escapeHtml(desc)}</div>`;
  return e;
}

function loadErrorState() {
  const e = el("div", "state state--error");
  if (state.loadErrorStatus === 401) {
    e.innerHTML = `
      <div class="state__icon"><i class="ph ph-lock" aria-hidden="true"></i></div>
      <div class="state__title">${escapeHtml(translate("需要 API Token"))}</div>
      <div class="state__desc">${escapeHtml(translate("后端已运行，请在「其他设置 → 后端连接 · API Token」填写后保存。"))}</div>`;
    const btn = el("button", "btn btn--ghost btn--sm state__action");
    btn.textContent = translate("前往设置");
    btn.addEventListener("click", () => {
      setView("other-settings");
      const connection = document.querySelector("#apiConnection");
      if (connection) connection.open = true;
      document.querySelector("#apiConnectionToken")?.focus();
    });
    e.append(btn);
    return e;
  }
  const base = window.APP_CONFIG.API_BASE_URL;
  e.innerHTML = `
    <div class="state__icon"><i class="ph ph-plugs" aria-hidden="true"></i></div>
    <div class="state__title">${escapeHtml(translate("无法连接后端"))}</div>
    <div class="state__desc">${escapeHtml(translate("确认后端已在运行："))}<code>${escapeHtml(base)}</code></div>`;
  const btn = el("button", "btn btn--ghost btn--sm state__action");
  btn.innerHTML = `<i class="ph ph-arrow-clockwise"></i><span>${escapeHtml(translate("重试"))}</span>`;
  btn.addEventListener("click", () => loadTasks());
  e.append(btn);
  return e;
}
