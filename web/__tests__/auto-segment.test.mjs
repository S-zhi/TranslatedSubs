import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.window = {
  APP_CONFIG: { API_BASE_URL: "" },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
};
const fields = { "#sourceLang": "en", "#targetLang": "zh-CN", "#model": "local:tiny", "#engine": "test" };
globalThis.document = { querySelector: selector => fields[selector] ? { value: fields[selector] } : null };
const { collectTaskPayload } = await import("../js/ui-console.js");
const { Api } = await import("../js/api.js");

test("automatic segmentation is checked in advanced settings", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const advanced = html.match(/<details class="advanced-params">([\s\S]*?)<\/details>/)[1];
  assert.match(advanced, /<input type="checkbox" name="autoSegment" checked/);
});

for (const checked of [true, false]) {
  test(`URL and upload submissions carry autoSegment=${checked}`, async t => {
    const elements = {
      mode: { value: "mono" }, burn: { value: "hard" }, needSubtitle: { value: "on" },
      autoSegment: { checked }, ttsEnabled: { checked: false }, ttsVoice: { value: "auto" },
      originalVoiceMode: { value: "keep" },
    };
    const payload = collectTaskPayload({ elements });
    const bodies = [];
    t.mock.method(globalThis, "fetch", async (_, options) => {
      bodies.push(options.body);
      return Response.json({ id: "task" });
    });
    await Api.createTask({ ...payload, url: "https://video.test" });
    await Api.createUploadTask({ ...payload, file: new File(["video"], "a.mp4") });
    assert.equal(JSON.parse(bodies[0]).autoSegment, checked);
    assert.equal(bodies[1].get("autoSegment"), String(checked));
  });
}
