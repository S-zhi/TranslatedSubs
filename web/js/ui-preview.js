import { exportDesktopArtifact } from "./desktop-bridge.js";
/* 视频审片室：剧院感舞台 + 已完成清单。仅在选中变化时重建播放器，避免打断播放。 */

import { LANG_LABEL } from "./constants.js";
import { $, el, escapeHtml } from "./utils.js";
import { state, subscribe, completedTasks, setPreviewId } from "./store.js";
import { Api, USE_MOCK } from "./api.js";
import { toast } from "./toast.js";
import { translate, getLocale } from "./i18n.js";

let stageEl, listEl;
let lastStageId = undefined;
let lastListKey;
let selectedTrack = "subtitled";
let currentStage = null;
let stageMenuAbort = null;
const VIDEO_AVAILABILITY_TIMEOUT_MS = 5000;
export const VIDEO_MISSING_TITLE = "视频找不到了";
export const SUBTITLE_EXPORT_OPTIONS = [
  { id: "translated-srt", label: "译文字幕（SRT）", locale: "translated", format: "srt" },
  { id: "translated-vtt", label: "译文字幕（VTT）", locale: "translated", format: "vtt" },
  { id: "original-srt", label: "原文字幕（SRT）", locale: "original", format: "srt" },
  { id: "original-vtt", label: "原文字幕（VTT）", locale: "original", format: "vtt" },
];

export function subtitleExportUrl(taskId, option = null) {
  return Api.downloadUrl(taskId, "subtitle", option);
}

export function isVideoKnownMissing(task, videoKind) {
  if (videoKind === "dubbed") {
    return task?.ttsStatus === "MISSING" || task?.resourceStatus === "MISSING";
  }
  return task?.resourceStatus === "MISSING" && (
    videoKind === "video" || task.needSubtitle === false
  );
}

export function dubbedTrackState(task) {
  if (task?.ttsStatus === "SUCCESS") {
    return { disabled: false, title: "" };
  }
  if (task?.ttsStatus === "MISSING") {
    return { disabled: true, title: translate("配音视频已清理或不可用") };
  }
  if (task?.ttsStatus === "FAILED") {
    return { disabled: true, title: task.ttsError || translate("配音生成失败") };
  }
  return { disabled: true, title: translate("配音尚未生成") };
}

function formatLangLabel(code) {
  const label = LANG_LABEL[code] || code;
  return label ? translate(label) : "";
}

function formatLangPair(sourceLang, targetLang) {
  if (
    sourceLang && targetLang
    && sourceLang !== "auto" && targetLang !== "auto"
    && LANG_LABEL[sourceLang] && LANG_LABEL[targetLang]
  ) {
    return translate(`${LANG_LABEL[sourceLang]} → ${LANG_LABEL[targetLang]}`);
  }
  return `${formatLangLabel(sourceLang)} → ${formatLangLabel(targetLang)}`;
}

function trackSourceLabel(track) {
  if (track === "source") return "源视频";
  if (track === "dubbed") return "配音视频";
  return "带字幕视频";
}

export async function checkVideoAvailability(
  videoUrl,
  fetchImpl = fetch,
  timeoutMs = VIDEO_AVAILABILITY_TIMEOUT_MS,
) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl(videoUrl, {
      method: "HEAD",
      cache: "no-store",
      signal: controller.signal,
    });
    return response.ok;
  } catch (_) {
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

function handleLocaleChange() {
  if (stageEl && listEl && state.view === "preview") {
    renderPreview();
  }
}

export function initPreview() {
  stageEl = $("#previewStage");
  listEl = $("#previewList");
  lastStageId = undefined;
  lastListKey = undefined;
  selectedTrack = "subtitled";
  currentStage = null;
  if (stageMenuAbort) {
    stageMenuAbort.abort();
    stageMenuAbort = null;
  }
  subscribe(renderPreview);
  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    if (typeof document.removeEventListener === "function") {
      document.removeEventListener("localechange", handleLocaleChange);
    }
    document.addEventListener("localechange", handleLocaleChange);
  }
  renderPreview();
}

function renderPreview() {
  if (!stageEl || !listEl || state.view !== "preview") return;
  const completed = completedTasks();
  const sel = completed.find((t) => t.id === state.previewId) || completed[0] || null;
  renderList(completed, sel?.id);
  const selKey = sel ? `${sel.id}:${sel.resourceStatus || ""}` : null;
  if (selKey !== lastStageId) {
    renderStage(sel);
    lastStageId = selKey;
  } else if (sel && currentStage && currentStage.kind === "task") {
    if (selectedTrack === "dubbed" && sel.ttsStatus !== "SUCCESS") {
      renderStage(sel);
    } else if (currentStage.locale !== getLocale()) {
      updateStageLocale(sel);
    } else {
      syncStageDubbedTrack(sel);
    }
  } else if (currentStage && currentStage.locale !== getLocale()) {
    updateStageLocale(sel);
  }
}

