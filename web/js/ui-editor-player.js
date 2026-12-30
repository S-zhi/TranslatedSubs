/* 字幕编辑器音画联动播放器与纯计算辅助函数。 */

import { activeCues, contentRect, paint } from "./subtitle-preview.js";
import { Api, USE_MOCK } from "./api.js";
import { isVideoKnownMissing, checkVideoAvailability } from "./ui-preview.js";

/**
 * 根据播放时间二分查找当前命中的字幕索引；未命中（片头、间隙、片尾）返回 -1。
 */
export function findActiveIndex(entries, currentTime) {
  if (!Array.isArray(entries) || entries.length === 0) return -1;
  if (!Number.isFinite(currentTime) || currentTime < 0) return -1;

  let lo = 0;
  let hi = entries.length - 1;
  let candidate = -1;

  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const entry = entries[mid];
    const start = Number(entry?.start);
    if (!Number.isFinite(start)) {
      lo = mid + 1;
      continue;
    }
    if (start <= currentTime) {
      candidate = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }

  if (candidate < 0) return -1;

  // 若存在轻微重叠区间，优先命中最后一个 start <= currentTime 且 currentTime < end 的条目。
  for (let i = candidate; i >= 0; i -= 1) {
    const entry = entries[i];
    if (!entry) continue;
    const start = Number(entry.start);
    const end = Number(entry.end);
    if (!Number.isFinite(start) || !Number.isFinite(end)) continue;
    if (start <= currentTime && currentTime < end) {
      return i;
    }
    if (i < candidate && end <= currentTime) {
      break;
    }
  }

  return -1;
}

/**
 * 将播放器定位到指定字幕条目的起始时间，并按需触发播放。
 */
export function seekToEntry(video, entry, { autoplay = true } = {}) {
  if (!video || !entry || !Number.isFinite(entry.start)) return false;
  video.currentTime = Math.max(0, entry.start);
  if (autoplay && typeof video.play === "function") {
    try {
      Promise.resolve(video.play()).catch(() => {});
    } catch (_) {
      // 忽略浏览器自动播放策略拦截
    }
  }
  return true;
}

/**
 * 单句循环检测：若当前播放位置达到或超过循环区间末尾，返回循环起点，否则返回 null。
 */
export function shouldLoopRestart(currentTime, loopEntry) {
  if (!loopEntry || !Number.isFinite(currentTime)) return null;
  const start = Number(loopEntry.start);
  const end = Number(loopEntry.end);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  if (currentTime >= end) return Math.max(0, start);
  return null;
}

function isEditableTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  return false;
}

/**
 * 创建字幕编辑器联动播放器控制器。
 */
