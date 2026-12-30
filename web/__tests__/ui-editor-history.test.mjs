import { test } from "node:test";
import assert from "node:assert/strict";
import { createEditorHistory } from "../js/ui-editor-history.js";

const doc = text => ({
  original: [{ id: "o", index: 1, start: 0, end: 1, text }],
  translated: [{ id: "t", index: 1, start: 0, end: 1, text: "译文" }],
});

test("typing coalesces until blur or a different field", () => {
  const h = createEditorHistory();
  const field = { coalesceKey: "0:original:text" };
  h.reset(doc(""));
  h.record(doc(""), doc("a"), field);
  h.record(doc("a"), doc("ab"), field);
  h.breakCoalescing();
  h.recordChange(doc("abc"), field);
  h.recordChange(doc("abcd"), { coalesceKey: "other" });
  assert.deepEqual(h.undo(), doc("abc"));
  assert.deepEqual(h.undo(), doc("ab"));
  assert.deepEqual(h.undo(), doc(""));
  assert.equal(h.undo(), null);
});

test("no-op preserves redo, divergent edits discard it and snapshots are isolated", () => {
  const h = createEditorHistory();
  const after = doc("one");
  h.reset(doc("zero"));
  h.recordChange(after);
  after.translated[0].text = "outside";
  h.undo().original[0].text = "outside";
  h.recordChange(doc("zero"));
  assert.deepEqual(h.redo(), doc("one"));
  assert.deepEqual(h.undo(), doc("zero"));
  h.recordChange(doc("new"));
  assert.equal(h.canRedo(), false);
  assert.equal(h.redo(), null);
});

test("history retains the last 100 steps independently of the saved baseline", () => {
  const h = createEditorHistory();
  h.reset(doc("0"));
  for (let i = 1; i <= 110; i++) h.recordChange(doc(String(i)));
  for (let i = 109; i >= 10; i--) assert.deepEqual(h.undo(), doc(String(i)));
  assert.equal(h.canUndo(), false);
  assert.ok(h.isSaved(doc("0")));
});

test("saved content ignores regenerated IDs but compares both tracks and timing", () => {
  const h = createEditorHistory();
  const changed = doc("a");
  h.reset(changed);
  changed.original[0].id = "another";
  h.recordChange(changed);
  assert.equal(h.canUndo(), false);
  assert.ok(h.isSaved(changed));
  changed.translated[0].end = 2;
  h.recordChange(changed);
  assert.equal(h.isSaved(changed), false);
  h.markSaved(changed);
  assert.equal(h.isSaved(h.undo()), false);
  assert.ok(h.isSaved(h.redo()));
});
