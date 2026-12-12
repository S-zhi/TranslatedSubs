/* 字幕编辑：左侧任务选择 + 原文/译文双轨对照编辑。
 * 数据走 Api.getSubtitles / saveSubtitles / reburnSubtitles。
 */

import { LANG_LABEL } from "./constants.js";
import { $, el, escapeHtml } from "./utils.js";
import { state, subscribe } from "./store.js";
import { Api } from "./api.js";
import { toast } from "./toast.js";
import { translate } from "./i18n.js";

let listEl, hintEl, titleEl, subEl, actionsEl, versionSelect, versionInput;
let subsEl;
let addBtn, saveBtn, reburnBtn;
let railEl, railToggle;

const EDITOR_RAIL_COLLAPSED_KEY = "subtrans_editor_rail_collapsed_v1";

let currentTaskId = null;
let currentDoc = null;        // { taskId, title, burn, hasOriginal, hasTranslated, original, translated, currentVersion, versions }
let currentVersion = null;
let loadSeq = 0;
let dirty = false;

export function initEditor() {
  listEl = $("#editorList");
  hintEl = $("#editorHint");
  railEl = document.querySelector(".editor__rail");
  railToggle = $("#editorRailToggle");
  titleEl = $("#editorTitle");
  subEl = $("#editorSub");
  actionsEl = $("#editorActions");
  versionSelect = $("#editorVersionSelect");
  versionInput = $("#editorVersion");
  subsEl = $("#editorSubs");
  addBtn = $("#editorAdd");
  saveBtn = $("#editorSave");
  reburnBtn = $("#editorReburn");
  addBtn.addEventListener("click", () => onAdd());
  saveBtn.addEventListener("click", () => onSave());
  reburnBtn.addEventListener("click", () => onReburn());
  versionSelect?.addEventListener("change", () => onVersionChange());
  railToggle.addEventListener("click", toggleRail);
  setRailCollapsed(readRailCollapsed());

  subscribe(renderIfActive);
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.removeEventListener?.("localechange", onLocaleChange);
    document.addEventListener("localechange", onLocaleChange);
  }
  renderIfActive();
}

function onLocaleChange() {
  if (railEl && railToggle) {
    const editor = railEl.closest(".editor");
    const collapsed = editor ? editor.classList.contains("is-rail-collapsed") : readRailCollapsed();
    setRailCollapsed(collapsed);
  }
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
  const label = translate(collapsed ? "展开任务面板" : "收起任务面板");
  railToggle.title = label;
  railToggle.querySelector("i").className = `ph ${collapsed ? "ph-caret-right" : "ph-caret-left"}`;
  railToggle.querySelector(".sr-only").textContent = label;
}

function toggleRail() {
  const collapsed = !railEl.closest(".editor").classList.contains("is-rail-collapsed");
  setRailCollapsed(collapsed);
  try { window.localStorage.setItem(EDITOR_RAIL_COLLAPSED_KEY, collapsed ? "1" : "0"); } catch (_) {}
}

function renderIfActive() {
  if (state.view !== "editor") return;
  renderList();
  if (currentTaskId) {
    // 任务可能已被删/重试：始终以 state 为准同步一次
    const t = state.tasks.find((x) => x.id === currentTaskId);
    if (t) {
      titleEl.textContent = t.title || translate("字幕编辑");
    }
  }
  syncDocumentTitle();
}

/* ---------- 左侧任务列 ---------- */

