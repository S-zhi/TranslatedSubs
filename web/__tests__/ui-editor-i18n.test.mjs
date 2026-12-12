import { test } from "node:test";
import assert from "node:assert/strict";

const CJK_RE = /[\u4e00-\u9fff]/;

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

class FakeCustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
}
globalThis.CustomEvent = FakeCustomEvent;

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

function parseAttributes(rawAttrs) {
  const attrs = {};
  const re = /([a-zA-Z0-9_-]+)="([^"]*)"/g;
  let m;
  while ((m = re.exec(rawAttrs)) !== null) {
    attrs[m[1]] = m[2];
  }
  return attrs;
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
    _opButtons: [],
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startMatch = this._innerHTML.match(/<input[^>]*data-field="start"([^>]*)>/);
        const endMatch = this._innerHTML.match(/<input[^>]*data-field="end"([^>]*)>/);
        const startInput = makeElement("input");
        if (startMatch) {
          const parsed = parseAttributes(startMatch[1]);
          startInput.value = parsed.value || "00:00.000";
          for (const [k, v] of Object.entries(parsed)) startInput.setAttribute(k, v);
        }
        const endInput = makeElement("input");
        if (endMatch) {
          const parsed = parseAttributes(endMatch[1]);
          endInput.value = parsed.value || "00:01.000";
          for (const [k, v] of Object.entries(parsed)) endInput.setAttribute(k, v);
        }

        const opButtons = [];
        const btnRe = /<button([^>]*)data-op="([^"]+)"([^>]*)>/g;
        let bm;
        while ((bm = btnRe.exec(this._innerHTML)) !== null) {
          const btn = makeElement("button");
          const parsed = parseAttributes(`${bm[1]} ${bm[3]}`);
          btn.dataset.op = bm[2];
          btn.title = parsed.title || "";
          for (const [k, v] of Object.entries(parsed)) btn.setAttribute(k, v);
          opButtons.push(btn);
        }
        this._opButtons = opButtons;

        const textareas = [];
        const queryMap = {
          '[data-field="start"]': startInput,
          '[data-field="end"]': endInput,
        };
        const taRe = /<textarea([^>]*)>/g;
        let tm;
        while ((tm = taRe.exec(this._innerHTML)) !== null) {
          const parsed = parseAttributes(tm[1]);
          const ta = makeElement("textarea");
          ta.className = parsed.class || "subrow__text";
          ta.dataset.locale = parsed["data-locale"] || "";
          ta.disabled = /\bdisabled\b/.test(tm[1]);
          for (const [k, v] of Object.entries(parsed)) ta.setAttribute(k, v);
          queryMap[`[data-locale="${ta.dataset.locale}"]`] = ta;
          textareas.push(ta);
        }
        this._queryMap = queryMap;
        this._textareas = textareas;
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
      if (selector === "[data-op]") return this._opButtons || [];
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

  const docListeners = {};
  const nodes = {
    "#editorList": makeElement("div", "editorList"),
    "#editorHint": makeElement("span", "editorHint"),
    "#editorRailToggle": makeElement("button", "editorRailToggle"),
    "#editorTitle": makeElement("h2", "editorTitle"),
    "#editorSub": makeElement("span", "editorSub"),
    "#editorActions": makeElement("div", "editorActions"),
    "#editorVersionSelect": makeElement("select", "editorVersionSelect"),
    "#editorVersion": makeElement("input", "editorVersion"),
    "#editorSubs": makeElement("div", "editorSubs"),
    "#editorAdd": makeElement("button", "editorAdd"),
    "#editorSave": makeElement("button", "editorSave"),
    "#editorReburn": makeElement("button", "editorReburn"),
    "#toast": makeElement("div", "toast"),
    ".editor__rail": railEl,
  };

  globalThis.document = {
    title: "字幕编辑",
    documentElement: { lang: "zh-CN", dir: "ltr" },
    body: { dataset: {} },
    getElementById(id) {
      return nodes[`#${id}`] || null;
    },
    querySelector(selector) {
      return nodes[selector] || null;
    },
    createElement(tag) {
      return makeElement(tag);
    },
    addEventListener(type, fn) {
      docListeners[type] = docListeners[type] || [];
      docListeners[type].push(fn);
    },
    removeEventListener(type, fn) {
      if (!docListeners[type]) return;
      docListeners[type] = docListeners[type].filter((item) => item !== fn);
    },
    dispatchEvent(event) {
      for (const fn of docListeners[event.type] || []) {
        fn(event);
      }
      return true;
    },
  };
  globalThis.requestAnimationFrame = (fn) => fn();

  return nodes;
}

