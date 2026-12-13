import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.window = {
  APP_CONFIG: {
    USE_MOCK: false,
    API_BASE_URL: "http://localhost:8000",
    API_TIMEOUT_MS: 15000,
  },
  localStorage: {
    getItem() { return null; },
    setItem() {},
  },
};

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add(...names) { for (const n of names) set.add(n); },
    remove(...names) { for (const n of names) set.delete(n); },
    toggle(name, force) {
      if (force === undefined) {
        if (set.has(name)) { set.delete(name); return false; }
        set.add(name);
        return true;
      }
      if (force) set.add(name);
      else set.delete(name);
      return Boolean(force);
    },
    contains(name) { return set.has(name); },
  };
}

function makeElement(tag = "div", id = "") {
  const listeners = {};
  const attrs = {};
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    classList: makeClassList(),
    dataset: {},
    style: {},
    hidden: false,
    disabled: false,
    value: "",
    textContent: "",
    title: "",
    scrollHeight: 40,
    children: [],
    _innerHTML: "",
    _queryMap: {},
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startMatch = this._innerHTML.match(/data-field="start"[^>]*value="([^"]*)"/);
        const endMatch = this._innerHTML.match(/data-field="end"[^>]*value="([^"]*)"/);
        const startInput = makeElement("input");
        startInput.value = startMatch ? startMatch[1] : "00:00.000";
        const endInput = makeElement("input");
        endInput.value = endMatch ? endMatch[1] : "00:01.000";
        const originalText = makeElement("textarea");
        originalText.dataset.locale = "original";
        originalText.className = "subrow__text";
        const translatedText = makeElement("textarea");
        translatedText.dataset.locale = "translated";
        translatedText.className = "subrow__text";
        this._queryMap = {
          '[data-field="start"]': startInput,
          '[data-field="end"]': endInput,
          '[data-locale="original"]': originalText,
          '[data-locale="translated"]': translatedText,
        };
        this._textareas = [originalText, translatedText];
      }
    },
    get innerHTML() {
      return this._innerHTML;
    },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) {
        await fn(event);
      }
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    closest(selector) {
      if (selector === ".editor") return el._editorRoot || null;
      return null;
    },
    querySelector(selector) {
      if (this._queryMap[selector]) return this._queryMap[selector];
      if (selector === "i") return this._icon || (this._icon = makeElement("i"));
      if (selector === ".sr-only") return this._sr || (this._sr = makeElement("span"));
      if (selector === "span") return this._span || (this._span = makeElement("span"));
      return null;
    },
    querySelectorAll(selector) {
      if (selector === ".subrow__text") return this._textareas || [];
      if (selector === ".subrow") return this.children.filter((c) => c.className.includes("subrow"));
      if (selector === "[data-op]") return [];
      return [];
    },
    scrollIntoView() {},
    get lastElementChild() {
      return this.children[this.children.length - 1] || null;
    },
  };
  return el;
}

function setupEditorDom() {
  const editorRoot = makeElement("div");
  const railEl = makeElement("aside");
  railEl._editorRoot = editorRoot;

  const burnModeSelect = makeElement("select", "editorBurnMode");
  const hardOpt = makeElement("option");
  hardOpt.value = "hard";
  hardOpt.textContent = "硬字幕";
  const softOpt = makeElement("option");
  softOpt.value = "soft";
  softOpt.textContent = "软字幕";
  burnModeSelect.append(hardOpt, softOpt);
  burnModeSelect.options = burnModeSelect.children;

  const nodes = {
    "#editorList": makeElement("div", "editorList"),
    "#editorHint": makeElement("span", "editorHint"),
    "#editorRailToggle": makeElement("button", "editorRailToggle"),
    "#editorTitle": makeElement("h2", "editorTitle"),
    "#editorSub": makeElement("span", "editorSub"),
    "#editorActions": makeElement("div", "editorActions"),
    "#editorVersionSelect": makeElement("select", "editorVersionSelect"),
    "#editorVersion": makeElement("input", "editorVersion"),
    "#editorBurnMode": burnModeSelect,
    "#editorSubs": makeElement("div", "editorSubs"),
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": makeElement("button", "editorSave"),
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };

  globalThis.document = {
    title: "字幕编辑",
    querySelector(selector) {
      return nodes[selector] || null;
    },
    createElement(tag) {
      return makeElement(tag);
    },
  };
  globalThis.requestAnimationFrame = (fn) => fn();

  return nodes;
}

