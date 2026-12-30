import { test } from "node:test";
import assert from "node:assert/strict";
import { makeElement } from "./editor-dom.mjs";

globalThis.window = { APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" } };
const { state } = await import("../js/store.js");
const { Api } = await import("../js/api.js");
const { initEditor, onSave } = await import("../js/ui-editor.js");

const tick = () => new Promise(resolve => setImmediate(resolve));

async function setup(t, count = 3) {
  const nodes = {};
  for (const name of [
    "List", "Hint", "RailToggle", "Title", "Sub", "Actions", "VersionSelect", "Version",
    "Subs", "Add", "Save", "Reburn", "Undo", "Redo", "SearchInput", "SearchReplace",
    "SearchCount", "ReplaceOne", "ReplaceAll", "Player", "PlayerStage", "PlayerCaption",
  ]) nodes[name] = makeElement("div", "editor" + name);
  const rail = makeElement();
  rail._editorRoot = makeElement();
  const doc = makeElement();
  doc.querySelector = selector => selector === ".editor__rail" ? rail : nodes[selector.slice(7)] || null;
  doc.createElement = tag => makeElement(tag);
  globalThis.document = doc;
  globalThis.requestAnimationFrame = fn => fn();
  globalThis.confirm = () => true;
  t.mock.method(globalThis, "fetch", async () => ({ ok: true }));
  const entries = prefix => Array.from({ length: count }, (_, i) => ({
    id: prefix + i, index: i + 1, start: 2 * i, end: 2 * i + 2, text: prefix + " line " + i,
  }));
  const initial = { original: entries("Hello"), translated: entries("你好") };
  const stored = new Map();
  t.mock.method(Api, "getSubtitles", async (taskId, currentVersion) => ({
    taskId, currentVersion, versions: ["v1"], hasOriginal: true, hasTranslated: true,
    ...structuredClone(stored.get(taskId) || initial),
  }));
  t.mock.method(Api, "saveSubtitlesBatch", async (taskId, { documents, version }) => {
    if (!version) stored.set(taskId, Object.fromEntries(documents.map(d => [d.locale, d.entries])));
    return {};
  });
  state.view = "editor";
  state.tasks = ["a", "b"].map(id => ({ id, status: "SUCCESS", title: id }));
  initEditor();
  await tick();
  const rows = () => nodes.Subs.querySelectorAll(".subrow");
  const field = (locale, i = 0) => rows()[i].querySelector(`[data-locale="${locale}"]`);
  const op = (name, i = 0) => rows()[i]._ops.find(b => b.dataset.op === name).dispatch("click");
  const key = async (extra = {}) => {
    let prevented = false;
    await doc.dispatch("keydown", { key: "z", ctrlKey: true, preventDefault() { prevented = true; }, ...extra });
    return prevented;
  };
  const read = () => rows().map(row => [
    ...row._textareas.map(input => input.value),
    ...["start", "end"].map(name => row.querySelector(`[data-field="${name}"]`).value),
  ]);
  return { nodes, rows, field, op, key, read, initial, stored };
}

test("all eight operations round-trip both tracks with buttons and shortcuts", async t => {
  const { nodes, rows, field, op, read, key } = await setup(t);
  const before = read();
  assert.ok(nodes.Undo.disabled && nodes.Redo.disabled);
  const replace = async button => {
    nodes.SearchInput.value = "line";
    nodes.SearchReplace.value = "new";
    await nodes.SearchInput.dispatch("input");
    await button.dispatch("click");
  };
  for (const change of [
    async () => {
      for (const text of ["a", "ab", "abc"]) {
        field("original").value = text;
        await field("original").dispatch("input");
      }
      await field("original").dispatch("blur");
    },
    async () => {
      const start = rows()[0].querySelector('[data-field="start"]');
      start.value = "00:00.500";
      await start.dispatch("change");
    },
    () => op("split"), () => op("merge-next"), () => op("delete"),
    () => nodes.Add.dispatch("click"), () => replace(nodes.ReplaceOne), () => replace(nodes.ReplaceAll),
  ]) {
    await change();
    const after = read();
    assert.notDeepEqual(after, before);
    assert.ok(!nodes.Undo.disabled && nodes.Redo.disabled && state.editorDirty);
    await nodes.Undo.dispatch("click");
    assert.deepEqual(read(), before);
    assert.ok(nodes.Undo.disabled && !nodes.Redo.disabled && !state.editorDirty);
    await nodes.Redo.dispatch("click");
    assert.deepEqual(read(), after);
    assert.ok(await key({ ctrlKey: false, metaKey: true, target: field("original") }));
    assert.deepEqual(read(), before);
    assert.ok(await key({ shiftKey: true, key: "Z" }));
    assert.deepEqual(read(), after);
    await key();
  }
});

test("composition and native fields keep shortcuts, blur separates groups and save keeps history", async t => {
  const { nodes, field, key } = await setup(t);
  const input = field("translated");
  input.value = "first";
  await input.dispatch("input");
  await input.dispatch("blur");
  await input.dispatch("compositionstart");
  input.value = "第二";
  await input.dispatch("input");
  assert.equal(await key({ target: input }), false);
  await input.dispatch("compositionend");
  for (const target of [nodes.SearchInput, nodes.SearchReplace, nodes.Version]) {
    assert.equal(await key({ target }), false);
  }
  assert.equal(await key({ isComposing: true }), false);
  assert.equal(await key({ keyCode: 229 }), false);
  await onSave();
  assert.equal(state.editorDirty, false);
  await key();
  assert.equal(field("translated").value, "first");
  assert.ok(state.editorDirty);
  await key({ key: "y" });
  assert.equal(field("translated").value, "第二");
  assert.equal(state.editorDirty, false);
  await key();
  field("translated").value = "branch";
  await field("translated").dispatch("input");
  assert.equal(nodes.Redo.disabled, true);
});

test("cancelling preserves history, changing version, task or saving a named version resets it", async t => {
  const { nodes, op, key, read } = await setup(t);
  for (const switchTo of [
    async () => { nodes.VersionSelect.value = "v1"; await nodes.VersionSelect.dispatch("change"); },
    async () => { await nodes.List.children[1].dispatch("click"); await tick(); },
  ]) {
    const before = read();
    await op("delete");
    globalThis.confirm = () => false;
    await switchTo();
    await key();
    assert.deepEqual(read(), before);
    await key({ key: "y" });
    globalThis.confirm = () => true;
    await switchTo();
    assert.ok(nodes.Undo.disabled && nodes.Redo.disabled && !state.editorDirty);
  }
  await op("split");
  nodes.Version.value = "copy";
  await onSave();
  assert.ok(nodes.Undo.disabled && !state.editorDirty);
});

test("playhead, search highlights and selection start follow the same split and restore", async t => {
  const { nodes, field, op, key, read } = await setup(t);
  const video = nodes.PlayerStage.children[0];
  nodes.SearchInput.value = "Hello line";
  await nodes.SearchInput.dispatch("input");
  video.currentTime = 3;
  await op("split-playhead");
  await op("split-caret");
  assert.ok(nodes.Undo.disabled);
  video.currentTime = 0.75;
  await op("split-playhead");
  assert.equal(read()[0][3], "00:00.750");
  assert.equal(read()[1][2], "00:00.750");
  assert.match(nodes.PlayerCaption.textContent, /^#2 /);
  assert.equal(nodes.SearchCount.textContent, "1/2");
  await key();
  assert.match(nodes.PlayerCaption.textContent, /^#1 /);
  assert.match(nodes.SearchCount.textContent, /\d+\/3$/);
  const input = field("original");
  input.selectionStart = 3;
  input.selectionEnd = 8;
  await input.dispatch("select");
  await input.dispatch("blur");
  await op("split-caret", 1);
  assert.ok(nodes.Undo.disabled);
  await op("split-caret");
  assert.equal(field("original").value, "Hel");
  assert.equal(field("original", 1).value, "lo line 0");
  assert.equal(read()[1][2], "00:00.500");
});

test("2000-row history preserves unmounted entries and reloads a saved split", async t => {
  const { nodes, op, key, read, stored, initial } = await setup(t, 2000);
  await op("split");
  const after = read();
  await key();
  await onSave();
  assert.deepEqual(stored.get("a"), initial);
  await key({ key: "y" });
  await onSave();
  const saved = stored.get("a");
  assert.equal(saved.original[1].id, saved.translated[1].id);
  for (const track of ["original", "translated"]) {
    assert.equal(saved[track].length, 2001);
    assert.equal(saved[track][2000].text, initial[track][1999].text);
  }
  for (const i of [1, 0]) {
    await nodes.List.children[i].dispatch("click");
    await tick();
  }
  assert.deepEqual(read(), after);
  assert.ok(nodes.Undo.disabled);
});

test("a late save only marks submitted text saved and blocks history while pending", async t => {
  const { field, nodes, key } = await setup(t);
  const text = field("original");
  text.value = "submitted";
  await text.dispatch("input");
  let finish;
  Api.saveSubtitlesBatch.mock.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const request = onSave();
  assert.ok(nodes.Undo.disabled && nodes.Redo.disabled);
  await key();
  assert.equal(field("original").value, "submitted");
  text.value = "typed while saving";
  await text.dispatch("input");
  finish({});
  assert.ok(await request);
  assert.ok(state.editorDirty);
  await key();
  assert.equal(field("original").value, "submitted");
  assert.equal(state.editorDirty, false);
});

test("scrolling away retains the cursor, undo invalidates it, and unmount commits pending text", async t => {
  const { field, nodes, op, key, read } = await setup(t, 2000);
  const scroll = async top => {
    nodes.Subs.scrollTop = top;
    await nodes.Subs.dispatch("scroll");
  };
  const input = field("original");
  input.selectionStart = 4;
  await input.dispatch("mouseup");
  await scroll(100000);
  await scroll(0);
  await op("split-caret");
  assert.equal(read()[0][0], "Hell");
  await key();
  await op("split-caret");
  assert.equal(read()[0][0], "Hello line 0");
  field("original").value = "pending";
  await scroll(100000);
  await key();
  await scroll(0);
  assert.equal(read()[0][0], "Hello line 0");
  await key({ key: "y" });
  assert.equal(read()[0][0], "pending");
});

test("history tooltips use platform shortcuts", async t => {
  let platform = "Win32";
  t.mock.getter(globalThis, "navigator", () => ({ platform }));
  const { nodes } = await setup(t);
  assert.equal(nodes.Undo.title, "Ctrl+Z");
  assert.equal(nodes.Redo.title, "Ctrl+Shift+Z");
  platform = "MacIntel";
  initEditor();
  await tick();
  assert.equal(nodes.Undo.title, "⌘Z");
  assert.equal(nodes.Redo.title, "⇧⌘Z");
});

test("undo and redo mount, locate and briefly highlight a distant translated row", async t => {
  const { nodes, rows, key } = await setup(t, 2000);
  const scroll = async top => {
    nodes.Subs.scrollTop = top;
    await nodes.Subs.dispatch("scroll");
  };
  await scroll(100000);
  const row = rows()[7];
  const index = row.dataset.index;
  const input = row.querySelector('[data-locale="translated"]');
  const original = input.value;
  input.value = "修改";
  await input.dispatch("input");
  t.mock.timers.enable({ apis: ["setTimeout"] });
  for (const redo of [false, true]) {
    await scroll(0);
    assert.ok(!rows().some(r => r.dataset.index === index));
    await key({ shiftKey: redo });
    assert.ok(nodes.Subs.scrollTop > 0);
    const restored = rows().find(r => r.dataset.index === index);
    assert.equal(restored.querySelector('[data-locale="translated"]').value, redo ? "修改" : original);
    assert.ok(restored.classList.contains("is-history-change"));
    t.mock.timers.tick(1500);
    assert.ok(!restored.classList.contains("is-history-change"));
  }
});

test("redoing a last-row deletion highlights the nearest remaining row", async t => {
  const { rows, op, key } = await setup(t, 2);
  await op("delete", 1);
  await key();
  assert.ok(rows()[1].classList.contains("is-history-change"));
  await key({ shiftKey: true });
  assert.equal(rows().length, 1);
  assert.ok(rows()[0].classList.contains("is-history-change"));
  await op("delete");
  await key();
  await key({ shiftKey: true });
  assert.equal(rows().length, 0);
});
