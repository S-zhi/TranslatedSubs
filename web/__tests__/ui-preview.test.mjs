import { test } from "node:test";
import assert from "node:assert/strict";

function makeElement(tag) {
  const element = {
    tag,
    nodeType: 1,
    className: "",
    innerHTML: "",
    textContent: "",
    title: "",
    hidden: false,
    disabled: false,
    type: "",
    src: "",
    controls: false,
    preload: "",
    dataset: {},
    style: {},
    attributes: {},
    children: [],
    listeners: {},
    classList: {
      add(...names) {
        const current = new Set(element.className.split(/\s+/).filter(Boolean));
        names.forEach((n) => current.add(n));
        element.className = [...current].join(" ");
      },
      remove(...names) {
        const current = new Set(element.className.split(/\s+/).filter(Boolean));
        names.forEach((n) => current.delete(n));
        element.className = [...current].join(" ");
      },
      toggle(name, force) {
        const current = new Set(element.className.split(/\s+/).filter(Boolean));
        const shouldAdd = force === undefined ? !current.has(name) : Boolean(force);
        if (shouldAdd) current.add(name);
        else current.delete(name);
        element.className = [...current].join(" ");
        return shouldAdd;
      },
    },
    setAttribute(name, value) {
      element.attributes[name] = String(value);
      if (name === "aria-label") element.ariaLabel = String(value);
    },
    getAttribute(name) {
      return element.attributes[name] ?? null;
    },
    hasAttribute(name) {
      return name in element.attributes;
    },
    addEventListener(type, callback) {
      element.listeners[type] ??= [];
      element.listeners[type].push(callback);
    },
    click() {
      (element.listeners.click || []).forEach((fn) => fn({ target: element }));
    },
    append(...nodes) {
      element.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      element.children = [...nodes];
    },
    contains(target) {
      if (element === target) return true;
      return element.children.some((child) => typeof child?.contains === "function" && child.contains(target));
    },
    closest() {
      return null;
    },
    querySelector(selector) {
      if (selector === "span") {
        element.__span ??= makeElement("span");
        return element.__span;
      }
      return null;
    },
  };
  return element;
}

function collectNodeStats(node, out = { texts: [], titles: [], ariaLabels: [] }) {
  if (!node) return out;
  if (node.title) out.titles.push(node.title);
  if (node.attributes?.["aria-label"]) out.ariaLabels.push(node.attributes["aria-label"]);
  if (node.textContent) out.texts.push(node.textContent);
  if (node.innerHTML) out.texts.push(node.innerHTML.replace(/<[^>]+>/g, " "));
  for (const child of node.children || []) {
    collectNodeStats(child, out);
  }
  return out;
}

const stageEl = makeElement("div");
const listEl = makeElement("div");
const toastEl = makeElement("div");
const docListeners = new Map();

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  sessionStorage: { getItem: () => "", setItem: () => {}, removeItem: () => {} },
  open: () => ({}),
};
globalThis.NodeFilter = { SHOW_ELEMENT: 1, SHOW_TEXT: 4 };
globalThis.CustomEvent = class CustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.document = {
  documentElement: makeElement("html"),
  createElement: makeElement,
  createTreeWalker: () => ({ nextNode: () => false }),
  getElementById: () => null,
  querySelector(selector) {
    if (selector === "#previewStage") return stageEl;
    if (selector === "#previewList") return listEl;
    if (selector === "#toast") return toastEl;
    return null;
  },
  addEventListener(type, cb) {
    if (!docListeners.has(type)) docListeners.set(type, new Set());
    docListeners.get(type).add(cb);
  },
  removeEventListener(type, cb) {
    docListeners.get(type)?.delete(cb);
  },
  dispatchEvent(event) {
    for (const cb of [...(docListeners.get(event.type) || [])]) {
      cb(event);
    }
    return true;
  },
};

const {
  SUBTITLE_EXPORT_OPTIONS,
  VIDEO_MISSING_TITLE,
  checkVideoAvailability,
  dubbedTrackState,
  initPreview,
  isVideoKnownMissing,
  subtitleExportUrl,
} = await import("../js/ui-preview.js");
const { setLocale, translate, UI_LOCALES } = await import("../js/i18n.js");
const { state, setView, setPreviewId } = await import("../js/store.js");
const { Api } = await import("../js/api.js");

initPreview();

