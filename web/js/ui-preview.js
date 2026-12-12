import { exportDesktopArtifact } from "./desktop-bridge.js";
/* 视频审片室：剧院感舞台 + 已完成清单。仅在选中变化时重建播放器，避免打断播放。 */

import { LANG_LABEL } from "./constants.js";
import { $, el, escapeHtml } from "./utils.js";
import { state, subscribe, completedTasks, setPreviewId } from "./store.js";
import { Api, USE_MOCK } from "./api.js";
import { toast } from "./toast.js";
import { translate } from "./i18n.js";

let stageEl, listEl;
let lastStageId = undefined;
let selectedTrack = "subtitled";
const VIDEO_AVAILABILITY_TIMEOUT_MS = 5000;
export const VIDEO_MISSING_TITLE = "视频找不到了";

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
  lastStageId = undefined;
  if (stageEl && listEl && state.view === "preview") {
    renderPreview();
  }
}

export function initPreview() {
  stageEl = $("#previewStage");
  listEl = $("#previewList");
  lastStageId = undefined;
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
  renderList(completed);

  const sel = completed.find((t) => t.id === state.previewId) || completed[0] || null;
  const selKey = sel ? `${sel.id}:${sel.ttsStatus || ""}:${sel.resourceStatus || ""}` : null;
  if (selKey !== lastStageId) {
    renderStage(sel);
    lastStageId = selKey;
  }
}

