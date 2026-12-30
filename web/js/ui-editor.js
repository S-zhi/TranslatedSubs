/* 字幕编辑：左侧任务选择 + 音画联动试听 + 查找替换 + 虚拟列表双轨对照编辑。
 * 数据走 Api.getSubtitles / saveSubtitlesBatch / reburnSubtitles。
 */

import { createStylePanel } from "./ui-subtitle-style.js";
import { translate } from "./i18n.js";
import { LANG_LABEL } from "./constants.js";
import { $, el, escapeHtml } from "./utils.js";
import { state, subscribe, setEditorDirty } from "./store.js";
import { Api } from "./api.js";
import { toast } from "./toast.js";
import { createEditorPlayerController } from "./ui-editor-player.js";
import { createEditorSearchController } from "./ui-editor-search.js";
import { createVirtualSubList } from "./ui-editor-virtual.js";
import { createEditorHistory, firstChangedRow, snapshot } from "./ui-editor-history.js";
import { planSplit } from "./ui-editor-split.js";

const history = createEditorHistory();
let caret = null;
let undoBtn, redoBtn;
let listEl, hintEl, titleEl, subEl, actionsEl, versionSelect, versionInput, burnModeSelect, styleSelect;
let subsEl;
let addBtn, saveBtn, reburnBtn;
let railEl, railToggle;

let playerCtrl = null;
let searchCtrl = null;
let virtualList = null;

const EDITOR_RAIL_COLLAPSED_KEY = "subtrans_editor_rail_collapsed_v1";

let currentTaskId = null;
let loadedPlayerTaskId = null;
let currentDoc = null;        // { taskId, title, burn, hasOriginal, hasTranslated, original, translated, currentVersion, versions }
let currentVersion = null;
let selectedBurnMode = null;
let hardBurnSupported = null;
let readinessPromise = null;
let loadSeq = 0;
let initSeq = 0;
let dirty = false;
let stylePanel = null;
let unsubscribeStore = null;
const savingTaskIds = new Set();
const reburningTaskIds = new Set();
let styleTaskId = null;

export function handleEditorBeforeUnload(event) {
  if (!dirty) return false;
  event?.preventDefault?.();
  if (event && typeof event === "object") {
    event.returnValue = "";
  }
  return true;
}

let activePlayIndex = -1;
let activeLoopIndex = -1;
let searchMatchSet = new Set();
let currentSearchIndex = -1;

export function initEditor() {
  initSeq += 1;
  loadSeq += 1;
  currentTaskId = null;
  currentDoc = null;
  currentVersion = null;
  selectedBurnMode = null;
  styleTaskId = null;
  stylePanel = null;
  hardBurnSupported = null;
  readinessPromise = null;
  savingTaskIds.clear();
  reburningTaskIds.clear();
  virtualList?.destroy?.();
  playerCtrl?.destroy?.();

  listEl = $("#editorList");
  hintEl = $("#editorHint");
  railEl = document.querySelector(".editor__rail");
  railToggle = $("#editorRailToggle");
  titleEl = $("#editorTitle");
  subEl = $("#editorSub");
  actionsEl = $("#editorActions");
  versionSelect = $("#editorVersionSelect");
  versionInput = $("#editorVersion");
  burnModeSelect = $("#editorBurnMode");
  styleSelect = $("#editorSubtitleStyle");
  subsEl = $("#editorSubs");
  undoBtn = $("#editorUndo");
  redoBtn = $("#editorRedo");
  const isMac = /mac/i.test(globalThis.navigator?.userAgentData?.platform || globalThis.navigator?.platform);
  if (undoBtn) undoBtn.title = isMac ? "⌘Z" : "Ctrl+Z";
  if (redoBtn) redoBtn.title = isMac ? "⇧⌘Z" : "Ctrl+Shift+Z";
  addBtn = $("#editorAdd");
  saveBtn = $("#editorSave");
  reburnBtn = $("#editorReburn");
  resetHistory();

  activePlayIndex = -1;
  activeLoopIndex = -1;
  searchMatchSet = new Set();
  currentSearchIndex = -1;
  loadedPlayerTaskId = null;

  virtualList = createVirtualSubList({
    container: subsEl,
    buildRow: (index) => buildRow(index, { forceHours: hasHourRange() }),
    syncRowIndex,
    onMountRow: (row) => {
      row.querySelectorAll?.(".subrow__text")?.forEach((textArea) => resizeTextarea(textArea));
    },
    beforeUnmount(row, index) {
      commitRowInputs(row, index);
      if (row.contains?.(document.activeElement)) history.breakCoalescing();
    },
  });

  playerCtrl = createEditorPlayerController({
    panelEl: $("#editorPlayer"),
    stageEl: $("#editorPlayerStage"),
    captionEl: $("#editorPlayerCaption"),
    playBtn: $("#editorPlayToggle"),
    prevBtn: $("#editorPrevLine"),
    nextBtn: $("#editorNextLine"),
    followBtn: $("#editorFollowToggle"),
    loopBtn: $("#editorLoopLine"),
    trackSelect: $("#editorPlayerTrack"),
    isActiveView: () => state.view === "editor",
    getEntries: combinedEntries,
    getCues: () => currentDoc?.translated || [],
    getPreview: () => stylePanel?.preview,
    fullscreenBtn: $("#styleFullscreen"),
    sourceMissing(missing) {
      const hint = $("#styleSourceHint");
      if (hint) hint.textContent = missing ? "源视频不可用，仅可预览示例，无法重烧。" : "";
      stylePanel?.setMissing(missing);
      syncActionControls();
    },
    onActiveChange: (nextIndex, { follow } = {}) => {
      const prev = activePlayIndex;
      activePlayIndex = nextIndex;
      if (prev >= 0 && prev !== nextIndex) {
        const prevRow = virtualList?.getMountedRow(prev);
        if (prevRow) applyRowHighlights(prevRow, prev);
      }
      if (nextIndex >= 0) {
        if (follow) {
          virtualList?.scrollToIndex(nextIndex, { block: "nearest" });
        }
        const nextRow = virtualList?.getMountedRow(nextIndex);
        if (nextRow) applyRowHighlights(nextRow, nextIndex);
      }
    },
    onLoopChange: (nextLoopIndex) => {
      const prevLoop = activeLoopIndex;
      activeLoopIndex = nextLoopIndex;
      if (prevLoop >= 0 && prevLoop !== nextLoopIndex) {
        const prevRow = virtualList?.getMountedRow(prevLoop);
        if (prevRow) applyRowHighlights(prevRow, prevLoop);
      }
      if (nextLoopIndex >= 0) {
        const nextRow = virtualList?.getMountedRow(nextLoopIndex);
        if (nextRow) applyRowHighlights(nextRow, nextLoopIndex);
      }
    },
  });

  searchCtrl = createEditorSearchController({
    barEl: $("#editorSearchBar"),
    searchInput: $("#editorSearchInput"),
    replaceInput: $("#editorSearchReplace"),
    localeSelect: $("#editorSearchLocale"),
    caseBtn: $("#editorSearchCase"),
    countEl: $("#editorSearchCount"),
    prevBtn: $("#editorSearchPrev"),
    nextBtn: $("#editorSearchNext"),
    replaceOneBtn: $("#editorReplaceOne"),
    replaceAllBtn: $("#editorReplaceAll"),
    getDoc: () => currentDoc,
    onNavigate: (index) => {
      virtualList?.scrollToIndex(index, { block: "center" });
      const row = virtualList?.getMountedRow(index);
      if (row) applyRowHighlights(row, index);
    },
    onMatchesChange: (matches, activeIndex) => {
      searchMatchSet = new Set(matches);
      currentSearchIndex = activeIndex;
      refreshMountedHighlights();
    },
    onReplace: ({ changedIndices = [], isAll = false } = {}) => {
      markDirty();
      if (isAll) {
        for (const [idx] of virtualList?.getMountedRows() || []) {
          if (changedIndices.includes(idx)) {
            virtualList.refreshRow(idx);
          }
        }
      } else {
        for (const idx of changedIndices) {
          virtualList?.refreshRow(idx);
        }
      }
      playerCtrl?.syncEntries();
    },
  });
  undoBtn?.addEventListener("click", () => restoreHistory("undo"));
  redoBtn?.addEventListener("click", () => restoreHistory("redo"));
  document.removeEventListener?.("click", closeSplitMenu);
  document.addEventListener?.("click", closeSplitMenu);
  document.removeEventListener?.("keydown", handleHistoryKey);
  document.addEventListener?.("keydown", handleHistoryKey);
  addBtn.addEventListener("click", () => onAdd());
  saveBtn.addEventListener("click", () => onSave());
  reburnBtn.addEventListener("click", () => onReburn());
  versionSelect?.addEventListener("change", () => onVersionChange());
  burnModeSelect?.addEventListener("change", () => {
    selectedBurnMode = normalizeBurnMode(burnModeSelect.value, defaultTaskBurnMode());
    syncActionControls();
    playerCtrl?.showSource();
    playerCtrl?.syncEntries();
  });
  railToggle.addEventListener("click", toggleRail);
  setRailCollapsed(readRailCollapsed());

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.removeEventListener?.("beforeunload", handleEditorBeforeUnload);
    window.addEventListener("beforeunload", handleEditorBeforeUnload);
  }

  unsubscribeStore?.();
  unsubscribeStore = subscribe(renderIfActive);
  renderIfActive();
}