function renderList() {
  const candidates = state.tasks.filter((t) => t.status === "SUCCESS" && t.needSubtitle !== false);
  listEl.replaceChildren();
  if (candidates.length === 0) {
    hintEl.textContent = translate("完成一个需要字幕的任务后会自动出现在这里");
    const e = el("div", "state");
    e.innerHTML = `
      <div class="state__icon"><i class="ph ph-text-aa" aria-hidden="true"></i></div>
      <div class="state__title">${escapeHtml(translate("还没有可编辑的任务"))}</div>
      <div class="state__desc">${escapeHtml(translate("先在「任务」里跑一次完整流水线，生成 original.srt / translated.srt 后再回来。"))}</div>`;
    listEl.append(e);
    actionsEl.hidden = true;
    if (titleEl) titleEl.textContent = translate("字幕编辑");
    if (subEl) subEl.textContent = translate("左侧选任务，逐条对照编辑原文和译文");
    renderSubsEmpty("未选择任务");
    return;
  }
  hintEl.textContent = translate(`共 ${candidates.length} 个可编辑任务`);

  // 如果当前选中的任务已经不在列表里，重置
  if (currentTaskId && !candidates.some((t) => t.id === currentTaskId)) {
    currentTaskId = null;
    currentDoc = null;
    currentVersion = null;
    renderVersionOptions([], null);
  }
  if (!currentTaskId) {
    currentTaskId = candidates[0].id;
    currentVersion = null;
  }

  for (const t of candidates) {
    const item = el("button", "editem" + (t.id === currentTaskId ? " is-active" : ""));
    item.type = "button";
    item.dataset.id = t.id;
    const targetLangText = translate(LANG_LABEL[t.targetLang] || t.targetLang || "");
    const burnText = translate(t.burn === "hard" ? "硬字幕" : "软字幕（可开关）");
    item.innerHTML = `
      <span class="editem__thumb" aria-hidden="true"><i class="ph ph-text-aa"></i></span>
      <span class="editem__body">
        <span class="editem__title">${escapeHtml(t.title || translate("成品视频"))}</span>
        <span class="editem__meta">${escapeHtml(targetLangText)} · ${escapeHtml(burnText)}</span>
      </span>`;
    item.addEventListener("click", () => selectTask(t.id));
    listEl.append(item);
  }

  // 只在选中变化时拉数据。
  ensureLoaded();
}

function selectTask(id) {
  if (id === currentTaskId) return;
  if (dirty && !confirm(translate("当前修改尚未保存，切换任务会丢失。确定继续？"))) return;
  currentTaskId = id;
  currentVersion = null;
  clearDirty();
  currentDoc = null; // 强制重拉
  versionInput.value = "";
  renderVersionOptions([], null);
  renderList();
}

/* ---------- 数据加载 ---------- */

function renderVersionOptions(versions = [], activeVersion = null) {
  if (!versionSelect) return;
  versionSelect.replaceChildren();
  const mainOption = document.createElement("option");
  mainOption.value = "";
  mainOption.textContent = translate("当前主字幕");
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
    renderMain();
  } catch (e) {
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    toast(e.message || translate("加载字幕失败"), "ph-warning-circle");
    renderSubsEmpty(e.message || translate("无法加载字幕"));
  }
}

async function onVersionChange() {
  if (!currentTaskId || !versionSelect) return;
  const prevVersion = currentVersion;
  const nextVersion = (versionSelect.value || "").trim() || null;
  if (nextVersion === prevVersion) return;
  if (dirty && !confirm(translate("当前修改尚未保存，切换版本会丢失。确定继续？"))) {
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
    clearDirty();
    versionInput.value = "";
    renderMain();
  } catch (e) {
    if (seq !== loadSeq || taskId !== currentTaskId) return;
    versionSelect.value = prevVersion || "";
    toast(e.message || translate("加载字幕版本失败"), "ph-warning-circle");
  } finally {
    if (versionSelect) versionSelect.disabled = false;
  }
}

function renderMain() {
  if (!currentDoc) return;
  const t = state.tasks.find((x) => x.id === currentTaskId);
  titleEl.textContent = t ? (t.title || translate("字幕编辑")) : translate("字幕编辑");
  const burn = t ? translate(t.burn === "hard" ? "硬字幕" : "软字幕（可开关）") : "";
  subEl.textContent = currentVersion
    ? translate(`当前查看历史版本：${currentVersion} · 清空版本号保存可恢复覆盖主字幕 · 共 ${entryCount()} 条`)
    : translate(`烧录方式：${burn} · 原文与译文对照编辑 · 共 ${entryCount()} 条`);
  renderVersionOptions(currentDoc.versions || [], currentVersion);
  actionsEl.hidden = false;
  renderSubs();
}

/* ---------- 字幕条目 ---------- */