function renderList(completed, selId) {
  const key = JSON.stringify([
    getLocale(), selId, completed.map((t) => [t.id, t.title, t.targetLang, t.burn]),
  ]);
  if (key === lastListKey) return;
  lastListKey = key;
  listEl.replaceChildren();
  if (completed.length === 0) {
    const e = el("div", "state");
    e.innerHTML = `
      <div class="state__icon"><i class="ph ph-film-slate" aria-hidden="true"></i></div>
      <div class="state__title">${escapeHtml(translate("还没有成品"))}</div>
      <div class="state__desc">${escapeHtml(translate("完成一个任务后会出现在这里。"))}</div>`;
    listEl.append(e);
    return;
  }
  completed.forEach((t) => {
    const item = el("button", "pvitem" + (t.id === selId ? " is-active" : ""));
    item.type = "button";
    item.dataset.id = t.id;
    const itemTitle = t.title || translate("成品视频");
    const burnLabel = translate(t.burn === "hard" ? "硬字幕" : "软字幕（可开关）");
    const metaText = `${formatLangLabel(t.targetLang)} · ${burnLabel}`;
    item.setAttribute("aria-label", `${itemTitle} · ${metaText}`);
    item.innerHTML = `
      <span class="pvitem__thumb" aria-hidden="true"><i class="ph ph-film-strip"></i></span>
      <span class="pvitem__body">
        <span class="pvitem__title">${escapeHtml(itemTitle)}</span>
        <span class="pvitem__meta">${escapeHtml(metaText)}</span>
      </span>`;
    item.addEventListener("click", () => setPreviewId(t.id));
    listEl.append(item);
  });
}

function renderEmptyStage(kind) {
  stageEl.replaceChildren();
  if (kind === "mock") {
    stageEl.append(stageEmpty("ph-flask", translate("示例模式"), translate("当前为前端示例数据，没有真实视频可播放。")));
  } else {
    stageEl.append(stageEmpty("ph-monitor-play", translate("选择一个成品"), translate("从右侧已完成列表挑一个开始播放。")));
  }
  currentStage = { kind, locale: getLocale() };
}

function updateStageLocale(sel) {
  if (!currentStage) {
    renderStage(sel);
    return;
  }
  if (currentStage.kind === "empty" || currentStage.kind === "mock") {
    renderEmptyStage(currentStage.kind);
    return;
  }
  if (!stageEl.contains(currentStage.stage)) {
    renderStage(sel);
    return;
  }
  if (sel) {
    currentStage.task = sel;
  }
  currentStage.locale = getLocale();
  applyStageCopy(currentStage);
}

function syncStageDubbedTrack(sel) {
  if (!stageEl || !currentStage || currentStage.kind !== "task") return;
  if (!stageEl.contains(currentStage.stage)) {
    renderStage(sel);
    return;
  }
  currentStage.task = sel;
  const dubbedState = dubbedTrackState(sel);
  currentStage.dubbedTrack.disabled = dubbedState.disabled;
  currentStage.dubbedTrack.title = dubbedState.title;
}

function setButtonLabel(button, iconClass, label, title = label) {
  button.title = title;
  button.setAttribute("aria-label", label);
  button.innerHTML = `<i class="ph ${iconClass}" aria-hidden="true"></i><span>${escapeHtml(label)}</span>`;
}

function setTrackLabel(button, iconClass, label) {
  button.setAttribute("aria-label", label);
  button.innerHTML = `<i class="ph ${iconClass}" aria-hidden="true"></i><span>${escapeHtml(label)}</span>`;
}

function applyDownloadVideoButton(stageRef) {
  const { dlVideo, screenState, trackLabelZh } = stageRef;
  if (screenState === "missing") {
    const unavailableLabel = translate(`${trackLabelZh}不可用`);
    dlVideo.className = "btn btn--ghost btn--sm";
    dlVideo.disabled = true;
    setButtonLabel(dlVideo, "ph-video-camera-slash", unavailableLabel);
    return;
  }
  const dlVideoLabel = translate(`下载${trackLabelZh}`);
  dlVideo.className = "btn btn--primary btn--sm";
  dlVideo.disabled = screenState !== "ready";
  setButtonLabel(dlVideo, "ph-download-simple", dlVideoLabel);
}