function readRailCollapsed() {
  try { return window.localStorage.getItem(EDITOR_RAIL_COLLAPSED_KEY) === "1"; } catch (_) { return false; }
}

function setRailCollapsed(collapsed) {
  const editor = railEl?.closest(".editor");
  if (!editor || !railToggle) return;
  editor.classList.toggle("is-rail-collapsed", collapsed);
  railToggle.setAttribute("aria-expanded", String(!collapsed));
  railToggle.title = collapsed ? "展开任务面板" : "收起任务面板";
  railToggle.querySelector("i").className = `ph ${collapsed ? "ph-caret-right" : "ph-caret-left"}`;
  const label = collapsed ? "展开任务面板" : "收起任务面板";
  railToggle.querySelector(".sr-only").textContent = label;
}

function toggleRail() {
  const collapsed = !railEl.closest(".editor").classList.contains("is-rail-collapsed");
  setRailCollapsed(collapsed);
  try { window.localStorage.setItem(EDITOR_RAIL_COLLAPSED_KEY, collapsed ? "1" : "0"); } catch (_) {}
}

function resetEditorSelection() {
  loadSeq += 1;
  currentTaskId = null;
  loadedPlayerTaskId = null;
  currentDoc = null;
  currentVersion = null;
  selectedBurnMode = null;
  styleTaskId = null;
  stylePanel = null;
  activePlayIndex = -1;
  activeLoopIndex = -1;
  searchMatchSet = new Set();
  currentSearchIndex = -1;
  renderVersionOptions([], null);
  searchCtrl?.reset?.();
  searchCtrl?.setVisible(false);
  playerCtrl?.reset?.();
  resetHistory();
}

function renderIfActive(detail) {
  if (detail?.type === "editor-dirty") return;
  if (state.view !== "editor") {
    if (
      currentTaskId
      && detail?.id === currentTaskId
      && (detail?.type === "deleted" || detail?.type === "retried")
    ) {
      resetEditorSelection();
    }
    return;
  }
  renderList();
  if (currentTaskId) {
    // 任务可能已被删/重试：始终以 state 为准同步一次
    const t = state.tasks.find((x) => x.id === currentTaskId);
    if (t) {
      titleEl.textContent = t.title || "字幕编辑";
    }
  }
}

/* ---------- 左侧任务列 ---------- */

function renderList() {
  const candidates = state.tasks.filter((t) => t.status === "SUCCESS" && t.needSubtitle !== false);
  listEl.replaceChildren();
  if (candidates.length === 0) {
    if (currentTaskId || currentDoc || dirty) {
      resetEditorSelection();
    }
    hintEl.textContent = "完成一个需要字幕的任务后会自动出现在这里";
    const e = el("div", "state");
    e.innerHTML = `
      <div class="state__icon"><i class="ph ph-text-aa" aria-hidden="true"></i></div>
      <div class="state__title">还没有可编辑的任务</div>
      <div class="state__desc">先在「任务」里跑一次完整流水线，生成 original.srt / translated.srt 后再回来。</div>`;
    listEl.append(e);
    actionsEl.hidden = true;
    searchCtrl?.setVisible(false);
    loadedPlayerTaskId = null;
    playerCtrl?.reset();
    renderSubsEmpty("未选择任务");
    return;
  }
  hintEl.textContent = "共 " + candidates.length + " 个可编辑任务";

  // 如果当前选中的任务已经不在列表里，重置
  if (currentTaskId && !candidates.some((t) => t.id === currentTaskId)) {
    resetEditorSelection();
  }
  if (!currentTaskId) {
    currentTaskId = candidates[0].id;
    currentVersion = null;
    selectedBurnMode = null;
  }
  syncStyleSelectForTask(currentTaskId);

  for (const t of candidates) {
    const item = el("button", "editem" + (t.id === currentTaskId ? " is-active" : ""));
    item.type = "button";
    item.dataset.id = t.id;
    item.innerHTML = `
      <span class="editem__thumb" aria-hidden="true"><i class="ph ph-text-aa"></i></span>
      <span class="editem__body">
        <span class="editem__title">${escapeHtml(t.title || "成品视频")}</span>
        <span class="editem__meta">${LANG_LABEL[t.targetLang] || t.targetLang} · ${t.burn === "hard" ? "硬字幕" : "软字幕（可开关）"}</span>
      </span>`;
    item.addEventListener("click", () => selectTask(t.id));
    listEl.append(item);
  }

  // 只在选中变化时拉数据。
  ensureLoaded();
}