test("missing resource uses the explicit missing-video copy", () => {
  assert.equal(VIDEO_MISSING_TITLE, "视频找不到了");
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: true }, "video"),
    true,
  );
});

test("source track is only known missing for download-only tasks", () => {
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: true }, "source"),
    false,
  );
  assert.equal(
    isVideoKnownMissing({ resourceStatus: "MISSING", needSubtitle: false }, "source"),
    true,
  );
});

test("409 preflight is unavailable and never creates a player", async () => {
  let requestOptions;
  const available = await checkVideoAvailability("/api/tasks/missing/download", async (_, options) => {
    requestOptions = options;
    return { ok: false, status: 409 };
  });

  assert.equal(available, false);
  assert.equal(requestOptions.method, "HEAD");
  assert.equal(requestOptions.cache, "no-store");
});

test("successful preflight marks the video available", async () => {
  const available = await checkVideoAvailability("/api/tasks/ready/download", async () => ({
    ok: true,
    status: 204,
  }));
  assert.equal(available, true);
});

test("preflight timeout falls back to unavailable", async () => {
  const available = await checkVideoAvailability(
    "/api/tasks/stalled/download",
    (_, { signal }) => new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), {
        once: true,
      });
    }),
    1,
  );
  assert.equal(available, false);
});

test("dubbed track is disabled with explicit cleaned hint when ttsStatus is MISSING", () => {
  assert.deepEqual(dubbedTrackState({ ttsStatus: "MISSING" }), {
    disabled: true,
    title: "配音视频已清理或不可用",
  });
  assert.deepEqual(dubbedTrackState({ ttsStatus: "SUCCESS" }), {
    disabled: false,
    title: "",
  });
  assert.equal(isVideoKnownMissing({ resourceStatus: "AVAILABLE", ttsStatus: "MISSING" }, "dubbed"), true);
  assert.equal(isVideoKnownMissing({ resourceStatus: "AVAILABLE", ttsStatus: "SUCCESS" }, "dubbed"), false);
});

test("dubbedTrackState localizes disabled titles when locale changes", () => {
  try {
    setLocale("en", { persist: false });
    assert.deepEqual(dubbedTrackState({ ttsStatus: "MISSING" }), {
      disabled: true,
      title: translate("配音视频已清理或不可用", "en"),
    });
    assert.deepEqual(dubbedTrackState({ ttsStatus: "FAILED" }), {
      disabled: true,
      title: translate("配音生成失败", "en"),
    });
    assert.deepEqual(dubbedTrackState({ ttsStatus: "FAILED", ttsError: "custom error" }), {
      disabled: true,
      title: "custom error",
    });
    assert.deepEqual(dubbedTrackState({ ttsStatus: "PENDING" }), {
      disabled: true,
      title: translate("配音尚未生成", "en"),
    });
  } finally {
    setLocale("zh-CN", { persist: false });
  }
});