setupEditorDom();
const { state, setEditorDirty } = await import("../js/store.js");
const { Api, MockApi } = await import("../js/api.js");
const {
  initEditor,
  normalizeBurnMode,
  buildReburnConfirmMessage,
} = await import("../js/ui-editor.js");

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeSubDoc(taskId, burn = "hard") {
  return {
    taskId,
    title: `Task ${taskId}`,
    burn,
    hasOriginal: true,
    hasTranslated: true,
    original: [{ id: `${taskId}_o1`, index: 1, start: 0, end: 1.5, text: "Hello" }],
    translated: [{ id: `${taskId}_t1`, index: 1, start: 0, end: 1.5, text: "你好" }],
    currentVersion: null,
    versions: [],
  };
}

test("normalizeBurnMode and buildReburnConfirmMessage handle dirty, mode, and libass hints", () => {
  assert.equal(normalizeBurnMode("soft", "hard"), "soft");
  assert.equal(normalizeBurnMode("hard", "soft"), "hard");
  assert.equal(normalizeBurnMode("unknown", "soft"), "soft");
  assert.equal(normalizeBurnMode(undefined, undefined), "hard");

  const dirtyHard = buildReburnConfirmMessage({ dirty: true, mode: "hard", hardBurnSupported: true });
  assert.match(dirtyHard, /检测到未保存的字幕修改，是否先保存覆盖当前字幕再以硬字幕重新烧录/);
  assert.doesNotMatch(dirtyHard, /libass/);

  const dirtySoft = buildReburnConfirmMessage({ dirty: true, mode: "soft", hardBurnSupported: false });
  assert.match(dirtySoft, /先保存覆盖当前字幕再以软字幕重新烧录/);
  assert.doesNotMatch(dirtySoft, /libass/);

  const cleanNoLibass = buildReburnConfirmMessage({ dirty: false, mode: "hard", hardBurnSupported: false });
  assert.match(cleanNoLibass, /基于当前 translated\.srt 以硬字幕重新烧录/);
  assert.match(cleanNoLibass, /未检测到 libass/);
});