const nodes = setupEditorDom();
const { setLocale } = await import("../js/i18n.js");
const { state } = await import("../js/store.js");
const { Api } = await import("../js/api.js");
const { initEditor } = await import("../js/ui-editor.js");

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

test("editor renders empty, list, row labels, confirms, toasts, and preserves dirty draft on localechange", async (t) => {
  const getCalls = [];
  const confirmMessages = [];
  let confirmResult = false;
  let failNextGet = false;

  const prevConfirm = globalThis.confirm;
  globalThis.confirm = (message) => {
    confirmMessages.push(String(message));
    return confirmResult;
  };

  t.mock.method(Api, "getSubtitles", async (taskId, version = null) => {
    getCalls.push({ taskId, version });
    if (failNextGet) {
      failNextGet = false;
      throw new Error("");
    }
    return {
      taskId,
      title: "Sample Video",
      burn: "hard",
      hasOriginal: true,
      hasTranslated: false,
      original: [{ id: "o1", index: 1, start: 0, end: 0.2, text: "Hello world" }],
      translated: [],
      currentVersion: version,
      versions: ["v1"],
    };
  });

  t.mock.method(Api, "saveSubtitles", async (taskId, payload) => ({
    ok: true,
    taskId,
    locale: payload.locale,
    path: payload.version ? `${payload.locale}.${payload.version}.srt` : `${payload.locale}.srt`,
    count: payload.entries.length,
  }));

  t.mock.method(Api, "reburnSubtitles", async () => ({
    ok: true,
    outputPath: "output_hard.mp4",
    mode: "hard",
  }));

  try {
    setLocale("en", { persist: false });
    state.view = "editor";
    state.tasks = [];
    initEditor();
    await flush();

    // 1. Empty state in English has no CJK copy
    assert.equal(nodes["#editorRailToggle"].title, "Collapse task panel");
    assert.equal(nodes["#editorRailToggle"].querySelector(".sr-only").textContent, "Collapse task panel");
    assert.equal(nodes["#editorTitle"].textContent, "Subtitle editor");
    assert.equal(CJK_RE.test(nodes["#editorSub"].textContent), false);
    assert.equal(CJK_RE.test(nodes["#editorHint"].textContent), false);
    assert.equal(CJK_RE.test(nodes["#editorList"].children[0].innerHTML), false);
    assert.equal(CJK_RE.test(nodes["#editorSubs"].children[0].innerHTML), false);

    // 2. Load tasks and verify list item + row accessibility labels in English
    state.tasks = [
      { id: "t1", title: "Sample Video", status: "SUCCESS", targetLang: "zh-CN", burn: "hard", needSubtitle: true },
      { id: "t2", title: "Second Video", status: "SUCCESS", targetLang: "en", burn: "soft", needSubtitle: true },
    ];
    initEditor();
    await flush();

    assert.equal(getCalls.length, 1);
    assert.equal(nodes["#editorHint"].textContent, "2 editable tasks in total");
    assert.match(nodes["#editorList"].children[0].innerHTML, /Simplified Chinese · Burned-in subtitles/);
    assert.match(nodes["#editorList"].children[1].innerHTML, /English · Switchable subtitles/);
    assert.equal(nodes["#editorVersionSelect"].children[0].textContent, "Current main subtitles");
    assert.match(nodes["#editorSub"].textContent, /^Burning method: Burned-in subtitles/);
    assert.equal(CJK_RE.test(nodes["#editorSub"].textContent), false);

    const row = nodes["#editorSubs"].children[0];
    assert.equal(row.querySelector('[data-field="start"]').getAttribute("aria-label"), "Subtitle 1 start time");
    assert.equal(row.querySelector('[data-field="end"]').getAttribute("aria-label"), "Subtitle 1 end time");
    assert.equal(row._opButtons[0].getAttribute("aria-label"), "Merge subtitle 1 with the next one");
    assert.equal(row._opButtons[1].getAttribute("aria-label"), "Split subtitle 1 into two");
    assert.equal(row._opButtons[2].getAttribute("aria-label"), "Delete subtitle 1");

    const origTa = row.querySelector('[data-locale="original"]');
    const transTa = row.querySelector('[data-locale="translated"]');
    assert.equal(origTa.getAttribute("placeholder"), "Edit item 1 (Original text)");
    assert.equal(origTa.getAttribute("aria-label"), "Edit item 1 (Original text)");
    assert.equal(transTa.getAttribute("placeholder"), "No translation subtitles");
    assert.equal(transTa.disabled, true);

    // 3. Edit draft (dirty=true), then switch locale to French without losing edits or re-fetching
    origTa.value = "Unsaved edited draft";
    await origTa.dispatch("input");
    nodes["#editorVersion"].value = "draft-v2";
    assert.equal(globalThis.document.title, "• Subtitle editing");

    const callsBeforeLocaleSwitch = getCalls.length;
    setLocale("fr", { persist: false });
    await flush();

    assert.equal(getCalls.length, callsBeforeLocaleSwitch);
    assert.equal(nodes["#editorVersion"].value, "draft-v2");
    assert.equal(globalThis.document.title, "• Édition des sous-titres");
    assert.equal(nodes["#editorRailToggle"].title, "Réduire le panneau des tâches");
    assert.equal(nodes["#editorHint"].textContent, "2 tâches modifiables au total");
    assert.equal(nodes["#editorVersionSelect"].children[0].textContent, "Sous-titres principaux actuels");
    assert.equal(CJK_RE.test(nodes["#editorSub"].textContent), false);

    const frRow = nodes["#editorSubs"].children[0];
    assert.equal(frRow.querySelector('[data-locale="original"]').value, "Unsaved edited draft");
    assert.equal(frRow.querySelector('[data-field="start"]').getAttribute("aria-label"), "Heure de début du sous-titre 1");

    // 4. Verify dirty confirm prompts, op toasts, save toasts, and reburn prompt/toast in English
    setLocale("en", { persist: false });
    await flush();

    await nodes["#editorList"].children[1].dispatch("click");
    assert.equal(confirmMessages.at(-1), "The current modifications have not been saved and the switching task will be lost. Are you sure to continue?");

    nodes["#editorVersionSelect"].value = "v1";
    await nodes["#editorVersionSelect"].dispatch("change");
    assert.equal(confirmMessages.at(-1), "Current changes have not been saved and will be lost when switching versions. Are you sure you want to continue?");

    await nodes["#editorSubs"].children[0]._opButtons[0].dispatch("click");
    assert.equal(nodes["#toast"].querySelector("span").textContent, "It is already the last one and cannot be merged with the next one.");

    await nodes["#editorSubs"].children[0]._opButtons[1].dispatch("click");
    assert.equal(nodes["#toast"].querySelector("span").textContent, "The current entry is too short and cannot be split further");

    nodes["#editorVersion"].value = "v2";
    await nodes["#editorSave"].dispatch("click");
    assert.equal(nodes["#toast"].querySelector("span").textContent, "Saved original and translated version v2 (total 1)");
    assert.equal(globalThis.document.title, "Subtitle editor");

    confirmResult = true;
    await nodes["#editorReburn"].dispatch("click");
    assert.equal(
      confirmMessages.at(-1),
      "The finished video will be re-burned based on the current translated.srt and generated with pattern identification. Are you sure to continue?",
    );
    assert.equal(nodes["#toast"].querySelector("span").textContent, "Re-burned output_hard.mp4 (hard)");

    // 5. Failed version load toast in English
    failNextGet = true;
    nodes["#editorVersionSelect"].value = "v1";
    await nodes["#editorVersionSelect"].dispatch("change");
    assert.equal(nodes["#toast"].querySelector("span").textContent, "Failed to load subtitle version");
  } finally {
    globalThis.confirm = prevConfirm;
    setLocale("zh-CN", { persist: false });
  }
});