function selectTask(id) {
  if (id === currentTaskId) return;
  if (dirty && !confirm("当前修改尚未保存，切换任务会丢失。确定继续？")) return;
  loadSeq += 1;
  currentTaskId = id;
  loadedPlayerTaskId = null;
  currentVersion = null;
  selectedBurnMode = null;
  activePlayIndex = -1;
  activeLoopIndex = -1;
  searchMatchSet = new Set();
  currentSearchIndex = -1;
  stylePanel = null;
  playerCtrl?.reset();
  currentDoc = null; // 强制重拉
  resetHistory();
  if (versionInput) versionInput.value = "";
  syncStyleSelectForTask(id);
  renderVersionOptions([], null);
  syncActionControls();
  renderList();
}

function syncStyleSelectForTask(taskId) {
  if (!styleSelect || styleTaskId === taskId) return;
  styleTaskId = taskId;
  const task = state.tasks.find((x) => x.id === taskId);
  const taskStyle = task?.subtitleStyle || "";
  const hasOption = Array.from(styleSelect.options || []).some((opt) => opt.value === taskStyle);
  styleSelect.value = hasOption ? taskStyle : "";
  const hint = $("#styleSourceHint");
  if (hint) hint.textContent = "";
  const current = () => currentTaskId === taskId && stylePanel === panel;
  const panel = createStylePanel(task, styleSelect, playerCtrl, syncDirty, current);
  stylePanel = panel;
}

/* ---------- 数据加载 ---------- */

function renderVersionOptions(versions = [], activeVersion = null) {
  if (!versionSelect) return;
  versionSelect.replaceChildren();
  const mainOption = document.createElement("option");
  mainOption.value = "";
  mainOption.textContent = "当前主字幕";
  versionSelect.append(mainOption);
  const merged = Array.from(
    new Set([
      ...(Array.isArray(versions) ? versions.filter(Boolean) : []),
      ...(activeVersion ? [activeVersion] : []),
    ]),
  ).sort();
  for (const ver of merged) {
    const opt = document.createElement("option");
    opt.value = ver;
    opt.textContent = ver;
    versionSelect.append(opt);
  }
  versionSelect.value = activeVersion || "";
}

async function ensureLoaded() {
  if (!currentTaskId) return;
  if (burnModeSelect && hardBurnSupported === null) {
    void refreshHardBurnCapability();
  }
  if (
    currentDoc
    && currentDoc.taskId === currentTaskId
    && (currentDoc.currentVersion ?? null) === currentVersion
  ) {
    renderMain();
    return;
  }
  const taskId = currentTaskId;
  const version = currentVersion;
  const seq = ++loadSeq;
  try {
    const doc = await Api.getSubtitles(taskId, version);
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    currentDoc = {
      ...doc,
      currentVersion: doc.currentVersion ?? version ?? null,
      versions: Array.isArray(doc.versions) ? [...doc.versions] : [],
    };
    currentVersion = currentDoc.currentVersion;
    resetHistory();
    renderMain();
  } catch (e) {
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    toast(e.message || "加载字幕失败", "ph-warning-circle");
    renderSubsEmpty(e.message || "无法加载字幕");
  }
}

async function onVersionChange() {
  if (!currentTaskId || !versionSelect) return;
  const prevVersion = currentVersion;
  const nextVersion = (versionSelect.value || "").trim() || null;
  if (nextVersion === prevVersion) return;
  if (!history.isSaved(currentDoc) && !confirm("当前修改尚未保存，切换版本会丢失。确定继续？")) {
    versionSelect.value = prevVersion || "";
    return;
  }
  const taskId = currentTaskId;
  const seq = ++loadSeq;
  versionSelect.disabled = true;
  try {
    const doc = await Api.getSubtitles(taskId, nextVersion);
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    currentDoc = {
      ...doc,
      currentVersion: doc.currentVersion ?? nextVersion ?? null,
      versions: Array.isArray(doc.versions) ? [...doc.versions] : [],
    };
    currentVersion = currentDoc.currentVersion;
    resetHistory();
    versionInput.value = "";
    renderMain();
  } catch (e) {
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    versionSelect.value = prevVersion || "";
    toast(e.message || "加载字幕版本失败", "ph-warning-circle");
  } finally {
    if (versionSelect) versionSelect.disabled = false;
  }
}

function updateSubHeaderSummary() {
  if (!currentDoc || !subEl) return;
  const t = state.tasks.find((x) => x.id === currentTaskId);
  const burn = t ? (t.burn === "hard" ? "硬字幕" : "软字幕（可开关）") : "";
  subEl.textContent = currentVersion
    ? `当前查看历史版本：${currentVersion} · 清空版本号保存可恢复覆盖主字幕 · 共 ${entryCount()} 条`
    : `烧录方式：${burn} · 原文与译文对照编辑 · 共 ${entryCount()} 条`;
}

function renderMain() {
  if (!currentDoc) return;
  const t = state.tasks.find((x) => x.id === currentTaskId);
  titleEl.textContent = t ? (t.title || "字幕编辑") : "字幕编辑";
  updateSubHeaderSummary();
  renderVersionOptions(currentDoc.versions || [], currentVersion);
  syncBurnModeControl();
  syncActionControls();
  actionsEl.hidden = false;
  searchCtrl?.setVisible(true);
  if (t && loadedPlayerTaskId !== t.id) {
    loadedPlayerTaskId = t.id;
    void playerCtrl?.loadTask(t);
  }
  playerCtrl?.syncEntries();
  searchCtrl?.refresh({ preserveCursor: false, navigate: false });
  renderSubs();
}

/* ---------- 字幕条目 ---------- */

function editableLocalesFor(doc) {
  if (!doc) return [];
  return ["original", "translated"].filter((locale) => {
    const available = locale === "original" ? doc.hasOriginal : doc.hasTranslated;
    return available || (doc[locale] || []).length > 0;
  });
}

function editableLocales() {
  return editableLocalesFor(currentDoc);
}

function entriesFor(locale) {
  return currentDoc?.[locale] || [];
}

function entryCount() {
  return Math.max(...editableLocales().map((locale) => entriesFor(locale).length), 0);
}

function entryAt(locale, index) {
  return entriesFor(locale)[index] || null;
}