test("preview empty and populated states localize cleanly in every supported locale without CJK leaks", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: false, status: 409 });
  try {
    state.view = "preview";

    // 1. Empty state across all locales
    state.tasks = [];
    state.previewId = null;
    for (const loc of Object.keys(UI_LOCALES)) {
      setLocale(loc, { persist: false });
      const listStats = collectNodeStats(listEl);
      const stageStats = collectNodeStats(stageEl);
      assert.ok(listStats.texts.join(" ").includes(translate("还没有成品", loc)), loc);
      assert.ok(stageStats.texts.join(" ").includes(translate("选择一个成品", loc)), loc);
      if (loc !== "zh-CN") {
        assert.equal(/[\u4e00-\u9fff]/.test(listStats.texts.join(" ")), false, `${loc} list empty leaked CJK`);
        assert.equal(/[\u4e00-\u9fff]/.test(stageStats.texts.join(" ")), false, `${loc} stage empty leaked CJK`);
      }
    }

    // 2. Populated state (including auto source language, hard/soft, needSubtitle=false, and missing resource)
    state.tasks = [
      {
        id: "t_ready",
        title: "Sample English Talk",
        status: "SUCCESS",
        sourceLang: "auto",
        targetLang: "zh-CN",
        mode: "bilingual",
        burn: "hard",
        needSubtitle: true,
        ttsStatus: "PENDING",
        resourceStatus: "AVAILABLE",
      },
      {
        id: "t_missing",
        title: "Missing Demo",
        status: "SUCCESS",
        sourceLang: "en",
        targetLang: "ja",
        mode: "translate",
        burn: "soft",
        needSubtitle: false,
        ttsStatus: "MISSING",
        resourceStatus: "MISSING",
      },
    ];

    for (const loc of Object.keys(UI_LOCALES)) {
      state.previewId = "t_ready";
      setLocale(loc, { persist: false });

      // Checking state
      const listStats = collectNodeStats(listEl);
      const checkingStats = collectNodeStats(stageEl);
      const allCheckingText = [
        ...listStats.texts,
        ...listStats.ariaLabels,
        ...checkingStats.texts,
        ...checkingStats.titles,
        ...checkingStats.ariaLabels,
      ].join(" | ");
      assert.ok(allCheckingText.includes(translate("正在确认带字幕视频", loc)), loc);
      assert.ok(allCheckingText.includes(translate("下载带字幕视频", loc)), loc);
      assert.ok(allCheckingText.includes(translate("打开文件夹", loc)), loc);
      assert.ok(allCheckingText.includes(translate("下载字幕", loc)), loc);
      assert.ok(allCheckingText.includes(translate("译文字幕（SRT）", loc)), loc);
      assert.ok(allCheckingText.includes(translate("译文字幕（VTT）", loc)), loc);
      assert.ok(allCheckingText.includes(translate("原文字幕（SRT）", loc)), loc);
      assert.ok(allCheckingText.includes(translate("原文字幕（VTT）", loc)), loc);
      assert.ok(allCheckingText.includes(translate("双语", loc)), loc);
      assert.ok(allCheckingText.includes(translate("硬字幕", loc)), loc);
      assert.ok(allCheckingText.includes(translate("视频轨道", loc)), loc);
      if (loc !== "zh-CN") {
        assert.equal(/[\u4e00-\u9fff]/.test(allCheckingText), false, `${loc} checking leaked CJK: ${allCheckingText}`);
      }

      // Missing state (needSubtitle=false -> falls back to source track and known missing)
      setPreviewId("t_missing");
      const missingStats = collectNodeStats(stageEl);
      const allMissingText = [
        ...missingStats.texts,
        ...missingStats.titles,
        ...missingStats.ariaLabels,
      ].join(" | ");
      assert.ok(allMissingText.includes(translate(VIDEO_MISSING_TITLE, loc)), loc);
      assert.ok(allMissingText.includes(translate("源视频不可用", loc)), loc);
      assert.ok(allMissingText.includes(translate("源视频文件可能已被清理或移动。", loc)), loc);
      assert.ok(allMissingText.includes(translate("该任务未生成字幕成品", loc)), loc);
      assert.ok(allMissingText.includes(translate("该任务未生成字幕", loc)), loc);
      assert.ok(allMissingText.includes(translate("配音视频已清理或不可用", loc)), loc);
      if (loc !== "zh-CN") {
        assert.equal(/[\u4e00-\u9fff]/.test(allMissingText), false, `${loc} missing leaked CJK: ${allMissingText}`);
      }
    }
  } finally {
    globalThis.fetch = originalFetch;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
    setLocale("zh-CN", { persist: false });
  }
});

test("changing locale while viewing preview immediately re-renders stage and list and localizes folder toasts", async () => {
  const originalFetch = globalThis.fetch;
  const originalOpenFolder = Api.openFolder;
  globalThis.fetch = async () => ({ ok: true, status: 204 });
  try {
    state.tasks = [
      {
        id: "t_live",
        title: "Demo Clip",
        status: "SUCCESS",
        sourceLang: "en",
        targetLang: "zh-CN",
        mode: "translate",
        burn: "hard",
        needSubtitle: true,
        ttsStatus: "SUCCESS",
        resourceStatus: "AVAILABLE",
      },
    ];
    state.previewId = "t_live";
    setLocale("zh-CN", { persist: false });
    setView("preview");

    const zhStage = collectNodeStats(stageEl).texts.join(" ");
    assert.ok(zhStage.includes("打开文件夹"));

    // Switch locale while staying on the same preview item (selKey unchanged)
    setLocale("en", { persist: false });
    const enList = collectNodeStats(listEl).texts.join(" ");
    const enStage = collectNodeStats(stageEl).texts.join(" ");
    assert.ok(enList.includes(translate("硬字幕", "en")));
    assert.ok(enStage.includes("Open folder") || enStage.includes(translate("打开文件夹", "en")));
    assert.ok(enStage.includes(translate("下载带字幕视频", "en")));
    assert.equal(/[\u4e00-\u9fff]/.test(`${enList} ${enStage}`), false);

    // Find the folder button in stageEl -> bar -> actions -> folder
    const stageNode = stageEl.children[0];
    const barNode = stageNode.children[1];
    const actionsNode = barNode.children[2];
    const folderBtn = actionsNode.children[0];

    Api.openFolder = async () => ({ ok: true });
    folderBtn.click();
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(toastEl.querySelector("span").textContent, translate("已打开任务文件夹", "en"));

    Api.openFolder = async () => { throw new Error(""); };
    folderBtn.click();
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(toastEl.querySelector("span").textContent, translate("打开文件夹失败", "en"));
  } finally {
    globalThis.fetch = originalFetch;
    Api.openFolder = originalOpenFolder;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
    setLocale("zh-CN", { persist: false });
  }
});