function renderList(completed) {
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
  const selId = state.previewId || (completed[0] && completed[0].id);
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

function renderStage(sel) {
  stageEl.replaceChildren();

  if (!sel) {
    stageEl.append(stageEmpty("ph-monitor-play", translate("选择一个成品"), translate("从右侧已完成列表挑一个开始播放。")));
    return;
  }
  if (USE_MOCK) {
    stageEl.append(stageEmpty("ph-flask", translate("示例模式"), translate("当前为前端示例数据，没有真实视频可播放。")));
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
  title.textContent = sel.title || translate("成品视频");
  const tags = el("div", "stage__tags");
  const tracks = el("div", "stage__tracks");
  tracks.setAttribute("role", "group");
  tracks.setAttribute("aria-label", translate("视频轨道"));
  const sourceTrack = stageTrack("source", translate("源视频"), track === "source");
  const subtitledTrack = stageTrack("subtitled", translate("带字幕视频"), track === "subtitled");
  const dubbedTrack = stageTrack("dubbed", translate("配音视频"), track === "dubbed");
  if (!hasSubtitledVideo) {
    subtitledTrack.disabled = true;
    subtitledTrack.title = translate("该任务未生成字幕成品");
  }
  const dubbedState = dubbedTrackState(sel);
  if (dubbedState.disabled) {
    dubbedTrack.disabled = true;
    dubbedTrack.title = dubbedState.title;
  }
  tracks.append(sourceTrack, subtitledTrack, dubbedTrack);
  tracks.addEventListener("click", (event) => {
    const next = event.target.closest("[data-track]")?.dataset.track;
    if (!next || next === track || (next === "subtitled" && !hasSubtitledVideo) || (next === "dubbed" && sel.ttsStatus !== "SUCCESS")) return;
    selectedTrack = next;
    renderStage(sel);
  });
  tags.append(
    tracks,
    stageTag(formatLangPair(sel.sourceLang, sel.targetLang)),
    stageTag(translate(sel.mode === "bilingual" ? "双语" : "单语")),
    stageTag(translate(sel.burn === "hard" ? "硬字幕" : "软字幕（可开关）"))
  );
  const actions = el("div", "stage__actions");
  const folder = el("button", "btn btn--ghost btn--sm");
  const folderLabel = translate("打开文件夹");
  folder.type = "button";
  folder.title = folderLabel;
  folder.setAttribute("aria-label", folderLabel);
  folder.innerHTML = `<i class="ph ph-folder-open" aria-hidden="true"></i><span>${escapeHtml(folderLabel)}</span>`;
  folder.addEventListener("click", () => openFolder(sel));
  const dlVideo = el("button", "btn btn--primary btn--sm");
  const dlVideoLabel = translate(`下载${trackLabelZh}`);
  dlVideo.type = "button";
  dlVideo.disabled = true;
  dlVideo.title = dlVideoLabel;
  dlVideo.setAttribute("aria-label", dlVideoLabel);
  dlVideo.innerHTML = `<i class="ph ph-download-simple" aria-hidden="true"></i><span>${escapeHtml(dlVideoLabel)}</span>`;
  dlVideo.addEventListener("click", () => open(sel, videoKind));
  const dlSub = el("button", "btn btn--ghost btn--sm");
  const dlSubLabel = translate("下载字幕");
  dlSub.type = "button";
  dlSub.title = dlSubLabel;
  dlSub.setAttribute("aria-label", dlSubLabel);
  dlSub.innerHTML = `<i class="ph ph-closed-captioning" aria-hidden="true"></i><span>${escapeHtml(dlSubLabel)}</span>`;
  dlSub.addEventListener("click", () => open(sel, "subtitle"));
  if (!hasSubtitledVideo) {
    dlSub.disabled = true;
    dlSub.title = translate("该任务未生成字幕");
  }
  actions.append(folder, dlVideo, dlSub);

  bar.append(title, tags, actions);
  stage.append(screen, bar);
  stageEl.append(stage);
  if (isVideoKnownMissing(sel, videoKind)) {
    showStageVideoMissing(screen, dlVideo, trackLabelZh);
    return;
  }

  screen.append(stageVideoChecking(trackLabelZh));
  // 先确认资源可用，再创建 <video>。这样 409 不会暴露原生播放器的加载转圈。
  void prepareStageVideo(stage, screen, dlVideo, Api.downloadUrl(sel.id, videoKind), trackLabelZh, sel.title);
}

async function prepareStageVideo(stage, screen, dlVideo, videoUrl, trackLabelZh, taskTitle) {
  const available = await checkVideoAvailability(videoUrl);
  if (!stageEl.contains(stage)) return;
  if (!available) {
    showStageVideoMissing(screen, dlVideo, trackLabelZh);
    return;
  }

  const video = el("video");
  video.controls = true;
  video.preload = "metadata";
  video.setAttribute("aria-label", taskTitle || translate("成品视频"));
  video.addEventListener("error", () => {
    if (stageEl.contains(stage)) showStageVideoMissing(screen, dlVideo, trackLabelZh);
  }, { once: true });
  screen.replaceChildren(video);
  dlVideo.disabled = false;
  video.src = videoUrl;
}

function showStageVideoMissing(screen, dlVideo, trackLabelZh) {
  const unavailableLabel = translate(`${trackLabelZh}不可用`);
  screen.classList.add("is-unavailable");
  screen.replaceChildren(stageVideoMissing(trackLabelZh));
  dlVideo.className = "btn btn--ghost btn--sm";
  dlVideo.disabled = true;
  dlVideo.title = unavailableLabel;
  dlVideo.setAttribute("aria-label", unavailableLabel);
  dlVideo.innerHTML = `<i class="ph ph-video-camera-slash" aria-hidden="true"></i><span>${escapeHtml(unavailableLabel)}</span>`;
}

function open(sel, kind) {
  if (USE_MOCK) {
    toast(translate("示例模式：下载占位"));
    return;
  }
  try {
    if (exportDesktopArtifact(sel.id, kind)) return;
  } catch (_) {
    toast(translate("无法打开保存对话框，请重试。"), "ph-warning-circle");
    return;
  }
  window.open(Api.downloadUrl(sel.id, kind), "_blank");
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

function stageTrack(id, label, active) {
  const button = el("button", "stage__track" + (active ? " is-active" : ""));
  button.type = "button";
  button.dataset.track = id;
  button.setAttribute("aria-pressed", String(active));
  button.setAttribute("aria-label", label);
  button.innerHTML = `<i class="ph ${id === "source" ? "ph-video-camera" : "ph-closed-captioning"}" aria-hidden="true"></i><span>${escapeHtml(label)}</span>`;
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