function combinedEntries() {
  const count = entryCount();
  const list = new Array(count);
  for (let i = 0; i < count; i += 1) {
    const orig = entryAt("original", i);
    const trans = entryAt("translated", i);
    const timing = trans || orig;
    if (!timing) {
      list[i] = null;
      continue;
    }
    list[i] = {
      start: timing.start,
      end: timing.end,
      original: orig?.text || "",
      translated: trans?.text || "",
    };
  }
  return list;
}

function renderSubsEmpty(msg) {
  virtualList?.reset(0);
  subsEl.replaceChildren();
  const e = el("div", "state");
  e.innerHTML = `
    <div class="state__icon"><i class="ph ph-text-aa" aria-hidden="true"></i></div>
    <div class="state__title">${escapeHtml(msg || "没有字幕")}</div>`;
  subsEl.append(e);
}

function hasHourRange() {
  return editableLocales().some((locale) =>
    entriesFor(locale).some((entry) => {
      if (!entry) return false;
      const startMs = Number.isFinite(entry.start) ? Math.round(Math.max(0, entry.start) * 1000) : 0;
      const endMs = Number.isFinite(entry.end) ? Math.round(Math.max(0, entry.end) * 1000) : 0;
      return startMs >= 3_600_000 || endMs >= 3_600_000;
    }),
  );
}

function renderSubs() {
  const count = entryCount();
  if (count === 0) {
    renderSubsEmpty("没有可编辑的字幕");
    return;
  }
  virtualList.reset(count);
}

function rowIndex(row) {
  const idx = Number(row?.dataset?.index);
  return Number.isInteger(idx) ? idx : -1;
}

function applyRowHighlights(row, idx) {
  if (!row?.classList) return;
  row.classList.toggle("is-active", idx === activePlayIndex);
  row.classList.toggle("is-looping", idx === activeLoopIndex);
  row.classList.toggle("is-search-match", searchMatchSet.has(idx));
  row.classList.toggle("is-search-current", idx === currentSearchIndex);
}

function refreshMountedHighlights() {
  if (!virtualList) return;
  for (const [idx, row] of virtualList.getMountedRows()) {
    applyRowHighlights(row, idx);
  }
}

function syncRowIndex(row, newIdx) {
  if (!row) return;
  row.dataset.index = String(newIdx);
  const numEl = row.querySelector?.(".subrow__num");
  if (numEl) numEl.textContent = String(newIdx + 1);
  const startInput = row.querySelector?.('[data-field="start"]');
  const endInput = row.querySelector?.('[data-field="end"]');
  startInput?.setAttribute?.("aria-label", `第 ${newIdx + 1} 条字幕开始时间`);
  endInput?.setAttribute?.("aria-label", `第 ${newIdx + 1} 条字幕结束时间`);
  applyRowHighlights(row, newIdx);
}

function isTimingInputEdited(input) {
  if (!input) return false;
  if (input.dataset?.edited === "1") return true;
  if (input.dataset?.initialValue !== undefined && input.value !== input.dataset.initialValue) {
    return true;
  }
  return false;
}

function commitTimingInputs(row, index) {
  const startInput = row?.querySelector?.('[data-field="start"]');
  const endInput = row?.querySelector?.('[data-field="end"]');
  if (!startInput || !endInput) return false;

  const startEdited = isTimingInputEdited(startInput);
  const endEdited = isTimingInputEdited(endInput);
  if (!startEdited && !endEdited) return false;

  const start = parseTime(startInput.value);
  const end = parseTime(endInput.value);
  if (!(Number.isFinite(start) && start >= 0 && Number.isFinite(end) && end > start)) {
    return false;
  }

  let changed = false;
  editableLocales().forEach((locale) => {
    const entry = entryAt(locale, index);
    if (!entry) return;
    let nextStart = startEdited ? start : entry.start;
    let nextEnd = endEdited ? end : entry.end;
    if (startEdited && !endEdited && nextEnd <= nextStart) {
      nextEnd = end;
    } else if (endEdited && !startEdited && nextStart >= nextEnd) {
      nextStart = start;
    }
    if (entry.start !== nextStart || entry.end !== nextEnd) {
      entriesFor(locale)[index] = { ...entry, start: nextStart, end: nextEnd };
      changed = true;
    }
  });

  if (startEdited && startInput.dataset) {
    startInput.dataset.edited = "0";
    startInput.dataset.initialValue = startInput.value;
  }
  if (endEdited && endInput.dataset) {
    endInput.dataset.edited = "0";
    endInput.dataset.initialValue = endInput.value;
  }

  if (changed) {
    markDirty(`${index}:timing`);
    playerCtrl?.syncEntries();
  }
  return changed;
}

function commitRowInputs(row, index) {
  if (!row || !currentDoc || index < 0) return;
  const textareas = row.querySelectorAll?.(".subrow__text") || [];
  textareas.forEach((textArea) => {
    const locale = textArea.dataset?.locale;
    const entry = locale ? entryAt(locale, index) : null;
    if (entry && textArea.value !== entry.text) {
      entriesFor(locale)[index] = { ...entry, text: textArea.value };
      markDirty(`${index}:${locale}:text`);
      playerCtrl?.syncEntries();
    }
  });
  commitTimingInputs(row, index);
}

function commitAllMountedInputs() {
  if (!virtualList) return;
  for (const [idx, row] of virtualList.getMountedRows()) {
    commitRowInputs(row, idx);
  }
}

