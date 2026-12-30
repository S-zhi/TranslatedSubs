import { test } from "node:test";
import assert from "node:assert/strict";
import { translate } from "../js/i18n.js";
import { LOCALIZED_TEXT } from "../js/locales.js";

globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.window = { APP_CONFIG: { USE_MOCK: true }, localStorage };

const { modelLabel, renderModelWeights } = await import("../js/ui-console.js");

test("large-v3 models default to local and preserve explicit backends", () => {
  for (const label of ["large-v3 · 高精度", "large-v3-turbo · 高精度快"]) {
    const [name] = label.split(" · ");
    assert.equal(modelLabel(`local:${name}`), `本地 · ${label}`);
    assert.equal(modelLabel(name), `本地 · ${label}`);
    assert.equal(modelLabel(`remote:${name}`), `remote · ${label}`);
  }
  assert.equal(modelLabel("local:custom-whisper"), "本地 · custom-whisper");
});

test("all 12 official Whisper models have Chinese descriptions", () => {
  const models = [
    "tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en",
    "large-v1", "large-v2", "large-v3", "large-v3-turbo",
  ];
  for (const name of models) {
    const label = modelLabel(`local:${name}`);
    assert.ok(label.startsWith(`本地 · ${name} · `), label);
    assert.match(label, / · \p{Script=Han}+$/u);
  }
});

test("model options prefer supplied labels and describe unavailable models", (t) => {
  const select = {
    options: [],
    set innerHTML(value) { this.options = []; },
    append(option) { this.options.push(option); },
  };
  globalThis.document = {
    querySelector: (selector) => selector === "#model" ? select : null,
    createElement: () => ({}),
  };
  t.after(() => { delete globalThis.document; });

  renderModelWeights({
    ok: true,
    model: "local:large-v3-turbo",
    options: [
      { value: "local:large-v3" },
      { value: "local:large-v2", label: "Whisper Large V2" },
    ],
  });
  assert.deepEqual(select.options.map((option) => option.textContent), [
    "本地 · large-v3 · 高精度",
    "Whisper Large V2",
    "本地 · large-v3-turbo · 高精度快（未就绪或不存在）",
  ]);
  assert.equal(select.options[2].disabled, true);
  assert.equal(select.value, "local:large-v3-turbo");

  renderModelWeights({ ok: false, locked: true, model: "local:large-v3", options: [] });
  assert.equal(select.options[0].textContent, "本地 · large-v3 · 高精度（未就绪或不存在）");
  assert.equal(select.options[0].disabled, true);
});

test("both large-v3 labels translate in every non-Chinese locale", () => {
  for (const locale of Object.keys(LOCALIZED_TEXT)) {
    for (const source of ["large-v3 · 高精度", "large-v3-turbo · 高精度快"]) {
      const target = LOCALIZED_TEXT[locale][source];
      assert.ok(target?.trim(), `${locale}: ${source}`);
      assert.notEqual(target, source);
      assert.equal(translate(source, locale), target);
    }
  }
});