function applyStageCopy(stageRef) {
  const {
    task: sel,
    hasSubtitledVideo,
    trackLabelZh,
    screen,
    title,
    tracks,
    sourceTrack,
    subtitledTrack,
    dubbedTrack,
    langTag,
    modeTag,
    burnTag,
    folder,
    dlSubTrigger,
    dlSubMenu,
    dlSubItems,
  } = stageRef;

  const displayTitle = sel.title || translate("成品视频");
  title.textContent = displayTitle;

  tracks.setAttribute("aria-label", translate("视频轨道"));
  setTrackLabel(sourceTrack, "ph-video-camera", translate("源视频"));
  setTrackLabel(subtitledTrack, "ph-closed-captioning", translate("带字幕视频"));
  if (!hasSubtitledVideo) {
    subtitledTrack.disabled = true;
    subtitledTrack.title = translate("该任务未生成字幕成品");
  } else {
    subtitledTrack.disabled = false;
    subtitledTrack.title = "";
  }
  setTrackLabel(dubbedTrack, "ph-closed-captioning", translate("配音视频"));
  const dubbedState = dubbedTrackState(sel);
  dubbedTrack.disabled = dubbedState.disabled;
  dubbedTrack.title = dubbedState.title;

  langTag.textContent = formatLangPair(sel.sourceLang, sel.targetLang);
  modeTag.textContent = translate(sel.mode === "bilingual" ? "双语" : "单语");
  burnTag.textContent = translate(sel.burn === "hard" ? "硬字幕" : "软字幕（可开关）");

  setButtonLabel(folder, "ph-folder-open", translate("打开文件夹"));
  applyDownloadVideoButton(stageRef);

  const dlSubLabel = translate("下载字幕");
  dlSubTrigger.disabled = !hasSubtitledVideo;
  dlSubTrigger.title = hasSubtitledVideo ? dlSubLabel : translate("该任务未生成字幕");
  dlSubTrigger.setAttribute("aria-label", dlSubLabel);
  dlSubTrigger.innerHTML = `<i class="ph ph-closed-captioning" aria-hidden="true"></i><span>${escapeHtml(dlSubLabel)}</span><i class="ph ph-caret-down stage__menu-caret" aria-hidden="true"></i>`;
  if (dlSubMenu) {
    dlSubMenu.setAttribute("aria-label", dlSubLabel);
  }
  for (const { item, opt } of dlSubItems) {
    item.textContent = translate(opt.label);
  }

  if (stageRef.screenState === "ready") {
    stageRef.video?.setAttribute("aria-label", displayTitle);
  } else if (stageRef.screenState === "missing") {
    screen.classList.add("is-unavailable");
    screen.replaceChildren(stageVideoMissing(trackLabelZh));
  } else {
    screen.replaceChildren(stageVideoChecking(trackLabelZh));
  }
}

function capturePlayback(sel) {
  if (!sel || currentStage?.task?.id !== sel.id) return null;
  // 快速切轨时，尚未恢复的播放器仍是默认值，继续沿用上次的快照。
  const { video, pendingPlayback } = currentStage;
  if (pendingPlayback || !video || !stageEl.contains(video)) return pendingPlayback;
  const { currentTime, volume, muted, playbackRate, paused, ended } = video;
  return { currentTime, volume, muted, playbackRate, playing: !paused && !ended };
}