function buildRow(i, { forceHours = false } = {}) {
  const original = entryAt("original", i);
  const translated = entryAt("translated", i);
  const timing = translated || original;
  if (!timing) return el("div");

  const initialStart = fmtTime(timing.start, { forceHours });
  const initialEnd = fmtTime(timing.end, { forceHours });

  const row = el("div", "subrow");
  row.dataset.index = String(i);
  row.innerHTML = `
    <div class="subrow__head">
      <button class="subrow__num num" type="button" data-player-action="play" title="点击定位并试听第 ${i + 1} 条" aria-label="试听第 ${i + 1} 条字幕">${i + 1}</button>
      <div class="subrow__times">
        <input class="subrow__time num" data-field="start" type="text" inputmode="decimal" value="${initialStart}" aria-label="第 ${i + 1} 条字幕开始时间" />
        <span class="subrow__arrow" aria-hidden="true">→</span>
        <input class="subrow__time num" data-field="end" type="text" inputmode="decimal" value="${initialEnd}" aria-label="第 ${i + 1} 条字幕结束时间" />
      </div>
      <div class="subrow__ops">
        <button class="iconbtn" type="button" data-player-action="loop" title="单句循环试听" aria-label="单句循环试听第 ${i + 1} 条"><i class="ph ph-repeat"></i></button>
        <button class="iconbtn" type="button" data-op="merge-next" title="与下一条合并" aria-label="将第 ${i + 1} 条字幕与下一条合并"><i class="ph ph-arrows-in-line-vertical"></i></button>
        <details class="subrow__split" name="editor-split">
          <summary class="iconbtn" title="拆分" aria-label="拆分"><i class="ph ph-scissors"></i></summary>
          <div class="subrow__menu">
            <button type="button" data-op="split">从中间拆分</button>
            <button type="button" data-op="split-playhead">按播放头拆分</button>
            <button type="button" data-op="split-caret">按光标拆分</button>
          </div>
        </details>
        <button class="iconbtn iconbtn--danger" type="button" data-op="delete" title="删除该条" aria-label="删除第 ${i + 1} 条字幕"><i class="ph ph-trash"></i></button>
      </div>
    </div>
    <div class="subrow__languages">
      ${languageField("original", "原文", i, !original)}
      ${languageField("translated", "译文", i, !translated)}
    </div>`;

  const startInput = row.querySelector('[data-field="start"]');
  const endInput = row.querySelector('[data-field="end"]');
  if (startInput?.dataset) {
    startInput.dataset.initialValue = initialStart;
    startInput.dataset.edited = "0";
  }
  if (endInput?.dataset) {
    endInput.dataset.initialValue = initialEnd;
    endInput.dataset.edited = "0";
  }
  const originalText = row.querySelector('[data-locale="original"]');
  const translatedText = row.querySelector('[data-locale="translated"]');
  if (originalText) originalText.value = original?.text || "";
  if (translatedText) translatedText.value = translated?.text || "";

  row.querySelectorAll(".subrow__text").forEach((textArea) => {
    resizeTextarea(textArea);
    const locale = textArea.dataset.locale;
    const rememberCaret = () => {
      caret = { index: rowIndex(row), locale, offset: textArea.selectionStart };
    };
    const updateText = event => {
      resizeTextarea(textArea);
      if (event?.isComposing || textArea._isComposing) return;
      rememberCaret();
      const idx = rowIndex(row);
      const entry = entryAt(locale, idx);
      if (!entry || entry.text === textArea.value) return;
      entriesFor(locale)[idx] = { ...entry, text: textArea.value };
      markDirty(`${idx}:${locale}:text`);
      playerCtrl?.syncEntries();
    };
    for (const event of ["keyup", "mouseup", "select", "focus"]) {
      textArea.addEventListener(event, rememberCaret);
    }
    textArea.addEventListener("blur", history.breakCoalescing);
    textArea.addEventListener("compositionstart", () => {
      textArea._isComposing = true;
    });
    textArea.addEventListener("compositionend", () => {
      textArea._isComposing = false;
      updateText();
    });
    textArea.addEventListener("input", updateText);
  });

  startInput.addEventListener("blur", history.breakCoalescing);
  endInput.addEventListener("blur", history.breakCoalescing);
  const updateTiming = () => {
    const idx = rowIndex(row);
    if (idx < 0) return;
    commitTimingInputs(row, idx);
    if (startInput.classList.contains("is-invalid") || endInput.classList.contains("is-invalid")) {
      validateRow(row);
    }
  };

  startInput.addEventListener("input", () => {
    if (startInput.dataset) startInput.dataset.edited = "1";
  });
  endInput.addEventListener("input", () => {
    if (endInput.dataset) endInput.dataset.edited = "1";
  });
  startInput.addEventListener("change", () => {
    if (startInput.dataset) startInput.dataset.edited = "1";
    if (!validateRow(row)) return;
    updateTiming();
  });
  endInput.addEventListener("change", () => {
    if (endInput.dataset) endInput.dataset.edited = "1";
    if (!validateRow(row)) return;
    updateTiming();
  });

  const menu = row.querySelector(".subrow__split");
  menu?.addEventListener("mousedown", event => {
    // Let time fields blur so their pending change is committed before splitting.
    if (document.activeElement?.tagName !== "INPUT") event.preventDefault();
  });
  menu?.addEventListener("keydown", event => {
    if (event.key === "Escape" && menu.open) {
      event.stopPropagation();
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  });
  row.querySelectorAll("[data-op]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (menu) menu.open = false;
      handleOp(btn.dataset.op, rowIndex(row));
    });
  });

  row.querySelector('[data-player-action="play"]')?.addEventListener("click", () => {
    const idx = rowIndex(row);
    if (idx >= 0) playerCtrl?.seekToIndex(idx, { autoplay: true });
  });
  row.querySelector('[data-player-action="loop"]')?.addEventListener("click", () => {
    const idx = rowIndex(row);
    if (idx >= 0) playerCtrl?.toggleLoop(idx);
  });

  applyRowHighlights(row, i);
  return row;
}

function languageField(locale, label, index, missing) {
  const disabled = missing ? " disabled" : "";
  const hint = missing ? `没有${label}字幕` : `编辑第 ${index + 1} 条${label}`;
  return `
    <label class="subrow__field subrow__field--${locale}">
      <span class="subrow__fieldlabel">${label}</span>
      <textarea class="subrow__text" data-locale="${locale}" rows="2" placeholder="${hint}" aria-label="${hint}" spellcheck="false"${disabled}></textarea>
    </label>`;
}

function resizeTextarea(textArea) {
  if (!textArea?.style) return;
  const sh = Number(textArea.scrollHeight);
  if (sh > 0) {
    textArea.style.height = "auto";
    textArea.style.height = `${textArea.scrollHeight}px`;
  }
}

export function validateRow(row) {
  const startInput = row.querySelector('[data-field="start"]');
  const endInput = row.querySelector('[data-field="end"]');
  const start = parseTime(startInput.value);
  const end = parseTime(endInput.value);
  const startOk = Number.isFinite(start) && start >= 0;
  const endOk = Number.isFinite(end) && end >= 0;
  const orderOk = startOk && endOk && end > start;
  startInput.classList.toggle("is-invalid", !startOk);
  endInput.classList.toggle("is-invalid", !endOk || !orderOk);
  return startOk && endOk && orderOk;
}

function closeSplitMenu(event) {
  const menu = subsEl?.querySelector?.(".subrow__split[open]");
  if (menu && !menu.contains(event.target)) menu.open = false;
}