function editableLocales() {
  if (!currentDoc) return [];
  return ["original", "translated"].filter((locale) => {
    const available = locale === "original" ? currentDoc.hasOriginal : currentDoc.hasTranslated;
    return available || entriesFor(locale).length > 0;
  });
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

function renderSubsEmpty(msg) {
  subsEl.replaceChildren();
  const e = el("div", "state");
  e.innerHTML = `
    <div class="state__icon"><i class="ph ph-text-aa" aria-hidden="true"></i></div>
    <div class="state__title">${escapeHtml(translate(msg || "没有字幕"))}</div>`;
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
  subsEl.replaceChildren();
  const count = entryCount();
  if (count === 0) {
    renderSubsEmpty("没有可编辑的字幕");
    return;
  }
  const forceHours = hasHourRange();
  for (let i = 0; i < count; i++) {
    subsEl.append(buildRow(i, { forceHours }));
  }
}

function buildRow(i, { forceHours = false } = {}) {
  const original = entryAt("original", i);
  const translated = entryAt("translated", i);
  const timing = translated || original;
  if (!timing) return el("div");

  const startAriaLabel = translate(`第 ${i + 1} 条字幕开始时间`);
  const endAriaLabel = translate(`第 ${i + 1} 条字幕结束时间`);
  const mergeTitle = translate("与下一条合并");
  const mergeAriaLabel = translate(`将第 ${i + 1} 条字幕与下一条合并`);
  const splitTitle = translate("从中间拆成两条");
  const splitAriaLabel = translate(`将第 ${i + 1} 条字幕拆成两条`);
  const deleteTitle = translate("删除该条");
  const deleteAriaLabel = translate(`删除第 ${i + 1} 条字幕`);

  const row = el("div", "subrow");
  row.dataset.index = String(i);
  row.innerHTML = `
    <div class="subrow__head">
      <span class="subrow__num num">${i + 1}</span>
      <div class="subrow__times">
        <input class="subrow__time num" data-field="start" type="text" inputmode="decimal" value="${fmtTime(timing.start, { forceHours })}" aria-label="${escapeHtml(startAriaLabel)}" />
        <span class="subrow__arrow" aria-hidden="true">→</span>
        <input class="subrow__time num" data-field="end" type="text" inputmode="decimal" value="${fmtTime(timing.end, { forceHours })}" aria-label="${escapeHtml(endAriaLabel)}" />
      </div>
      <div class="subrow__ops">
        <button class="iconbtn" type="button" data-op="merge-next" title="${escapeHtml(mergeTitle)}" aria-label="${escapeHtml(mergeAriaLabel)}"><i class="ph ph-arrows-in-line-vertical"></i></button>
        <button class="iconbtn" type="button" data-op="split" title="${escapeHtml(splitTitle)}" aria-label="${escapeHtml(splitAriaLabel)}"><i class="ph ph-scissors"></i></button>
        <button class="iconbtn iconbtn--danger" type="button" data-op="delete" title="${escapeHtml(deleteTitle)}" aria-label="${escapeHtml(deleteAriaLabel)}"><i class="ph ph-trash"></i></button>
      </div>
    </div>
    <div class="subrow__languages">
      ${languageField("original", "原文", i, !original)}
      ${languageField("translated", "译文", i, !translated)}
    </div>`;

  const startInput = row.querySelector('[data-field="start"]');
  const endInput = row.querySelector('[data-field="end"]');
  const originalText = row.querySelector('[data-locale="original"]');
  const translatedText = row.querySelector('[data-locale="translated"]');
  if (originalText) originalText.value = original?.text || "";
  if (translatedText) translatedText.value = translated?.text || "";
  row.querySelectorAll(".subrow__text").forEach((textArea) => {
    resizeTextarea(textArea);
    textArea.addEventListener("input", () => {
      resizeTextarea(textArea);
      const locale = textArea.dataset.locale;
      const entry = entryAt(locale, i);
      if (!entry) return;
      entriesFor(locale)[i] = { ...entry, text: textArea.value };
      markDirty();
    });
  });

  const updateTiming = () => {
    const start = parseTime(startInput.value);
    const end = parseTime(endInput.value);
    editableLocales().forEach((locale) => {
      const entry = entryAt(locale, i);
      if (entry) entriesFor(locale)[i] = { ...entry, start, end };
    });
    markDirty();
    if (startInput.classList.contains("is-invalid") || endInput.classList.contains("is-invalid")) {
      validateRow(row);
    }
  };

  startInput.addEventListener("change", () => {
    if (!validateRow(row)) return;
    updateTiming();
  });
  endInput.addEventListener("change", () => {
    if (!validateRow(row)) return;
    updateTiming();
  });

  row.querySelectorAll("[data-op]").forEach((btn) => {
    btn.addEventListener("click", () => handleOp(btn.dataset.op, i));
  });

  return row;
}

function languageField(locale, label, index, missing) {
  const disabled = missing ? " disabled" : "";
  const localizedLabel = translate(label);
  const hint = missing
    ? translate(`没有${localizedLabel}字幕`)
    : translate(`编辑第 ${index + 1} 条${localizedLabel}`);
  return `
    <label class="subrow__field subrow__field--${locale}">
      <span class="subrow__fieldlabel">${escapeHtml(localizedLabel)}</span>
      <textarea class="subrow__text" data-locale="${locale}" rows="2" placeholder="${escapeHtml(hint)}" aria-label="${escapeHtml(hint)}" spellcheck="false"${disabled}></textarea>
    </label>`;
}

function resizeTextarea(textArea) {
  textArea.style.height = "auto";
  textArea.style.height = `${textArea.scrollHeight}px`;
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

function handleOp(op, idx) {
  const total = entryCount();
  if (idx < 0 || idx >= total) return;
  if (op === "delete") {
    editableLocales().forEach((locale) => entriesFor(locale).splice(idx, 1));
    markDirty();
    renderSubs();
    return;
  }
  if (op === "merge-next") {
    if (idx >= total - 1) {
      toast(translate("已经是最后一条，无法与下一条合并"), "ph-info");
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
    renderSubs();
    return;
  }
  if (op === "split") {
    const a = entryAt("translated", idx) || entryAt("original", idx);
    if (!a) return;
    if (a.end - a.start < 0.4) {
      toast(translate("当前条目时长太短，无法再拆分"), "ph-info");
      return;
    }
    const mid = (a.start + a.end) / 2;
    const nextId = "sub_" + Math.random().toString(36).slice(2, 10);
    editableLocales().forEach((locale) => {
      const list = entriesFor(locale);
      const entry = list[idx];
      if (!entry) return;
      const lines = (entry.text || "").split("\n");
      const half = Math.max(1, Math.ceil(lines.length / 2));
      const left = { ...entry, end: mid, text: lines.slice(0, half).join("\n") };
      const right = { ...entry, id: nextId, start: mid, text: lines.slice(half).join("\n") };
      list.splice(idx, 1, left, right);
    });
    markDirty();
    renderSubs();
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
  renderSubs();
  // 滚到新行
  subsEl.lastElementChild?.scrollIntoView({ behavior: "smooth", block: "end" });
}

/* ---------- 工具：dirty / 保存 / 烧录 ---------- */

function syncDocumentTitle() {
  if (typeof document === "undefined") return;
  document.title = translate(dirty ? "• 字幕编辑" : "字幕编辑");
}

function markDirty() {
  dirty = true;
  saveBtn.classList.add("btn--accent");
  saveBtn.classList.remove("btn--ghost");
  syncDocumentTitle();
}

function clearDirty() {
  dirty = false;
  saveBtn.classList.remove("btn--accent");
  saveBtn.classList.add("btn--ghost");
  syncDocumentTitle();
}

async function onSave() {
  if (!currentDoc || !currentTaskId) return;
  // 提交前再做一次全表校验
  const rows = subsEl.querySelectorAll(".subrow");
  for (const r of rows) if (!validateRow(r)) {
    toast(translate("存在非法时间，请修正后再保存"), "ph-warning-circle");
    return;
  }
  const version = (versionInput.value || "").trim() || null;
  saveBtn.disabled = true;
  try {
    const results = [];
    for (const locale of editableLocales()) {
      const entries = entriesFor(locale).map((entry, i) => ({
        id: entry.id,
        index: i + 1,
        start: round2(entry.start),
        end: round2(entry.end),
        text: entry.text || "",
      }));
      results.push(await Api.saveSubtitles(currentTaskId, { locale, entries, version }));
    }
    clearDirty();
    const count = results.reduce((sum, result) => sum + result.count, 0);
    if (version) {
      currentDoc.versions = Array.from(
        new Set([...(currentDoc.versions || []), version]),
      ).sort();
      renderVersionOptions(currentDoc.versions, currentVersion);
      toast(translate(`已保存原文和译文版本 ${version}（共 ${count} 条）`), "ph-floppy-disk");
    } else if (currentVersion !== null) {
      const restoredFrom = currentVersion;
      currentVersion = null;
      currentDoc.currentVersion = null;
      renderMain();
      toast(translate(`已将历史版本 ${restoredFrom} 恢复并覆盖保存为主字幕（共 ${count} 条）`), "ph-floppy-disk");
    } else {
      toast(translate(`已保存原文和译文（共 ${count} 条）`), "ph-floppy-disk");
    }
  } catch (e) {
    toast(e.message || translate("保存失败"), "ph-warning-circle");
  } finally {
    saveBtn.disabled = false;
  }
}

async function onReburn() {
  if (!currentTaskId) return;
  if (!confirm(translate("将基于当前 translated.srt 重新烧录并生成带模式标识的成品视频。确定继续？"))) return;
  reburnBtn.disabled = true;
  try {
    const res = await Api.reburnSubtitles(currentTaskId, {});
    toast(translate(`已重新烧录 ${res.outputPath}（${res.mode}）`), "ph-fire");
  } catch (e) {
    toast(e.message || translate("重新烧录失败"), "ph-warning-circle");
  } finally {
    reburnBtn.disabled = false;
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