test("switching locale preserves mounted video element, playback state, and avoids re-checking availability", async () => {
  const originalFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => {
    fetchCalls += 1;
    return { ok: true, status: 204 };
  };
  try {
    state.tasks = [
      {
        id: "t_playing",
        title: "",
        status: "SUCCESS",
        sourceLang: "en",
        targetLang: "zh-CN",
        mode: "bilingual",
        burn: "hard",
        needSubtitle: true,
        ttsStatus: "MISSING",
        resourceStatus: "AVAILABLE",
      },
    ];
    state.previewId = "t_playing";
    setLocale("zh-CN", { persist: false });
    setView("preview");

    await new Promise((r) => setTimeout(r, 0));
    assert.equal(fetchCalls, 1);

    const stageNode = stageEl.children[0];
    const screenNode = stageNode.children[0];
    const barNode = stageNode.children[1];
    const actionsNode = barNode.children[2];
    const dlVideoBtn = actionsNode.children[1];
    const videoEl = screenNode.children[0];

    assert.equal(videoEl.tag, "video");
    assert.equal(videoEl.getAttribute("aria-label"), "成品视频");
    assert.equal(dlVideoBtn.disabled, false);

    // Simulate active playback and custom player settings
    videoEl.currentTime = 42.5;
    videoEl.paused = false;
    videoEl.playbackRate = 1.5;
    videoEl.volume = 0.65;
    videoEl.muted = false;
    const originalSrc = videoEl.src;

    // Switch locale while staying on preview
    setLocale("en", { persist: false });

    assert.equal(fetchCalls, 1, "locale switch must not re-run video availability check");
    assert.equal(stageEl.children[0], stageNode);
    assert.equal(stageNode.children[0], screenNode);
    assert.equal(screenNode.children[0], videoEl, "mounted <video> element must be preserved in place");
    assert.equal(videoEl.currentTime, 42.5);
    assert.equal(videoEl.paused, false);
    assert.equal(videoEl.playbackRate, 1.5);
    assert.equal(videoEl.volume, 0.65);
    assert.equal(videoEl.muted, false);
    assert.equal(videoEl.src, originalSrc);
    assert.equal(videoEl.getAttribute("aria-label"), translate("成品视频", "en"));
    assert.equal(dlVideoBtn.disabled, false);

    const enListStats = collectNodeStats(listEl);
    const enStageStats = collectNodeStats(stageEl);
    const allEnText = [
      ...enListStats.texts,
      ...enListStats.ariaLabels,
      ...enStageStats.texts,
      ...enStageStats.titles,
      ...enStageStats.ariaLabels,
    ].join(" | ");
    assert.ok(allEnText.includes(translate("成品视频", "en")));
    assert.ok(allEnText.includes(translate("视频轨道", "en")));
    assert.ok(allEnText.includes(translate("源视频", "en")));
    assert.ok(allEnText.includes(translate("带字幕视频", "en")));
    assert.ok(allEnText.includes(translate("配音视频", "en")));
    assert.ok(allEnText.includes(translate("配音视频已清理或不可用", "en")));
    assert.ok(allEnText.includes(translate("双语", "en")));
    assert.ok(allEnText.includes(translate("硬字幕", "en")));
    assert.ok(allEnText.includes(translate("打开文件夹", "en")));
    assert.ok(allEnText.includes(translate("下载带字幕视频", "en")));
    assert.ok(allEnText.includes(translate("下载字幕", "en")));
    assert.ok(allEnText.includes(translate("译文字幕（SRT）", "en")));
    assert.ok(allEnText.includes(translate("译文字幕（VTT）", "en")));
    assert.ok(allEnText.includes(translate("原文字幕（SRT）", "en")));
    assert.ok(allEnText.includes(translate("原文字幕（VTT）", "en")));
    assert.equal(/[\u4e00-\u9fff]/.test(allEnText), false, `en leaked CJK: ${allEnText}`);

    // Switch locale while away from preview, then return — player must still be preserved and copy updated
    setView("tasks");
    setLocale("fr", { persist: false });
    setView("preview");

    assert.equal(fetchCalls, 1, "returning to preview after locale change must not re-run availability check");
    assert.equal(screenNode.children[0], videoEl, "returning to preview must keep the same <video> element");
    assert.equal(videoEl.currentTime, 42.5);
    assert.equal(videoEl.paused, false);
    assert.equal(videoEl.getAttribute("aria-label"), translate("成品视频", "fr"));
    const frStageStats = collectNodeStats(stageEl);
    const allFrText = [
      ...frStageStats.texts,
      ...frStageStats.titles,
      ...frStageStats.ariaLabels,
    ].join(" | ");
    assert.ok(allFrText.includes(translate("打开文件夹", "fr")));
    assert.ok(allFrText.includes(translate("下载带字幕视频", "fr")));
    assert.ok(allFrText.includes(translate("原文字幕（VTT）", "fr")));
    assert.equal(/[\u4e00-\u9fff]/.test(allFrText), false, `fr leaked CJK: ${allFrText}`);
  } finally {
    globalThis.fetch = originalFetch;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
    setLocale("zh-CN", { persist: false });
  }
});