function renderStage(sel) {
  if (stageMenuAbort) {
    stageMenuAbort.abort();
    stageMenuAbort = null;
  }
  const pendingPlayback = capturePlayback(sel);
  stageEl.replaceChildren();

  if (!sel) {
    renderEmptyStage("empty");
    return;
  }
  if (USE_MOCK) {
    renderEmptyStage("mock");
    return;
  }

  const hasSubtitledVideo = sel.needSubtitle !== false;
  if (selectedTrack === "dubbed" && sel.ttsStatus !== "SUCCESS") {
    selectedTrack = hasSubtitledVideo ? "subtitled" : "source";
  }
  const track = hasSubtitledVideo ? selectedTrack : "source";
  const videoKind = track === "source" ? "source" : track === "dubbed" ? "dubbed" : "video";
  const trackLabelZh = trackSourceLabel(track);
  const stage = el("div", "stage");

  const screen = el("div", "stage__screen");

  const bar = el("div", "stage__bar");
  const title = el("div", "stage__title");
  const tags = el("div", "stage__tags");
  const tracks = el("div", "stage__tracks");
  tracks.setAttribute("role", "group");
  const sourceTrack = stageTrack("source", track === "source");
  const subtitledTrack = stageTrack("subtitled", track === "subtitled");
  const dubbedTrack = stageTrack("dubbed", track === "dubbed");
  tracks.append(sourceTrack, subtitledTrack, dubbedTrack);
  const langTag = stageTag("");
  const modeTag = stageTag("");
  const burnTag = stageTag("");
  tags.append(tracks, langTag, modeTag, burnTag);
  const actions = el("div", "stage__actions");
  const folder = el("button", "btn btn--ghost btn--sm");
  folder.type = "button";
  const dlVideo = el("button", "btn btn--primary btn--sm");
  dlVideo.type = "button";
  const stageRef = {
    kind: "task",
    locale: getLocale(),
    task: sel,
    hasSubtitledVideo,
    track,
    videoKind,
    trackLabelZh,
    screenState: isVideoKnownMissing(sel, videoKind) ? "missing" : "checking",
    stage,
    screen,
    video: null,
    pendingPlayback,
    title,
    tracks,
    sourceTrack,
    subtitledTrack,
    dubbedTrack,
    langTag,
    modeTag,
    burnTag,
    folder,
    dlVideo,
    dlSubTrigger: null,
    dlSubMenu: null,
    dlSubItems: [],
  };
  const dlSubControl = buildSubtitleExportMenu(
    hasSubtitledVideo,
    (opt) => open(stageRef.task, "subtitle", { locale: opt.locale, format: opt.format }),
  );
  stageRef.dlSubTrigger = dlSubControl.trigger;
  stageRef.dlSubMenu = dlSubControl.menu;
  stageRef.dlSubItems = dlSubControl.items;
  actions.append(folder, dlVideo, dlSubControl.wrap);
  currentStage = stageRef;

  tracks.addEventListener("click", (event) => {
    const next = event.target.closest("[data-track]")?.dataset.track;
    if (!next || next === track || (next === "subtitled" && !hasSubtitledVideo) || (next === "dubbed" && stageRef.task.ttsStatus !== "SUCCESS")) return;
    selectedTrack = next;
    renderStage(stageRef.task);
  });
  folder.addEventListener("click", () => openFolder(stageRef.task));
  dlVideo.addEventListener("click", () => open(stageRef.task, videoKind));

  applyStageCopy(stageRef);

  bar.append(title, tags, actions);
  stage.append(screen, bar);
  stageEl.append(stage);
  if (stageRef.screenState === "missing") {
    return;
  }

  // 先确认资源可用，再创建 <video>。这样 409 不会暴露原生播放器的加载转圈。
  void prepareStageVideo(stageRef, Api.downloadUrl(sel.id, videoKind));
}

async function prepareStageVideo(stageRef, videoUrl) {
  const available = await checkVideoAvailability(videoUrl);
  if (currentStage !== stageRef || !stageEl.contains(stageRef.stage)) return;
  if (!available) {
    showStageVideoMissing(stageRef);
    return;
  }

  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  video.setAttribute("aria-label", stageRef.task.title || translate("成品视频"));
  video.addEventListener("error", () => {
    if (currentStage === stageRef && stageEl.contains(stageRef.stage)) {
      showStageVideoMissing(stageRef);
    }
  }, { once: true });
  stageRef.screenState = "ready";
  stageRef.video = video;
  stageRef.screen.replaceChildren(video);
  applyDownloadVideoButton(stageRef);
  video.src = videoUrl;

  const saved = stageRef.pendingPlayback;
  if (!saved) return;
  const restore = () => {
    if (currentStage !== stageRef || stageRef.video !== video || !stageEl.contains(video)) return;
    stageRef.pendingPlayback = null;
    video.volume = saved.volume;
    video.muted = saved.muted;
    video.playbackRate = saved.playbackRate;
    if (Number.isFinite(saved.currentTime)) {
      const duration = video.duration;
      video.currentTime = Number.isFinite(duration) && duration > 0
        ? Math.min(saved.currentTime, duration) : saved.currentTime;
    }
    if (saved.playing && state.view === "preview" && !document.hidden) {
      video.play?.()?.catch(() => {});
    }
  };
  if (video.readyState >= 1) restore();
  else video.addEventListener("loadedmetadata", restore, { once: true });
}