test("editor reburn intercepts dirty edits, force-overwrites main srt ignoring version input, and passes burn mode", async (t) => {
  const nodes = setupEditorDom();
  const saveCalls = [];
  const reburnCalls = [];
  const confirms = [];
  let confirmResult = true;
  let failNextSave = false;

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = (msg) => {
    confirms.push(msg);
    return confirmResult;
  };

  t.mock.method(Api, "getRuntimeReadiness", async () => ({
    ok: true,
    capabilities: { hard_burn: true },
  }));
  t.mock.method(Api, "getSubtitles", async (taskId) => makeSubDoc(taskId, taskId === "t2" ? "soft" : "hard"));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    saveCalls.push({ taskId, ...payload });
    if (failNextSave) {
      failNextSave = false;
      throw new Error("磁盘写入失败");
    }
    const items = payload.documents.map((doc) => ({
      ok: true,
      taskId,
      locale: doc.locale,
      path: payload.version ? `${doc.locale}.${payload.version}.srt` : `${doc.locale}.srt`,
      count: doc.entries.length,
    }));
    return {
      ok: true,
      taskId,
      items,
      count: items.reduce((sum, item) => sum + item.count, 0),
    };
  });
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnCalls.push({ taskId, payload });
    const mode = payload?.mode || "hard";
    return {
      ok: true,
      taskId,
      mode,
      outputPath: mode === "soft" ? "output_soft.mp4" : "output_hard.mp4",
    };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t1", title: "Task 1", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Task 2", status: "SUCCESS", targetLang: "zh-CN", burn: "soft", needSubtitle: true },
    ];
    initEditor();
    await flush();

    // 默认跟随任务 t1 的 burn="hard"
    assert.equal(nodes["#editorBurnMode"].value, "hard");

    // 1. 无未保存修改时，切换为 soft 后直接重烧（不调 saveSubtitlesBatch）
    nodes["#editorBurnMode"].value = "soft";
    await nodes["#editorBurnMode"].dispatch("change");
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(saveCalls.length, 0);
    assert.deepEqual(reburnCalls, [{ taskId: "t1", payload: { mode: "soft" } }]);
    assert.match(confirms[0], /以软字幕重新烧录/);
    assert.match(nodes["#toast"].querySelector("span").textContent, /output_soft\.mp4（soft）/);

    // 2. 有未保存修改时，即使版本号输入框填了 v9，取消 confirm 不保存也不重烧
    const row = nodes["#editorSubs"].children[0];
    const translatedArea = row.querySelector('[data-locale="translated"]');
    translatedArea.value = "你好（已修改）";
    await translatedArea.dispatch("input");
    nodes["#editorVersion"].value = "v9";
    assert.equal(state.editorDirty, true);
    assert.equal(nodes["#editorSave"].classList.contains("btn--accent"), true);

    confirmResult = false;
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(saveCalls.length, 0);
    assert.equal(reburnCalls.length, 1);
    assert.equal(state.editorDirty, true);

    // 3. 保存失败时中止烧录，保留 dirty 与按钮可用状态
    confirmResult = true;
    failNextSave = true;
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(saveCalls.length, 1);
    assert.equal(reburnCalls.length, 1);
    assert.equal(nodes["#editorReburn"].disabled, false);
    assert.equal(nodes["#editorBurnMode"].disabled, false);
    assert.equal(state.editorDirty, true);
    assert.match(nodes["#toast"].querySelector("span").textContent, /磁盘写入失败/);

    // 4. 确认重烧：强制以 version=null 批量覆盖保存双轨后再触发 reburnSubtitles
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(saveCalls.length, 2);
    assert.equal(saveCalls[1].taskId, "t1");
    assert.equal(saveCalls[1].version, null);
    assert.deepEqual(
      saveCalls[1].documents.map((doc) => doc.locale),
      ["original", "translated"],
    );
    assert.equal(saveCalls[1].documents[1].entries[0].text, "你好（已修改）");
    assert.deepEqual(reburnCalls[1], { taskId: "t1", payload: { mode: "soft" } });
    assert.equal(state.editorDirty, false);
    assert.equal(nodes["#editorSave"].classList.contains("btn--ghost"), true);

    // 5. 即使 dirty === false，存在非法时间输入时直接拦截（不弹 confirm、不保存、不烧录）
    const endInput = row.querySelector('[data-field="end"]');
    endInput.value = "00:00.000";
    await endInput.dispatch("change");
    // 设 start > end
    const startInput = row.querySelector('[data-field="start"]');
    startInput.value = "00:05.000";
    await startInput.dispatch("change");
    const confirmCountBeforeInvalid = confirms.length;
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(confirms.length, confirmCountBeforeInvalid);
    assert.equal(saveCalls.length, 2);
    assert.equal(reburnCalls.length, 2);
    assert.match(nodes["#toast"].querySelector("span").textContent, /存在非法时间，请修正后再重新烧录/);

    // 修复时间并清空 dirty，切换任务 t2 时模式选择器跟随 t2 的 burn="soft"
    startInput.value = "00:00.000";
    endInput.value = "00:01.500";
    await endInput.dispatch("change");
    await nodes["#editorSave"].dispatch("click");
    const t2Button = nodes["#editorList"].children[1];
    await t2Button.dispatch("click");
    await flush();
    assert.equal(nodes["#editorBurnMode"].value, "soft");
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});