test("switching locale updates unavailable fallback copy in place without re-checking availability", async () => {
  const originalFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => {
    fetchCalls += 1;
    return { ok: false, status: 409 };
  };
  try {
    state.tasks = [
      {
        id: "t_unavail",
        title: "Unavailable Clip",
        status: "SUCCESS",
        sourceLang: "en",
        targetLang: "zh-CN",
        mode: "translate",
        burn: "soft",
        needSubtitle: true,
        ttsStatus: "PENDING",
        resourceStatus: "AVAILABLE",
      },
    ];
    state.previewId = "t_unavail";
    setLocale("zh-CN", { persist: false });
    setView("preview");

    await new Promise((r) => setTimeout(r, 0));
    assert.equal(fetchCalls, 1);

    const stageNode = stageEl.children[0];
    const barNode = stageNode.children[1];
    const dlVideoBtn = barNode.children[2].children[1];
    assert.equal(dlVideoBtn.disabled, true);
    assert.ok(dlVideoBtn.className.includes("btn--ghost"));

    setLocale("en", { persist: false });
    assert.equal(fetchCalls, 1, "locale switch on unavailable fallback must not re-run availability check");
    assert.equal(stageEl.children[0], stageNode);
    assert.equal(dlVideoBtn.disabled, true);
    assert.ok(dlVideoBtn.className.includes("btn--ghost"));

    const enStageStats = collectNodeStats(stageEl);
    const allEnText = [
      ...enStageStats.texts,
      ...enStageStats.titles,
      ...enStageStats.ariaLabels,
    ].join(" | ");
    assert.ok(allEnText.includes(translate(VIDEO_MISSING_TITLE, "en")));
    assert.ok(allEnText.includes(translate("带字幕视频不可用", "en")));
    assert.ok(allEnText.includes(translate("带字幕视频文件可能已被清理或移动。", "en")));
    assert.ok(allEnText.includes(translate("请返回任务页重新处理后，再回来预览。", "en")));
    assert.equal(/[\u4e00-\u9fff]/.test(allEnText), false, `unavailable fallback leaked CJK: ${allEnText}`);
  } finally {
    globalThis.fetch = originalFetch;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
    setLocale("zh-CN", { persist: false });
  }
});

test("subtitle export options cover translated/original SRT and VTT URLs", () => {
  assert.deepEqual(
    SUBTITLE_EXPORT_OPTIONS.map(({ locale, format }) => `${locale}:${format}`),
    ["translated:srt", "translated:vtt", "original:srt", "original:vtt"],
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[0]),
    "http://localhost:8000/api/tasks/task_99/subtitle",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[1]),
    "http://localhost:8000/api/tasks/task_99/subtitle?format=vtt",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[2]),
    "http://localhost:8000/api/tasks/task_99/subtitle?locale=original",
  );
  assert.equal(
    subtitleExportUrl("task_99", SUBTITLE_EXPORT_OPTIONS[3]),
    "http://localhost:8000/api/tasks/task_99/subtitle?locale=original&format=vtt",
  );
});

