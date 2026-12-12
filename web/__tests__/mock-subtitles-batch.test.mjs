import { test } from "node:test";
import assert from "node:assert/strict";

const values = new Map();
globalThis.localStorage = {
  getItem: (key) => values.get(key) ?? null,
  setItem: (key, value) => values.set(key, value),
};
globalThis.window = { localStorage, APP_CONFIG: { USE_MOCK: true } };

const { Api } = await import("../js/api.js");

test("MockApi.saveSubtitlesBatch updates both tracks atomically and rolls back on validation failure", async () => {
  const tasks = await Api.listTasks();
  const task = tasks.find((item) => item.status === "SUCCESS");
  assert.ok(task, "expected a seeded SUCCESS task in MockApi");

  const initial = await Api.saveSubtitlesBatch(task.id, {
    version: null,
    documents: [
      { locale: "original", entries: [{ id: "o1", index: 1, start: 0, end: 1, text: "Before O" }] },
      { locale: "translated", entries: [{ id: "t1", index: 1, start: 0, end: 1, text: "Before T" }] },
    ],
  });
  assert.equal(initial.ok, true);
  assert.equal(initial.count, 2);
  assert.deepEqual(initial.items.map((item) => item.path), ["original.srt", "translated.srt"]);

  await assert.rejects(
    Api.saveSubtitlesBatch(task.id, {
      version: null,
      documents: [
        { locale: "original", entries: [{ id: "o1", index: 1, start: 0, end: 1, text: "Should Not Persist" }] },
        { locale: "translated", entries: [] },
      ],
    }),
    /条目不能为空/,
  );

  const loaded = await Api.getSubtitles(task.id);
  assert.equal(loaded.original[0].text, "Before O");
  assert.equal(loaded.translated[0].text, "Before T");
});