function showStageVideoMissing(stageRef) {
  stageRef.screenState = "missing";
  stageRef.video = null;
  stageRef.screen.classList.add("is-unavailable");
  stageRef.screen.replaceChildren(stageVideoMissing(stageRef.trackLabelZh));
  applyDownloadVideoButton(stageRef);
}

function buildSubtitleExportMenu(hasSubtitledVideo, onSelect) {
  const wrap = el("div", "stage__menu");
  const trigger = el("button", "btn btn--ghost btn--sm stage__menu-trigger");
  trigger.type = "button";
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", "false");
  if (!hasSubtitledVideo) {
    trigger.disabled = true;
    wrap.append(trigger);
    return { wrap, trigger, menu: null, items: [] };
  }

  const menu = el("div", "stage__menu-list");
  menu.setAttribute("role", "menu");
  menu.hidden = true;

  const setOpen = (opened) => {
    menu.hidden = !opened;
    wrap.classList.toggle?.("is-open", opened);
    trigger.setAttribute("aria-expanded", String(opened));
  };

  const items = [];
  for (const opt of SUBTITLE_EXPORT_OPTIONS) {
    const item = el("button", "stage__menu-item");
    item.type = "button";
    item.setAttribute("role", "menuitem");
    item.dataset.locale = opt.locale;
    item.dataset.format = opt.format;
    item.addEventListener("click", () => {
      setOpen(false);
      onSelect(opt);
    });
    menu.append(item);
    items.push({ item, opt });
  }

  trigger.addEventListener("click", (event) => {
    event?.stopPropagation?.();
    setOpen(menu.hidden);
  });

  stageMenuAbort = new AbortController();
  const { signal } = stageMenuAbort;
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("click", (event) => {
      if (!menu.hidden && !wrap.contains(event.target)) {
        setOpen(false);
      }
    }, { signal });
    document.addEventListener("keydown", (event) => {
      if (!menu.hidden && event.key === "Escape") {
        setOpen(false);
      }
    }, { signal });
  }

  wrap.append(trigger, menu);
  return { wrap, trigger, menu, items };
}

function open(sel, kind, options = null) {
  if (USE_MOCK) {
    toast(translate("示例模式：下载占位"));
    return;
  }
  try {
    if (exportDesktopArtifact(sel.id, kind, globalThis.window, options)) return;
  } catch (_) {
    toast(translate("无法打开保存对话框，请重试。"), "ph-warning-circle");
    return;
  }
  window.open(Api.downloadUrl(sel.id, kind, options), "_blank");
}

// 打开当前预览视频对应的本地产物文件夹。
async function openFolder(sel) {
  try {
    await Api.openFolder(sel.id);
    toast(translate(USE_MOCK ? "示例模式：文件夹打开占位" : "已打开任务文件夹"), "ph-folder-open");
  } catch (e) {
    toast(e.message ? translate(e.message) : translate("打开文件夹失败"), "ph-warning-circle");
  }
}

function stageTag(text) {
  const s = el("span", "stage__tag");
  s.textContent = text;
  return s;
}

function stageTrack(id, active) {
  const button = el("button", "stage__track" + (active ? " is-active" : ""));
  button.type = "button";
  button.dataset.track = id;
  button.setAttribute("aria-pressed", String(active));
  return button;
}

function stageEmpty(icon, title, desc) {
  const e = el("div", "stage__empty");
  e.innerHTML = `
    <div class="state__icon"><i class="ph ${icon}" aria-hidden="true"></i></div>
    <div class="state__title">${escapeHtml(title)}</div>
    <div class="state__desc">${escapeHtml(desc)}</div>`;
  return e;
}

function stageVideoMissing(trackLabelZh) {
  const e = el("div", "stage__missing");
  e.innerHTML = `
    <span class="stage__missing-kicker">PREVIEW UNAVAILABLE</span>
    <div class="stage__missing-title">${escapeHtml(translate(VIDEO_MISSING_TITLE))}</div>
    <p class="stage__missing-desc">${escapeHtml(translate(`${trackLabelZh}文件可能已被清理或移动。`))}</p>
    <p class="stage__missing-hint">${escapeHtml(translate("请返回任务页重新处理后，再回来预览。"))}</p>`;
  return e;
}

function stageVideoChecking(trackLabelZh) {
  const e = el("div", "stage__checking");
  e.innerHTML = `
    <span class="stage__checking-kicker">CHECKING AVAILABILITY</span>
    <div class="stage__checking-title">${escapeHtml(translate(`正在确认${trackLabelZh}`))}</div>
    <p>${escapeHtml(translate("资源确认后会自动开始加载。"))}</p>`;
  return e;
}