test("desktop preview routes all 4 subtitle variants through native export bridge without window.open fallback", async () => {
  const originalFetch = globalThis.fetch;
  const originalOpen = globalThis.window.open;
  const prevDesktop = globalThis.window.SUBTRANS_DESKTOP;
  const prevWebkit = globalThis.window.webkit;
  const desktopMessages = [];
  const openedUrls = [];

  globalThis.fetch = async () => ({ ok: true, status: 204 });
  globalThis.window.open = (url, target) => {
    openedUrls.push([url, target]);
    return {};
  };
  globalThis.window.SUBTRANS_DESKTOP = { enabled: true };
  globalThis.window.webkit = {
    messageHandlers: {
      desktop: {
        postMessage(payload) {
          desktopMessages.push(payload);
        },
      },
    },
  };

  try {
    state.tasks = [
      {
        id: "task_desktop_sub",
        title: "Desktop Export Demo",
        status: "SUCCESS",
        sourceLang: "en",
        targetLang: "zh-CN",
        mode: "bilingual",
        burn: "hard",
        needSubtitle: true,
        ttsStatus: "PENDING",
        resourceStatus: "AVAILABLE",
      },
    ];
    state.previewId = "task_desktop_sub";
    setLocale("zh-CN", { persist: false });
    setView("preview");

    const stageNode = stageEl.children[0];
    const barNode = stageNode.children[1];
    const actionsNode = barNode.children[2];
    const menuWrap = actionsNode.children[2];
    const [trigger, menu] = menuWrap.children;

    assert.equal(menu.children.length, 4);
    for (const item of menu.children) {
      trigger.click();
      assert.equal(menu.hidden, false);
      item.click();
      assert.equal(menu.hidden, true);
    }

    assert.deepEqual(desktopMessages, [
      { action: "export", taskId: "task_desktop_sub", kind: "subtitle" },
      { action: "export", taskId: "task_desktop_sub", kind: "subtitle", format: "vtt" },
      { action: "export", taskId: "task_desktop_sub", kind: "subtitle", locale: "original" },
      { action: "export", taskId: "task_desktop_sub", kind: "subtitle", locale: "original", format: "vtt" },
    ]);
    assert.deepEqual(openedUrls, [], "desktop mode must never fall back to window.open for any subtitle variant");

    // In browser mode (non-desktop), all 4 subtitle variants fall back to window.open with the matching URL
    globalThis.window.SUBTRANS_DESKTOP = { enabled: false };
    for (const item of menu.children) {
      item.click();
    }
    assert.deepEqual(openedUrls, [
      ["http://localhost:8000/api/tasks/task_desktop_sub/subtitle", "_blank"],
      ["http://localhost:8000/api/tasks/task_desktop_sub/subtitle?format=vtt", "_blank"],
      ["http://localhost:8000/api/tasks/task_desktop_sub/subtitle?locale=original", "_blank"],
      ["http://localhost:8000/api/tasks/task_desktop_sub/subtitle?locale=original&format=vtt", "_blank"],
    ]);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.window.open = originalOpen;
    if (prevDesktop === undefined) delete globalThis.window.SUBTRANS_DESKTOP;
    else globalThis.window.SUBTRANS_DESKTOP = prevDesktop;
    if (prevWebkit === undefined) delete globalThis.window.webkit;
    else globalThis.window.webkit = prevWebkit;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
    setLocale("zh-CN", { persist: false });
  }
});

const defaults = { currentTime: 0, volume: 1, muted: false, playbackRate: 1 };
const custom = { currentTime: 42.5, volume: 0.45, muted: true, playbackRate: 1.5 };

function assertPlayback(video, expected) {
  assert.equal(video.tag, "video");
  for (const [key, value] of Object.entries(expected)) {
    assert.equal(video[key], value, key);
  }
}

async function screenContent() {
  await new Promise((resolve) => setImmediate(resolve));
  return stageEl.children[0].children[0].children[0];
}

