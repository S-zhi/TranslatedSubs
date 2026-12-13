import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
};

const {
  findActiveIndex,
  seekToEntry,
  shouldLoopRestart,
  createEditorPlayerController,
} = await import("../js/ui-editor-player.js");

test("findActiveIndex handles empty, out-of-range, gap, boundary, and large entry lists", () => {
  assert.equal(findActiveIndex([], 1), -1);
  assert.equal(findActiveIndex([{ start: 1, end: 2 }], -0.5), -1);

  const entries = [
    { start: 1.0, end: 3.0 },
    { start: 3.0, end: 5.0 },
    { start: 7.5, end: 10.0 },
  ];

  assert.equal(findActiveIndex(entries, 0.5), -1);
  assert.equal(findActiveIndex(entries, 1.0), 0);
  assert.equal(findActiveIndex(entries, 2.2), 0);
  assert.equal(findActiveIndex(entries, 3.0), 1);
  assert.equal(findActiveIndex(entries, 5.0), -1);
  assert.equal(findActiveIndex(entries, 6.2), -1);
  assert.equal(findActiveIndex(entries, 7.5), 2);
  assert.equal(findActiveIndex(entries, 10.0), -1);
  assert.equal(findActiveIndex(entries, 25.0), -1);

  const large = Array.from({ length: 3000 }, (_, i) => ({
    start: i * 2,
    end: i * 2 + 1.5,
  }));
  assert.equal(findActiveIndex(large, 1999 * 2 + 0.5), 1999);
  assert.equal(findActiveIndex(large, 1999 * 2 + 1.8), -1);
});

test("seekToEntry sets currentTime and triggers play cleanly", () => {
  let played = 0;
  const video = {
    currentTime: 0,
    play() {
      played += 1;
      return Promise.reject(new Error("autoplay blocked"));
    },
  };

  assert.equal(seekToEntry(video, { start: 12.4, end: 15 }), true);
  assert.equal(video.currentTime, 12.4);
  assert.equal(played, 1);

  assert.equal(seekToEntry(null, { start: 1 }), false);
  assert.equal(seekToEntry(video, { start: NaN }), false);
});

test("shouldLoopRestart returns loop start once currentTime reaches end", () => {
  const entry = { start: 4.5, end: 7.2 };
  assert.equal(shouldLoopRestart(5.0, entry), null);
  assert.equal(shouldLoopRestart(7.2, entry), 4.5);
  assert.equal(shouldLoopRestart(8.0, entry), 4.5);
  assert.equal(shouldLoopRestart(8.0, null), null);
});

function makeMockNode(tag = "div") {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  return {
    tagName: tag.toUpperCase(),
    className: "",
    hidden: false,
    disabled: false,
    value: "",
    textContent: "",
    children: [],
    paused: true,
    currentTime: 0,
    src: "",
    classList: {
      add(...n) { n.forEach((x) => classes.add(x)); },
      remove(...n) { n.forEach((x) => classes.delete(x)); },
      toggle(n, force) {
        if (force === undefined) {
          if (classes.has(n)) classes.delete(n); else classes.add(n);
        } else if (force) classes.add(n); else classes.delete(n);
      },
      contains(n) { return classes.has(n); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) fn(event);
    },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    append(...nodes) { this.children.push(...nodes); },
    querySelector() { return null; },
    play() { this.paused = false; return Promise.resolve(); },
    pause() { this.paused = true; },
  };
}

test("createEditorPlayerController links seek, timeupdate highlight, loop, and keyboard shortcuts", async (t) => {
  const docListeners = {};
  const prevDoc = globalThis.document;
  const prevFetch = globalThis.fetch;
  const prevRaf = globalThis.requestAnimationFrame;

  globalThis.document = {
    createElement(tag) { return makeMockNode(tag); },
    addEventListener(type, fn) {
      docListeners[type] = docListeners[type] || [];
      docListeners[type].push(fn);
    },
  };
  globalThis.requestAnimationFrame = (fn) => fn();
  globalThis.fetch = async () => ({ ok: true });

  const panelEl = makeMockNode("aside");
  const stageEl = makeMockNode("div");
  const captionEl = makeMockNode("div");
  const playBtn = makeMockNode("button");
  const prevBtn = makeMockNode("button");
  const nextBtn = makeMockNode("button");
  const followBtn = makeMockNode("button");
  const loopBtn = makeMockNode("button");
  const trackSelect = makeMockNode("select");
  trackSelect.value = "video";

  const entries = [
    { start: 0, end: 2.0, original: "One", translated: "一" },
    { start: 2.5, end: 5.0, original: "Two", translated: "二" },
    { start: 6.0, end: 8.0, original: "Three", translated: "三" },
  ];
  const activeEvents = [];
  const loopEvents = [];

  try {
    const ctrl = createEditorPlayerController({
      panelEl,
      stageEl,
      captionEl,
      playBtn,
      prevBtn,
      nextBtn,
      followBtn,
      loopBtn,
      trackSelect,
      isActiveView: () => true,
      getEntries: () => entries,
      onActiveChange: (idx, opts) => activeEvents.push({ idx, follow: opts.follow }),
      onLoopChange: (idx) => loopEvents.push(idx),
    });

    await ctrl.loadTask({ id: "task_1", needSubtitle: true, resourceStatus: "READY" });
    const video = stageEl.children[0];
    assert.equal(video.tagName, "VIDEO");

    // 点击跳转到第 2 条
    assert.equal(ctrl.seekToIndex(1, { autoplay: true }), true);
    assert.equal(video.currentTime, 2.5);
    assert.equal(activeEvents.at(-1).idx, 1);

    // 播放时间推进到第 3 条区间，自动高亮
    video.currentTime = 6.4;
    video.dispatch("timeupdate");
    assert.equal(activeEvents.at(-1).idx, 2);
    assert.match(captionEl.textContent, /#3 · 三/);

    // 开启第 2 条单句循环，超过 end 自动跳回 start
    ctrl.toggleLoop(1);
    assert.equal(loopEvents.at(-1), 1);
    assert.equal(video.currentTime, 2.5);
    video.currentTime = 5.1;
    video.dispatch("timeupdate");
    assert.equal(video.currentTime, 2.5);

    // 快捷键 [ / ] / Space / Escape
    for (const fn of docListeners.keydown || []) {
      fn({ key: "]", target: { tagName: "DIV" }, preventDefault() {} });
    }
    assert.equal(ctrl.getState().activeIndex, 2);
    assert.equal(video.currentTime, 6.0);

    // 焦点在 TEXTAREA 内时忽略快捷键
    for (const fn of docListeners.keydown || []) {
      fn({ key: "[", target: { tagName: "TEXTAREA" }, preventDefault() {} });
    }
    assert.equal(ctrl.getState().activeIndex, 2);

    // Escape 退出跟随与单句循环
    ctrl.toggleLoop(2);
    for (const fn of docListeners.keydown || []) {
      fn({ key: "Escape", target: { tagName: "DIV" }, preventDefault() {} });
    }
    assert.equal(ctrl.getState().followEnabled, false);
    assert.equal(ctrl.getState().loopIndex, -1);
  } finally {
    globalThis.document = prevDoc;
    globalThis.fetch = prevFetch;
    globalThis.requestAnimationFrame = prevRaf;
    t.mock.reset();
  }
});