test("dirty reburn stays bound to original task A when switching to task B while save is pending", async (t) => {
  const nodes = setupEditorDom();
  const saveCalls = [];
  const reburnCalls = [];
  const saveA = deferred();
  const reburnA = deferred();

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = () => true;

  t.mock.method(Api, "getRuntimeReadiness", async () => ({
    ok: true,
    capabilities: { hard_burn: true },
  }));
  t.mock.method(Api, "getSubtitles", async (taskId) => makeSubDoc(taskId, "hard"));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    saveCalls.push({ taskId, ...payload });
    if (taskId === "t1") {
      return saveA.promise;
    }
    const items = payload.documents.map((doc) => ({
      ok: true,
      taskId,
      locale: doc.locale,
      path: `${doc.locale}.srt`,
      count: doc.entries.length,
    }));
    return {
      ok: true,
      taskId,
      items,
      count: items.reduce((sum, item) => sum + item.count, 0),
    };
  });
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnCalls.push({ taskId, payload });
    if (taskId === "t1") {
      return reburnA.promise;
    }
    return { ok: true, taskId, mode: payload?.mode || "hard", outputPath: "output_hard.mp4" };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t1", title: "Task A", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Task B", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
    ];
    initEditor();
    await flush();

    // 在任务 A 中修改译文并选择 soft 模式触发 dirty reburn
    nodes["#editorBurnMode"].value = "soft";
    await nodes["#editorBurnMode"].dispatch("change");
    const rowA = nodes["#editorSubs"].children[0];
    const translatedA = rowA.querySelector('[data-locale="translated"]');
    translatedA.value = "任务 A 的新译文";
    await translatedA.dispatch("input");
    assert.equal(state.editorDirty, true);

    const reburnTaskAPromise = nodes["#editorReburn"].dispatch("click");
    await flush();

    // 保存请求已针对 t1 发出，且尚未触发烧录
    assert.equal(saveCalls.length, 1);
    assert.equal(saveCalls[0].taskId, "t1");
    assert.equal(saveCalls[0].version, null);
    assert.equal(saveCalls[0].documents[1].entries[0].text, "任务 A 的新译文");
    assert.equal(reburnCalls.length, 0);

    // 在 t1 保存挂起期间切换到任务 B，并修改任务 B 的译文使其进入 dirty
    const taskBButton = nodes["#editorList"].children[1];
    await taskBButton.dispatch("click");
    await flush();

    assert.equal(nodes["#editorTitle"].textContent, "Task B");
    assert.equal(nodes["#editorBurnMode"].value, "hard");
    assert.equal(nodes["#editorSave"].disabled, false);
    assert.equal(nodes["#editorReburn"].disabled, false);
    assert.equal(nodes["#editorBurnMode"].disabled, false);
    assert.equal(state.editorDirty, false);

    const rowB = nodes["#editorSubs"].children[0];
    const translatedB = rowB.querySelector('[data-locale="translated"]');
    translatedB.value = "任务 B 的未保存草稿";
    await translatedB.dispatch("input");
    assert.equal(state.editorDirty, true);

    // 此时让任务 A 的保存完成：必须仅烧录任务 A（使用 A 的 soft 模式），绝不能烧录 B 或清掉 B 的 dirty/UI
    saveA.resolve({
      ok: true,
      taskId: "t1",
      items: [
        { ok: true, taskId: "t1", locale: "original", path: "original.srt", count: 1 },
        { ok: true, taskId: "t1", locale: "translated", path: "translated.srt", count: 1 },
      ],
      count: 2,
    });
    await flush();

    assert.deepEqual(reburnCalls, [{ taskId: "t1", payload: { mode: "soft" } }]);
    assert.equal(nodes["#editorTitle"].textContent, "Task B");
    assert.equal(nodes["#editorBurnMode"].value, "hard");
    assert.equal(state.editorDirty, true);
    assert.equal(nodes["#editorSave"].disabled, false);
    assert.equal(nodes["#editorReburn"].disabled, false);
    assert.equal(nodes["#editorBurnMode"].disabled, false);

    // 完成任务 A 的烧录后，任务 B 的状态与控件依然保持不受影响
    reburnA.resolve({ ok: true, taskId: "t1", mode: "soft", outputPath: "output_soft.mp4" });
    await reburnTaskAPromise;

    assert.deepEqual(reburnCalls, [{ taskId: "t1", payload: { mode: "soft" } }]);
    assert.equal(nodes["#editorTitle"].textContent, "Task B");
    assert.equal(nodes["#editorBurnMode"].value, "hard");
    assert.equal(state.editorDirty, true);
    assert.equal(nodes["#editorSave"].disabled, false);
    assert.equal(nodes["#editorReburn"].disabled, false);
    assert.equal(nodes["#editorBurnMode"].disabled, false);
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});

test("reburn aborts before confirm if task changes while runtime readiness is pending", async (t) => {
  const nodes = setupEditorDom();
  const readiness = deferred();
  const confirms = [];
  const saveCalls = [];
  const reburnCalls = [];

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = (msg) => {
    confirms.push(msg);
    return true;
  };

  t.mock.method(Api, "getRuntimeReadiness", async () => readiness.promise);
  t.mock.method(Api, "getSubtitles", async (taskId) => makeSubDoc(taskId, taskId === "t2" ? "soft" : "hard"));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, payload) => {
    saveCalls.push({ taskId, ...payload });
    return { ok: true, taskId, items: [], count: 0 };
  });
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnCalls.push({ taskId, payload });
    return { ok: true, taskId, mode: payload?.mode || "hard", outputPath: "output_hard.mp4" };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t1", title: "Task A", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Task B", status: "SUCCESS", targetLang: "zh-CN", burn: "soft", needSubtitle: true },
    ];
    initEditor();
    await flush();

    // 点击重烧进入 readiness 等待，期间切换到任务 B
    const reburnPromise = nodes["#editorReburn"].dispatch("click");
    const taskBButton = nodes["#editorList"].children[1];
    await taskBButton.dispatch("click");
    await flush();

    readiness.resolve({ ok: true, capabilities: { hard_burn: false } });
    await reburnPromise;

    assert.equal(confirms.length, 0);
    assert.equal(saveCalls.length, 0);
    assert.equal(reburnCalls.length, 0);
    assert.equal(nodes["#editorTitle"].textContent, "Task B");
    assert.equal(nodes["#editorBurnMode"].value, "soft");
    assert.equal(nodes["#editorReburn"].disabled, false);
    assert.equal(nodes["#editorBurnMode"].disabled, false);
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});