async function startPreview(t) {
  const originalFetch = globalThis.fetch;
  const createElement = document.createElement;
  t.after(() => {
    globalThis.fetch = originalFetch;
    document.createElement = createElement;
    state.tasks = [];
    state.previewId = null;
    state.view = "tasks";
  });
  globalThis.fetch = async () => ({ ok: true });
  document.createElement = (tag) => {
    const node = makeElement(tag);
    if (tag === "video") Object.assign(node, defaults, { paused: true, readyState: 0 });
    return node;
  };
  initPreview();
  state.tasks = ["first", "second"].map((id) => ({
    id, title: id, status: "SUCCESS", ttsStatus: "SUCCESS", targetLang: "en", burn: "hard",
  }));
  state.previewId = "first";
  setView("preview");
  const video = await screenContent();
  assertPlayback(video, defaults);
  return Object.assign(video, custom);
}

function fire(node, type, target = node) {
  for (const listener of node.listeners[type] || []) listener({ target });
}

function switchTrack(track) {
  const tracks = stageEl.children[0].children[1].children[1].children[0];
  const button = tracks.children.find((item) => item.dataset.track === track);
  button.closest = (selector) => selector === "[data-track]" ? button : null;
  fire(tracks, "click", button);
  return screenContent();
}

test("track switch restores playback after metadata and tolerates denied playback", async (t) => {
  const original = await startPreview(t);
  original.paused = false;
  const source = await switchTrack("source");
  assert.notEqual(source, original);
  assertPlayback(source, defaults);
  let plays = 0;
  source.play = async () => { plays++; throw new Error("Playback denied"); };
  fire(source, "loadedmetadata");
  assertPlayback(source, custom);
  assert.equal(plays, 1);
});

test("changing tasks discards playback even when a track is still loading", async (t) => {
  await startPreview(t);
  const pending = await switchTrack("source");
  setPreviewId("second");
  const next = await screenContent();
  fire(pending, "loadedmetadata");
  fire(next, "loadedmetadata");
  assertPlayback(pending, defaults);
  assertPlayback(next, defaults);
  setPreviewId("first");
  const back = await screenContent();
  fire(back, "loadedmetadata");
  assertPlayback(back, defaults);
});

test("rapid track changes ignore late metadata and keep the original position", async (t) => {
  await startPreview(t);
  const source = await switchTrack("source");
  const dubbed = await switchTrack("dubbed");
  fire(source, "loadedmetadata");
  assertPlayback(source, defaults);
  assertPlayback(dubbed, defaults);
  fire(dubbed, "loadedmetadata");
  assertPlayback(dubbed, custom);
});

test("failed preflight and video errors preserve the last usable playback state", async (t) => {
  await startPreview(t);
  globalThis.fetch = async () => ({ ok: false });
  assert.equal((await switchTrack("source")).className, "stage__missing");
  globalThis.fetch = async () => ({ ok: true });
  const failed = await switchTrack("dubbed");
  fire(failed, "error");
  fire(failed, "loadedmetadata");
  assertPlayback(failed, defaults);
  const back = await switchTrack("subtitled");
  fire(back, "loadedmetadata");
  assertPlayback(back, custom);
});

test("shorter tracks clamp time and subsequent switches ignore non-finite time", async (t) => {
  await startPreview(t);
  const source = await switchTrack("source");
  source.duration = 12;
  fire(source, "loadedmetadata");
  assertPlayback(source, { ...custom, currentTime: 12 });
  source.currentTime = NaN;
  const dubbed = await switchTrack("dubbed");
  fire(dubbed, "loadedmetadata");
  assertPlayback(dubbed, { ...custom, currentTime: 0 });
});

test("unchanged artifact rows retain DOM identity until visible data changes", async (t) => {
  await startPreview(t);
  const rows = [...listEl.children];
  state.tasks = state.tasks.map((task) => ({ ...task, progress: 100 }));
  setPreviewId(state.previewId);
  rows.forEach((row, index) => assert.equal(listEl.children[index], row));
  state.tasks[1].title = "Updated";
  setPreviewId(state.previewId);
  assert.match(listEl.children[1].innerHTML, /Updated/);
});

test("stale selection highlights the first remaining artifact shown on stage", async (t) => {
  await startPreview(t);
  state.tasks.shift();
  setPreviewId(state.previewId);
  assert.equal(state.previewId, "first");
  assert.equal(listEl.children[0].dataset.id, "second");
  assert.match(listEl.children[0].className, /\bis-active\b/);
  assert.equal((await screenContent()).getAttribute("aria-label"), "second");
});