function handleOp(op, idx) {
  const total = entryCount();
  if (idx < 0 || idx >= total) return;
  if (op === "delete") {
    editableLocales().forEach((locale) => entriesFor(locale).splice(idx, 1));
    markDirty();
    const nextTotal = entryCount();
    if (nextTotal === 0) {
      renderSubsEmpty("没有可编辑的字幕");
    } else {
      virtualList.applyDelete(idx, nextTotal);
    }
    updateSubHeaderSummary();
    playerCtrl?.syncEntries();
    searchCtrl?.refresh({ preserveCursor: true, navigate: false });
    return;
  }
  if (op === "merge-next") {
    if (idx >= total - 1) {
      toast("已经是最后一条，无法与下一条合并", "ph-info");
      return;
    }
    editableLocales().forEach((locale) => {
      const list = entriesFor(locale);
      const a = list[idx];
      const b = list[idx + 1];
      if (!a || !b) return;
      list.splice(idx, 2, {
        ...a,
        end: b.end,
        text: [a.text, b.text].filter(Boolean).join("\n"),
      });
    });
    markDirty();
    virtualList.applyMergeNext(idx, entryCount());
    updateSubHeaderSummary();
    playerCtrl?.syncEntries();
    searchCtrl?.refresh({ preserveCursor: true, navigate: false });
    return;
  }
  if (op.startsWith("split")) {
    const plan = planSplit({
      doc: currentDoc, locales: editableLocales(), index: idx,
      mode: op === "split" ? "middle" : op.slice("split-".length),
      playhead: playerCtrl?.getCurrentTime(),
      caret: caret?.index === idx ? caret : null,
    });
    if (!plan.ok) {
      toast(plan.reason, "ph-info");
      return;
    }
    const nextId = "sub_" + Math.random().toString(36).slice(2, 10);
    for (const [locale, [left, right]] of Object.entries(plan.parts)) {
      const list = entriesFor(locale);
      const entry = list[idx];
      list.splice(idx, 1,
        { ...entry, end: plan.cutTime, text: left },
        { ...entry, id: nextId, start: plan.cutTime, text: right });
    }
    if (plan.singleChar) toast("仅有一个字符，右侧字幕为空", "ph-info");
    markDirty();
    virtualList.applySplit(idx, entryCount());
    updateSubHeaderSummary();
    playerCtrl?.syncEntries();
    searchCtrl?.refresh({ preserveCursor: true, navigate: false });
    return;
  }
}

function onAdd() {
  if (!currentDoc) return;
  const last = entryAt("translated", entryCount() - 1) || entryAt("original", entryCount() - 1);
  const start = last ? round2(last.end) : 0;
  const end = round2(start + 2);
  const id = "sub_" + Math.random().toString(36).slice(2, 10);
  editableLocales().forEach((locale) => {
    const list = entriesFor(locale);
    list.push({ id, index: list.length + 1, start, end, text: "" });
  });
  markDirty();
  virtualList.applyAdd(entryCount());
  updateSubHeaderSummary();
  playerCtrl?.syncEntries();
  searchCtrl?.refresh({ preserveCursor: true, navigate: false });
}

/* ---------- 工具：dirty / 保存 / 烧录 ---------- */

export function normalizeBurnMode(mode, fallback = "hard") {
  if (mode === "hard" || mode === "soft") return mode;
  return fallback === "soft" ? "soft" : "hard";
}

export function buildReburnConfirmMessage({ dirty: isDirty = false, mode = "hard", hardBurnSupported: canHardBurn = null } = {}) {
  const normalizedMode = normalizeBurnMode(mode);
  const modeLabel = translate(normalizedMode === "soft" ? "软字幕" : "硬字幕");
  const base = isDirty
    ? `检测到未保存的字幕修改，是否先保存覆盖当前字幕再以${modeLabel}重新烧录？`
    : `将基于当前 translated.srt 以${modeLabel}重新烧录并生成成品视频。确定继续？`;
  if (normalizedMode === "hard" && canHardBurn === false) {
    return translate(base) + "\n" + translate("提示：当前环境 FFmpeg 未检测到 libass（subtitles 滤镜），硬字幕烧录可能失败，建议切换为软字幕。");
  }
  return base;
}

function defaultTaskBurnMode(taskId = currentTaskId, doc = currentDoc) {
  const task = state.tasks.find((x) => x.id === taskId);
  return normalizeBurnMode(doc?.burn ?? task?.burn, "hard");
}

function isEditableTask(taskId) {
  return state.tasks.some(
    (t) => t.id === taskId && t.status === "SUCCESS" && t.needSubtitle !== false,
  );
}

function isActiveDocument(taskId, doc, expectedLoadSeq) {
  return currentTaskId === taskId && currentDoc === doc && loadSeq === expectedLoadSeq;
}

function syncActionControls() {
  const isSaving = Boolean(currentTaskId && savingTaskIds.has(currentTaskId));
  const isReburning = Boolean(currentTaskId && reburningTaskIds.has(currentTaskId));
  if (undoBtn) undoBtn.disabled = isSaving || isReburning || !history.canUndo();
  if (redoBtn) redoBtn.disabled = isSaving || isReburning || !history.canRedo();
  if (saveBtn) saveBtn.disabled = isSaving || isReburning;
  stylePanel?.setMode(selectedBurnMode || defaultTaskBurnMode(), isReburning || isSaving);
  if (reburnBtn) reburnBtn.disabled = isSaving || isReburning || !!stylePanel?.blocked;
  if (burnModeSelect) burnModeSelect.disabled = isReburning;
  if (styleSelect && !stylePanel) styleSelect.disabled = isReburning || selectedBurnMode === "soft";
}

function updateBurnModeControlHint() {
  if (!burnModeSelect) return;
  const options = burnModeSelect.options
    ? Array.from(burnModeSelect.options)
    : (burnModeSelect.children || []);
  const hardOption = options.find((opt) => opt.value === "hard");
  if (hardBurnSupported === false) {
    if (hardOption) hardOption.textContent = "硬字幕（缺少 libass）";
    burnModeSelect.title = "当前环境 FFmpeg 未检测到 libass，硬字幕烧录可能失败，建议切换为软字幕";
  } else {
    if (hardOption) hardOption.textContent = "硬字幕";
    burnModeSelect.title = "选择本次重新烧录使用的字幕模式";
  }
}

function syncBurnModeControl() {
  if (!burnModeSelect) return;
  const mode = normalizeBurnMode(selectedBurnMode, defaultTaskBurnMode());
  selectedBurnMode = mode;
  burnModeSelect.value = mode;
  updateBurnModeControlHint();
}

async function refreshHardBurnCapability() {
  if (typeof hardBurnSupported === "boolean") return hardBurnSupported;
  if (readinessPromise) return readinessPromise;
  if (typeof Api?.getRuntimeReadiness !== "function") return null;
  const seq = initSeq;
  const pending = Promise.resolve()
    .then(() => Api.getRuntimeReadiness())
    .then((readiness) => {
      if (seq !== initSeq) return null;
      const cap = readiness?.capabilities?.hard_burn;
      if (typeof cap === "boolean") {
        hardBurnSupported = cap;
        updateBurnModeControlHint();
      }
      return hardBurnSupported;
    })
    .catch(() => null)
    .finally(() => {
      if (readinessPromise === pending) {
        readinessPromise = null;
      }
    });
  readinessPromise = pending;
  return pending;
}