export function createEditorPlayerController({
  panelEl,
  stageEl,
  captionEl,
  playBtn,
  prevBtn,
  nextBtn,
  followBtn,
  loopBtn,
  trackSelect,
  isActiveView = () => true,
  getEntries = () => [],
  getCues = () => [],
  getPreview = () => null,
  sourceMissing = () => {},
  fullscreenBtn,
  onActiveChange = () => {},
  onLoopChange = () => {},
} = {}) {
  let currentTask = null;
  let videoKind = "video";
  let videoEl = null;
  let loadSeq = 0;
  let activeIndex = -1;
  let loopIndex = -1;
  let followEnabled = true;
  let rafScheduled = false;
  let listenersBound = false;
  let keydownHandler = null;
  let overlay, observer, lastPaint;
  function redraw(force = true) {
    const v = videoEl;
    if (!v?.videoWidth || !overlay || videoKind !== "source") return;
    const cues = activeCues(getCues(), v.currentTime);
    const signature = JSON.stringify(cues);
    if (!force && signature === lastPaint) return;
    lastPaint = signature;
    const rect = contentRect(v.getBoundingClientRect(), stageEl.getBoundingClientRect(),
      v.videoWidth, v.videoHeight);
    rect.left -= stageEl.clientLeft;
    rect.top -= stageEl.clientTop;
    const bilingual = currentTask.mode === "bilingual";
    const preview = getPreview();
    paint(overlay, rect, cues, bilingual, preview);
    const warning = document.querySelector?.("#styleLayoutHint");
    if (warning) {
      const ambiguous = bilingual && cues.some(c => c.text.trim().split(/\r?\n/).filter(s => s.trim()).length !== 2);
      warning.textContent = !preview ? "" : overlay.scrollHeight > overlay.clientHeight
        ? "字幕超出画面，请减小字号或底部边距" : ambiguous ? "双语字幕无法拆为两行，保留原顺序" : "";
    }
  }

  function switchTrack(kind) {
    if (!currentTask || (videoKind === kind && videoEl)) return;
    const previous = videoEl && {
      time: videoEl.currentTime, playing: !videoEl.paused, rate: videoEl.playbackRate,
      volume: videoEl.volume, muted: videoEl.muted,
    };
    videoKind = kind;
    void loadTask(currentTask, previous);
  }

  function releaseVideo() {
    observer?.disconnect();
    const warning = document.querySelector?.("#styleLayoutHint");
    if (warning) warning.textContent = "";
    videoEl?.pause?.();
    overlay = videoEl = lastPaint = null;
  }

  function toggleExpanded() {
    stageEl.classList.toggle("is-expanded");
    if (stageEl.classList.contains("is-expanded")) {
      const exit = document.createElement("button");
      exit.className = "btn exit-preview";
      exit.textContent = "退出全屏";
      exit.onclick = toggleExpanded;
      stageEl.append(exit);
    } else stageEl.querySelector(".exit-preview")?.remove();
    redraw();
  }
  if (fullscreenBtn) fullscreenBtn.onclick = async () => {
    if (!videoEl) return;
    if (stageEl.requestFullscreen) {
      try { await stageEl.requestFullscreen(); return; } catch { /* page fallback */ }
    }
    toggleExpanded();
  };

  function renderButtons() {
    if (followBtn) {
      followBtn.classList.toggle("is-active", followEnabled);
      followBtn.setAttribute("aria-pressed", String(followEnabled));
    }
    if (loopBtn) {
      const looping = loopIndex >= 0;
      loopBtn.classList.toggle("is-active", looping);
      loopBtn.setAttribute("aria-pressed", String(looping));
    }
    if (playBtn) {
      const paused = !videoEl || videoEl.paused !== false;
      const icon = playBtn.querySelector?.("i");
      const label = playBtn.querySelector?.("span");
      if (icon) icon.className = `ph ${paused ? "ph-play" : "ph-pause"}`;
      if (label) label.textContent = paused ? "播放" : "暂停";
      playBtn.disabled = !videoEl;
    }
  }

  function renderCaption(index) {
    if (!captionEl) return;
    const entries = getEntries();
    const item = index >= 0 ? entries[index] : null;
    if (!item) {
      captionEl.textContent = entries.length > 0 ? "点击字幕行号或播放按钮定位试听" : "当前没有可试听的字幕";
      return;
    }
    const text = item.translated || item.original || "";
    captionEl.textContent = `#${index + 1} · ${text || "（空字幕）"}`;
  }

  function setStatusMessage(icon, text) {
    releaseVideo();
    if (videoKind === "source" && icon === "ph-video-camera-slash") sourceMissing(true);
    if (stageEl) {
      stageEl.replaceChildren();
      const box = document.createElement("div");
      box.className = "editor-player__placeholder";
      box.innerHTML = `<i class="ph ${icon}" aria-hidden="true"></i><span>${text}</span>`;
      stageEl.append(box);
    }
    renderButtons();
  }

  function setActiveIndex(nextIndex, { follow = followEnabled } = {}) {
    activeIndex = nextIndex;
    renderCaption(nextIndex);
    onActiveChange(nextIndex, { follow });
  }

  function processTimeUpdate() {
    rafScheduled = false;
    if (!videoEl) return;
    const entries = getEntries();
    const loopEntry = loopIndex >= 0 ? entries[loopIndex] : null;
    const restartAt = shouldLoopRestart(videoEl.currentTime, loopEntry);
    if (restartAt !== null) {
      videoEl.currentTime = restartAt;
      return;
    }
    redraw(false);
    const nextIdx = findActiveIndex(entries, videoEl.currentTime);
    if (nextIdx !== activeIndex) {
      setActiveIndex(nextIdx, { follow: followEnabled });
    }
  }

  function scheduleTimeUpdate() {
    if (typeof requestAnimationFrame !== "function") {
      processTimeUpdate();
      return;
    }
    if (rafScheduled) return;
    rafScheduled = true;
    requestAnimationFrame(() => processTimeUpdate());
  }

  async function loadTask(task, previous = null) {
    releaseVideo();
    stageEl?.classList.remove("is-expanded");
    currentTask = task || null;
    const seq = ++loadSeq;
    activeIndex = -1;
    loopIndex = -1;
    onLoopChange(-1);
    renderCaption(-1);

    if (!panelEl) return;
    if (!task) {
      panelEl.hidden = true;
      videoEl = null;
      return;
    }
    panelEl.hidden = false;

    const hasSubtitledVideo = task.needSubtitle !== false;
    if (!hasSubtitledVideo && videoKind === "video") {
      videoKind = "source";
    }
    if (trackSelect) {
      trackSelect.value = videoKind;
      trackSelect.disabled = !hasSubtitledVideo;
    }

    if (USE_MOCK) {
      setStatusMessage("ph-flask", "示例模式：无真实视频可试听");
      return;
    }
    if (videoKind === "video" && fullscreenBtn) {
      void checkVideoAvailability(Api.downloadUrl(task.id, "source")).then(available => {
        if (seq === loadSeq && task.id === currentTask?.id) sourceMissing(!available);
      });
    }
    if (isVideoKnownMissing(task, videoKind)) {
      setStatusMessage("ph-video-camera-slash", "视频文件不可用");
      return;
    }

    setStatusMessage("ph-spinner-gap ph-spin", "正在检查视频…");
    const url = Api.downloadUrl(task.id, videoKind);
    const available = await checkVideoAvailability(url);
    if (seq !== loadSeq || currentTask?.id !== task.id) return;
    if (!available) {
      setStatusMessage("ph-video-camera-slash", "视频文件不可用");
      return;
    }

    const video = document.createElement("video");
    video.controls = true;
    video.playsInline = true;
    if (fullscreenBtn) video.controlsList?.add("nofullscreen");
    video.addEventListener("loadedmetadata", () => {
      if (seq !== loadSeq) return;
      stageEl?.classList.toggle("is-portrait", video.videoHeight > video.videoWidth);
      if (videoKind === "source") sourceMissing(false);
      if (previous) {
        video.currentTime = previous.time;
        video.playbackRate = previous.rate;
        video.volume = previous.volume;
        video.muted = previous.muted;
        if (previous.playing) Promise.resolve(video.play()).catch(() => {});
      }
      redraw();
    });
    video.addEventListener("seeking", processTimeUpdate);
    video.addEventListener("resize", redraw);
    video.addEventListener("pause", processTimeUpdate);
    let running = false;
    function frame() {
      if (seq !== loadSeq || video.paused || videoEl !== video) { running = false; return; }
      running = true;
      redraw(false);
      if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(frame);
      else if (globalThis.requestAnimationFrame) requestAnimationFrame(frame);
    }
    video.addEventListener("play", () => {
      if (videoKind === "source" && !running && video.getBoundingClientRect) frame();
    });
    video.preload = "metadata";
    video.className = "editor-player__video";
    video.addEventListener("timeupdate", scheduleTimeUpdate);
    video.addEventListener("seeked", processTimeUpdate);
    video.addEventListener("play", renderButtons);
    video.addEventListener("pause", renderButtons);
    video.addEventListener("error", () => {
      if (seq === loadSeq && currentTask?.id === task.id) {
        setStatusMessage("ph-video-camera-slash", "视频加载失败");
      }
    }, { once: true });
    video.src = url;
    videoEl = video;
    if (stageEl) {
      overlay = document.createElement("div");
      overlay.setAttribute("aria-hidden", "true");
      stageEl.replaceChildren(video, overlay);
      if (globalThis.ResizeObserver) {
        observer = new ResizeObserver(redraw);
        observer.observe(video);
        observer.observe(stageEl);
      }
    }
    renderButtons();
  }

  function seekToIndex(index, { autoplay = true, loop = false } = {}) {
    const entries = getEntries();
    if (index < 0 || index >= entries.length) return false;
    const entry = entries[index];
    if (loop) {
      loopIndex = index;
      onLoopChange(loopIndex);
    } else if (loopIndex >= 0 && loopIndex !== index) {
      loopIndex = -1;
      onLoopChange(-1);
    }
    setActiveIndex(index, { follow: true });
    const sought = seekToEntry(videoEl, entry, { autoplay });
    renderButtons();
    return sought;
  }

  function stepEntry(delta) {
    const entries = getEntries();
    if (entries.length === 0) return false;
    const base = activeIndex >= 0 ? activeIndex : 0;
    const target = Math.max(0, Math.min(entries.length - 1, activeIndex < 0 && delta > 0 ? 0 : base + delta));
    return seekToIndex(target, { autoplay: true });
  }

  function togglePlayPause() {
    if (!videoEl) return false;
    if (videoEl.paused === false && typeof videoEl.pause === "function") {
      videoEl.pause();
    } else if (typeof videoEl.play === "function") {
      Promise.resolve(videoEl.play()).catch(() => {});
    }
    renderButtons();
    return true;
  }

  function toggleFollow(next) {
    followEnabled = typeof next === "boolean" ? next : !followEnabled;
    renderButtons();
    return followEnabled;
  }

  function toggleLoop(targetIndex = activeIndex) {
    const entries = getEntries();
    if (loopIndex >= 0 && (targetIndex < 0 || targetIndex === loopIndex)) {
      loopIndex = -1;
      onLoopChange(-1);
      renderButtons();
      return false;
    }
    const idx = targetIndex >= 0 ? targetIndex : 0;
    if (idx >= entries.length) return false;
    return seekToIndex(idx, { autoplay: true, loop: true });
  }

  function bindEvents() {
    if (listenersBound) return;
    listenersBound = true;
    playBtn?.addEventListener("click", () => togglePlayPause());
    prevBtn?.addEventListener("click", () => stepEntry(-1));
    nextBtn?.addEventListener("click", () => stepEntry(1));
    followBtn?.addEventListener("click", () => toggleFollow());
    loopBtn?.addEventListener("click", () => toggleLoop(activeIndex));
    trackSelect?.addEventListener("change", () => {
      switchTrack(trackSelect.value === "source" ? "source" : "video");
    });
    if (typeof document.addEventListener === "function") {
      document.addEventListener("fullscreenchange", redraw);
      globalThis.window?.addEventListener?.("orientationchange", redraw);
      keydownHandler = (event) => {
        if (!isActiveView() || !currentTask) return;
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        if (isEditableTarget(event.target)) return;
        if (event.code === "Space" || event.key === " ") {
          if (videoEl) {
            event.preventDefault?.();
            togglePlayPause();
          }
        } else if (event.key === "[") {
          event.preventDefault?.();
          stepEntry(-1);
        } else if (event.key === "]") {
          event.preventDefault?.();
          stepEntry(1);
        } else if (event.key === "Escape") {
          if (stageEl?.classList.contains("is-expanded")) toggleExpanded();
          if (loopIndex >= 0) {
            loopIndex = -1;
            onLoopChange(-1);
          }
          if (followEnabled) followEnabled = false;
          renderButtons();
        }
      };
      document.addEventListener("keydown", keydownHandler);
    }
  }

  bindEvents();
  renderButtons();

  return {
    loadTask,
    seekToIndex,
    stepEntry,
    togglePlayPause,
    toggleFollow,
    toggleLoop,
    getCurrentTime() {
      return videoEl?.currentTime ?? null;
    },
    showSource() {
      if (videoKind !== "source") switchTrack("source");
    },
    syncEntries() {
      redraw();
      const next = videoEl ? findActiveIndex(getEntries(), videoEl.currentTime) : activeIndex;
      if (next !== activeIndex) setActiveIndex(next, { follow: false });
      else renderCaption(activeIndex);
    },
    getState() {
      return {
        activeIndex,
        loopIndex,
        followEnabled,
        videoKind,
      };
    },
    reset() {
      loadSeq += 1;
      currentTask = null;
      releaseVideo();
      stageEl?.classList.remove("is-expanded");
      activeIndex = -1;
      loopIndex = -1;
      if (panelEl) panelEl.hidden = true;
      renderButtons();
    },
    destroy() {
      this.reset();
      if (keydownHandler && typeof document !== "undefined" && typeof document.removeEventListener === "function") {
        document.removeEventListener("keydown", keydownHandler);
        document.removeEventListener("fullscreenchange", redraw);
        globalThis.window?.removeEventListener?.("orientationchange", redraw);
        keydownHandler = null;
      }
      listenersBound = false;
    },
  };
}