test("dirty reburn skips burning if original task A is removed while its save is pending", async (t) => {
  const nodes = setupEditorDom();
  const saveA = deferred();
  const reburnCalls = [];

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = () => true;

  t.mock.method(Api, "getRuntimeReadiness", async () => ({
    ok: true,
    capabilities: { hard_burn: true },
  }));
  t.mock.method(Api, "getSubtitles", async (taskId) => makeSubDoc(taskId, "hard"));
  t.mock.method(Api, "saveSubtitlesBatch", async () => saveA.promise);
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnCalls.push({ taskId, payload });
    return { ok: true, taskId, mode: payload?.mode || "hard", outputPath: "output_hard.mp4" };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t1", title: "Task A", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Task B", status: "SUCCESS", targetLang: "zh-CN", burn: "soft", needSubtitle: true },
    ];
    initEditor();
    await flush();

    const rowA = nodes["#editorSubs"].children[0];
    const translatedA = rowA.querySelector('[data-locale="translated"]');
    translatedA.value = "即将被删除的任务草稿";
    await translatedA.dispatch("input");

    const reburnPromise = nodes["#editorReburn"].dispatch("click");
    await flush();

    // 在保存完成前将 t1 从可编辑任务列表移除
    state.tasks = [
      { id: "t2", title: "Task B", status: "SUCCESS", targetLang: "zh-CN", burn: "soft", needSubtitle: true },
    ];
    saveA.resolve({
      ok: true,
      taskId: "t1",
      items: [
        { ok: true, taskId: "t1", locale: "original", path: "original.srt", count: 1 },
        { ok: true, taskId: "t1", locale: "translated", path: "translated.srt", count: 1 },
      ],
      count: 2,
    });
    await reburnPromise;

    assert.equal(reburnCalls.length, 0);
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});

test("editor warns in burn mode selector and confirm dialog when FFmpeg lacks libass", async (t) => {
  const nodes = setupEditorDom();
  const confirms = [];
  const reburnCalls = [];
  const prevConfirm = globalThis.confirm;
  globalThis.confirm = (msg) => {
    confirms.push(msg);
    return false;
  };

  t.mock.method(Api, "getRuntimeReadiness", async () => ({
    ok: true,
    capabilities: { hard_burn: false },
  }));
  t.mock.method(Api, "getSubtitles", async (taskId) => makeSubDoc(taskId, "hard"));
  t.mock.method(Api, "reburnSubtitles", async (taskId, payload) => {
    reburnCalls.push({ taskId, payload });
    return { ok: true, taskId, mode: payload.mode, outputPath: "output_hard.mp4" };
  });

  try {
    state.view = "editor";
    state.tasks = [
      { id: "t_no_libass", title: "No Libass", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
    ];
    initEditor();
    await flush();

    assert.match(nodes["#editorBurnMode"].children[0].textContent, /缺少 libass/);
    assert.match(nodes["#editorBurnMode"].title, /未检测到 libass/);

    await nodes["#editorReburn"].dispatch("click");
    assert.equal(confirms.length, 1);
    assert.match(confirms[0], /未检测到 libass/);
    assert.equal(reburnCalls.length, 0);
  } finally {
    globalThis.confirm = prevConfirm;
    setEditorDirty(false);
    state.view = "tasks";
    state.tasks = [];
  }
});

test("MockApi.reburnSubtitles respects requested mode and falls back to task burn mode", async () => {
  const softRes = await MockApi.reburnSubtitles("demo_1", { mode: "soft" });
  assert.equal(softRes.mode, "soft");
  assert.equal(softRes.outputPath, "output_soft.mp4");

  const hardRes = await MockApi.reburnSubtitles("demo_1", { mode: "hard" });
  assert.equal(hardRes.mode, "hard");
  assert.equal(hardRes.outputPath, "output_hard.mp4");

  const tasks = await MockApi.listTasks();
  const softTask = tasks.find((task) => task.burn === "soft");
  if (softTask) {
    const fallbackSoft = await MockApi.reburnSubtitles(softTask.id, {});
    assert.equal(fallbackSoft.mode, "soft");
    assert.equal(fallbackSoft.outputPath, "output_soft.mp4");
  }
});