function validateUnmountedEntries(doc = currentDoc) {
  if (!doc) return -1;
  const locales = editableLocalesFor(doc);
  const total = Math.max(...locales.map((locale) => (doc[locale] || []).length), 0);
  for (let i = 0; i < total; i += 1) {
    if (doc === currentDoc && virtualList?.getMountedRow(i)) continue;
    for (const locale of locales) {
      const entry = (doc[locale] || [])[i] || null;
      if (!entry) continue;
      if (!Number.isFinite(entry.start) || entry.start < 0 || !Number.isFinite(entry.end) || entry.end <= entry.start) {
        return i;
      }
    }
  }
  return -1;
}

function validateAllRows(errorMessage, doc = currentDoc) {
  if (doc === currentDoc) {
    const rows = subsEl?.querySelectorAll(".subrow") || [];
    for (const r of rows) {
      if (!validateRow(r)) {
        toast(errorMessage, "ph-warning-circle");
        return false;
      }
    }
  }
  const invalidIdx = validateUnmountedEntries(doc);
  if (invalidIdx >= 0) {
    if (doc === currentDoc) {
      const row = virtualList?.scrollToIndex(invalidIdx, { block: "center" });
      if (row) validateRow(row);
    }
    toast(errorMessage, "ph-warning-circle");
    return false;
  }
  return true;
}

function resetHistory() {
  caret = null;
  history.reset(currentDoc);
  clearDirty();
  syncActionControls();
}

function handleHistoryKey(event) {
  if (event.target?.closest?.("#stylePanel")) return;
  if (state.view !== "editor" || event.altKey || !(event.metaKey || event.ctrlKey)) return;
  if (event.isComposing || event.keyCode === 229) return;
  for (const target of [event.target, document.activeElement]) {
    if (target?._isComposing || ["editorSearchInput", "editorSearchReplace", "editorVersion"].includes(target?.id)) return;
  }
  const key = event.key?.toLowerCase();
  const redo = (key === "z" && event.shiftKey) || (key === "y" && event.ctrlKey && !event.shiftKey);
  if (!redo && key !== "z") return;
  event.preventDefault();
  restoreHistory(redo ? "redo" : "undo");
}

function restoreHistory(direction) {
  if (!currentDoc || document.activeElement?._isComposing
    || savingTaskIds.has(currentTaskId) || reburningTaskIds.has(currentTaskId)) return;
  commitAllMountedInputs();
  const target = history[direction]();
  if (!target) return;
  const changed = firstChangedRow(currentDoc, target);
  caret = null;
  Object.assign(currentDoc, target);
  renderSubs();
  updateSubHeaderSummary();
  playerCtrl?.syncEntries();
  searchCtrl?.refresh({ preserveCursor: true, navigate: false });
  syncDirty();

  // If the last row disappeared, show its nearest surviving neighbour.
  const index = Math.min(changed, entryCount() - 1);
  if (index < 0) return;
  const row = virtualList.scrollToIndex(index, { block: "center" });
  if (row) {
    row.classList.add("is-history-change");
    setTimeout(() => row.classList.remove("is-history-change"), 1200);
  }
}

function markDirty(coalesceKey = null) {
  playerCtrl?.syncEntries();
  if (!coalesceKey) {
    caret = null;
    history.breakCoalescing();
  }
  if (history.recordChange(currentDoc, { coalesceKey })) syncDirty();
}

function syncDirty() {
  syncActionControls();
  if (history.isSaved(currentDoc)) return clearDirty();
  dirty = true;
  saveBtn?.classList.add("btn--accent");
  saveBtn?.classList.remove("btn--ghost");
  setEditorDirty(true);
}

function clearDirty() {
  dirty = !!stylePanel?.dirty();
  saveBtn?.classList.remove("btn--accent");
  saveBtn?.classList.add("btn--ghost");
  setEditorDirty(dirty);
}

async function saveDocument({
  taskId,
  doc,
  overwrite = false,
  loadedVersion = null,
  expectedLoadSeq = loadSeq,
  validate = true,
  allowDuringReburn = false,
}) {
  if (!doc || !taskId) return false;
  if (savingTaskIds.has(taskId)) return false;
  if (!allowDuringReburn && reburningTaskIds.has(taskId)) return false;
  const locales = editableLocalesFor(doc);
  if (locales.length === 0) return false;
  // 提交前再做一次全表校验（先校验已挂载行，再兜底未挂载数据）
  if (validate && !validateAllRows("存在非法时间，请修正后再保存", doc)) return false;
  const version = overwrite ? null : ((versionInput?.value || "").trim() || null);
  history.breakCoalescing();
  const submitted = snapshot(doc);
  const documents = locales.map((locale) => ({
    locale,
    entries: (doc[locale] || []).map((entry, i) => ({
      id: entry.id,
      index: i + 1,
      start: round2(entry.start),
      end: round2(entry.end),
      text: entry.text || "",
    })),
  }));

  const opInitSeq = initSeq;
  savingTaskIds.add(taskId);
  syncActionControls();
  try {
    const res = await Api.saveSubtitlesBatch(taskId, { version, documents });
    if (opInitSeq !== initSeq) return false;
    const count = Number.isFinite(res?.count)
      ? res.count
      : (res?.items || []).reduce((sum, item) => sum + item.count, 0);
    const isSameDoc = isActiveDocument(taskId, doc, expectedLoadSeq);
    if (isSameDoc) {
      if (version || loadedVersion !== null) {
        caret = null;
        history.reset(submitted);
        history.recordChange(doc);
      } else {
        history.markSaved(submitted);
      }
      syncDirty();
    }
    if (version) {
      doc.versions = Array.from(
        new Set([...(doc.versions || []), version]),
      ).sort();
      if (isSameDoc) {
        renderVersionOptions(doc.versions, currentVersion);
      }
      toast(`已保存原文和译文版本 ${version}（共 ${count} 条）`, "ph-floppy-disk");
    } else if (loadedVersion !== null) {
      doc.currentVersion = null;
      if (isSameDoc) {
        currentVersion = null;
        renderMain();
      }
      toast(`已将历史版本 ${loadedVersion} 恢复并覆盖保存为主字幕（共 ${count} 条）`, "ph-floppy-disk");
    } else {
      toast(`已保存原文和译文（共 ${count} 条）`, "ph-floppy-disk");
    }
    return true;
  } catch (e) {
    if (opInitSeq === initSeq) {
      toast(e.message || "保存失败", "ph-warning-circle");
    }
    return false;
  } finally {
    if (opInitSeq === initSeq) {
      savingTaskIds.delete(taskId);
      syncActionControls();
    }
  }
}

export async function onSave({ overwrite = false } = {}) {
  if (!currentDoc || !currentTaskId) return false;
  commitAllMountedInputs();
  return saveDocument({
    taskId: currentTaskId,
    doc: currentDoc,
    overwrite,
    loadedVersion: currentVersion,
    expectedLoadSeq: loadSeq,
    validate: true,
  });
}

export async function onReburn() {
  const opInitSeq = initSeq;
  const targetTaskId = currentTaskId;
  const targetDoc = currentDoc;
  const targetLoadSeq = loadSeq;
  if (!targetTaskId || !targetDoc) return;
  if (savingTaskIds.has(targetTaskId) || reburningTaskIds.has(targetTaskId)) return;
  commitAllMountedInputs();
  if (!validateAllRows("存在非法时间，请修正后再重新烧录", targetDoc)) return;

  const mode = normalizeBurnMode(
    burnModeSelect?.value ?? selectedBurnMode,
    defaultTaskBurnMode(targetTaskId, targetDoc),
  );

  const panel = mode === "hard" ? stylePanel : null;
  if (stylePanel?.blocked) return;
  reburningTaskIds.add(targetTaskId);
  syncActionControls();
  try {
    if (mode === "hard" && hardBurnSupported === null) {
      await refreshHardBurnCapability();
      if (opInitSeq !== initSeq || !isActiveDocument(targetTaskId, targetDoc, targetLoadSeq)) return;
      commitAllMountedInputs();
      if (!validateAllRows("存在非法时间，请修正后再重新烧录", targetDoc)) return;
    }

    const shouldSave = !history.isSaved(targetDoc);
    const targetVersion = currentVersion;
    const selectedStyle = (styleSelect?.value || "").trim();
    const confirmMsg = buildReburnConfirmMessage({
      dirty: shouldSave,
      mode,
      hardBurnSupported,
    });
    const styleMessage = panel ? "\n" + translate("保存并使用样式：⟦1⟧").replace("⟦1⟧", translate(panel.label)) : "";
    if (!confirm(translate(confirmMsg) + styleMessage)) return;
    if (opInitSeq !== initSeq || !isActiveDocument(targetTaskId, targetDoc, targetLoadSeq)) return;

    if (shouldSave) {
      const saved = await saveDocument({
        taskId: targetTaskId,
        doc: targetDoc,
        overwrite: true,
        loadedVersion: targetVersion,
        expectedLoadSeq: targetLoadSeq,
        validate: false,
        allowDuringReburn: true,
      });
      if (!saved) return;
    }

    if (opInitSeq !== initSeq || !isEditableTask(targetTaskId)) return;
    const payload = { mode };
    if (panel) {
      if (!isActiveDocument(targetTaskId, targetDoc, targetLoadSeq)) return;
      try { payload.expectedStyleRevision = await panel.save(); }
      catch (e) {
        if (panel === stylePanel) {
          if (shouldSave) toast("字幕已保存，样式保存失败，未重烧。");
          else toast(e.status === 409 ? "样式已更改，请重新加载" : "样式保存失败");
        }
        return;
      }
      if (panel !== stylePanel || !isActiveDocument(targetTaskId, targetDoc, targetLoadSeq)
          || !history.isSaved(targetDoc) || panel.dirty()) return;
    } else if (mode === "hard" && selectedStyle) {
      payload.subtitleStyle = selectedStyle;
    }
    const res = await Api.reburnSubtitles(targetTaskId, payload);
    if (opInitSeq === initSeq && isActiveDocument(targetTaskId, targetDoc, targetLoadSeq)) {
      stylePanel?.published(payload.expectedStyleRevision ?? null);
      targetDoc.burn = mode;
      if (playerCtrl?.getState().videoKind === "video") {
        void playerCtrl.loadTask(state.tasks.find(t => t.id === targetTaskId));
      }
    }
    if (opInitSeq === initSeq) {
      toast(`已重新烧录 ${res.outputPath}（${res.mode}）`, "ph-fire");
    }
  } catch (e) {
    if (opInitSeq === initSeq) {
      const reason = typeof e.detail === "string" ? translate(e.detail) : "";
      const message = panel ? translate("重烧失败，已保留样式和旧成片。") + reason : e.message || "重新烧录失败";
      toast(message, "ph-warning-circle");
    }
  } finally {
    if (opInitSeq === initSeq) {
      reburningTaskIds.delete(targetTaskId);
      syncActionControls();
    }
  }
}

/* ---------- 工具：时间格式 ---------- */

export function fmtTime(sec, { forceHours = false } = {}) {
  if (!Number.isFinite(sec)) return forceHours ? "00:00:00.000" : "00:00.000";
  const totalMs = Math.round(Math.max(0, sec) * 1000);
  const hours = Math.floor(totalMs / 3_600_000);
  const minutes = Math.floor((totalMs % 3_600_000) / 60_000);
  const secs = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  if (forceHours || hours > 0) {
    return `${pad2(hours)}:${pad2(minutes)}:${pad2(secs)}.${pad3(ms)}`;
  }
  return `${pad2(minutes)}:${pad2(secs)}.${pad3(ms)}`;
}

export function parseTime(str) {
  // 接受 SS(.mmm) / MM:SS(.mmm) / HH:MM:SS(.mmm)，兼容 . 与 , 作为毫秒分隔符
  const t = String(str ?? "").trim();
  if (!t) return NaN;

  if (/^\d+(?:[.,]\d+)?$/.test(t)) {
    const sec = Number(t.replace(",", "."));
    return Number.isFinite(sec) && sec >= 0 ? sec : NaN;
  }

  const mmss = t.match(/^(\d+):(\d+(?:[.,]\d+)?)$/);
  if (mmss) {
    const minutes = Number(mmss[1]);
    const seconds = Number(mmss[2].replace(",", "."));
    if (!Number.isFinite(minutes) || !Number.isFinite(seconds) || seconds >= 60) {
      return NaN;
    }
    return minutes * 60 + seconds;
  }

  const hhmmss = t.match(/^(\d+):(\d+):(\d+(?:[.,]\d+)?)$/);
  if (hhmmss) {
    const hours = Number(hhmmss[1]);
    const minutes = Number(hhmmss[2]);
    const seconds = Number(hhmmss[3].replace(",", "."));
    if (
      !Number.isFinite(hours) ||
      !Number.isFinite(minutes) ||
      !Number.isFinite(seconds) ||
      minutes >= 60 ||
      seconds >= 60
    ) {
      return NaN;
    }
    return hours * 3600 + minutes * 60 + seconds;
  }

  return NaN;
}

function pad2(n) { return String(n).padStart(2, "0"); }
function pad3(n) { return String(n).padStart(3, "0"); }
function round2(n) { return Math.round(n * 1000) / 1000; }
