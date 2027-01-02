import { test } from "node:test";
import assert from "node:assert/strict";
import { setImmediate as settle } from "node:timers/promises";

const writes = [];
const storage = () => ({ getItem: () => null, setItem: (...args) => writes.push(args) });
globalThis.window = {
  APP_CONFIG: { USE_MOCK: false, API_BASE_URL: "http://localhost:8000" },
  localStorage: globalThis.localStorage = storage(),
  sessionStorage: globalThis.sessionStorage = storage(),
  confirm: () => true,
};
const { Api } = await import("../js/api.js");
const { state } = await import("../js/store.js");

class Element extends EventTarget {
  constructor(tag, attrs = {}, parent = null) {
    super();
    this.tagName = tag.toUpperCase();
    this.attrs = attrs;
    this.parentElement = parent;
    this.children = [];
    parent?.children.push(this);
    this.id = attrs.id || "";
    this.type = attrs.type || "text";
    this.value = attrs.value || "";
    this.checked = "checked" in attrs;
    this.dataset = {};
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith("data-")) this.dataset[key.slice(5).replace(/-(.)/g, (_, c) => c.toUpperCase())] = value;
    }
  }

  matches(selector) {
    if (selector.startsWith("#")) return this.id === selector.slice(1);
    if (selector.startsWith(".")) return this.attrs.class?.split(" ").includes(selector.slice(1));
    const attr = selector.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/);
    if (attr) return attr[1] in this.attrs && (attr[2] === undefined || this.attrs[attr[1]] === attr[2]);
    return this.tagName === selector.toUpperCase();
  }

  closest(selector) {
    return this.matches(selector) ? this : this.parentElement?.closest(selector);
  }

  querySelectorAll(selector) {
    return this.children.flatMap(child => [
      ...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector),
    ]);
  }

  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  get lastElementChild() { return this.children.at(-1); }
  scrollIntoView() {}
  focus(options) {
    document.activeElement = this;
    this.focusOptions = options;
  }

  setSelectionRange(start, end, direction) {
    if (this.type === "checkbox") throw new Error("Unsupported selection");
    this.selectionStart = start;
    this.selectionEnd = end;
    this.selectionDirection = direction;
  }

  set innerHTML(html) {
    if (document.activeElement?.closest("#engineList")) document.activeElement = null;
    this.html = html;
    this.children = [];
    let parent = this;
    for (const [, closing, tag, raw] of html.matchAll(/<(\/?)(\w+)([^>]*)>/g)) {
      if (closing) {
        parent = parent.parentElement;
        continue;
      }
      const attrs = {};
      for (const [, name, value] of raw.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[name] = value ?? "";
      const node = new Element(tag, attrs, parent);
      if (tag === "option" && "selected" in attrs) parent.value = node.value;
      if (tag !== "input") parent = node;
    }
  }
}
const local = "local-opus-en-zh";
const cloud = id => ({
  id, name: id, apiType: "openai_compatible", model: "original", baseUrl: "https://example.org", enabled: true,
});

async function setup(t, modelStatus = "READY") {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  writes.length = 0;
  t.after(() => assert.deepEqual(writes, []));
  globalThis.document = new Element("document");
  const add = new Element("button", { id: "engineAdd" }, document);
  const list = new Element("div", { id: "engineList" }, document);
  state.view = "other-settings";
  const rows = [cloud("a/b"), cloud("a-b"), { id: local, apiType: "local_ct2", modelStatus }];
  const save = (id, payload) => {
    const { apiKey, ...fields } = payload;
    const saved = { ...fields, id, name: fields.name.toUpperCase(), hasApiKey: Boolean(apiKey) };
    const row = rows.find(row => row.id === id);
    if (row) Object.assign(row, saved);
    else rows.push(saved);
    return saved;
  };
  t.mock.method(Api, "listTranslationEngines", async () => structuredClone(rows));
  t.mock.method(Api, "createTranslationEngine", async payload => save("created", payload));
  t.mock.method(Api, "updateTranslationEngine", async (id, payload) => save(id, payload));
  t.mock.method(Api, "deleteTranslationEngine", async id => rows.splice(rows.findIndex(row => row.id === id), 1));
  t.mock.method(Api, "validateTranslationEngine", async () => ({ available: true }));
  t.mock.method(Api, "downloadTranslationEngine", async () => {});
  const { initTranslationSettings } = await import("../js/ui-translation-settings.js?" + encodeURIComponent(t.name));
  initTranslationSettings();
  await settle();

  const card = id => list.querySelector('[data-engine-id="' + id + '"]');
  const field = (id, key) => card(id).querySelector('[data-field="' + key + '"]');
  const click = async (id, action) => {
    const button = card(id).querySelector('[data-action="' + action + '"]');
    assert.ok(button);
    const event = new Event("click");
    Object.defineProperty(event, "target", { value: button });
    list.dispatchEvent(event);
    await settle();
  };
  const refresh = async () => {
    document.dispatchEvent(new CustomEvent("viewchange", { detail: { view: state.view, settingsTab: "engines" } }));
    await settle();
  };
  const append = () => {
    add.dispatchEvent(new Event("click"));
    return list.lastElementChild.dataset.engineId;
  };
  return { list, add, rows, card, field, click, refresh, append };
}

const a = "a/b", b = "a-b";
test("validation preserves raw drafts and backward selection during both renders", async t => {
  const { field, click, list } = await setup(t);
  const changes = {
    name: "  edited  ", apiType: "anthropic_compatible", model: "new model",
    baseUrl: "https://new.test", apiKey: "secret",
  };
  for (const [key, value] of Object.entries(changes)) field(a, key).value = value;
  field(a, "enabled").checked = false;
  const original = field(a, "name");
  original.focus();
  original.setSelectionRange(2, 6, "backward");
  const verify = () => {
    assert.notEqual(field(a, "name"), original);
    for (const [key, value] of Object.entries(changes)) assert.equal(field(a, key).value, value);
    assert.equal(field(a, "enabled").checked, false);
    const focus = document.activeElement;
    assert.equal(focus, field(a, "name"));
    assert.deepEqual(focus.focusOptions, { preventScroll: true });
    assert.deepEqual([focus.selectionStart, focus.selectionEnd, focus.selectionDirection], [2, 6, "backward"]);
    assert.ok(!list.html.includes("secret"));
  };
  const validating = click(a, "validate");
  verify();
  await validating;
  assert.equal(Api.validateTranslationEngine.mock.callCount(), 1);
  assert.match(list.html, /检测成功/);
  verify();
});

const draftOf = (field, id) => ({
  name: field(id, "name").value,
  apiType: field(id, "apiType").value,
  model: field(id, "model").value,
  baseUrl: field(id, "baseUrl").value,
  apiKey: field(id, "apiKey").value,
  enabled: field(id, "enabled").checked,
});

function editCard(field, id, suffix = "draft") {
  field(id, "name").value = `name ${suffix}`;
  field(id, "apiType").value = "anthropic_compatible";
  field(id, "model").value = `model-${suffix}`;
  field(id, "baseUrl").value = `https://${suffix}.test`;
  field(id, "apiKey").value = `key-${suffix}`;
  field(id, "enabled").checked = false;
}

const expectedDraft = (suffix = "draft") => ({
  name: `name ${suffix}`,
  apiType: "anthropic_compatible",
  model: `model-${suffix}`,
  baseUrl: `https://${suffix}.test`,
  apiKey: `key-${suffix}`,
  enabled: false,
});

test("polling refresh during local model install keeps drafts and focus", async t => {
  const { field, list } = await setup(t, "DOWNLOADING");
  editCard(field, b, "poll");
  const focused = field(b, "baseUrl");
  focused.focus();
  focused.setSelectionRange(3, 8, "forward");
  t.mock.timers.tick(1500);
  await settle();
  await settle();
  assert.ok(Api.listTranslationEngines.mock.callCount() >= 2, "poll refresh reloads engines");
  assert.deepEqual(draftOf(field, b), expectedDraft("poll"));
  assert.equal(document.activeElement, field(b, "baseUrl"));
  assert.deepEqual(
    [document.activeElement.selectionStart, document.activeElement.selectionEnd, document.activeElement.selectionDirection],
    [3, 8, "forward"],
  );
  assert.ok(!list.html.includes("key-poll"));
});

test("saving another card keeps sibling drafts and shows saved server values", async t => {
  const { field, click } = await setup(t);
  editCard(field, a, "sibling");
  field(b, "name").value = "saved name";
  field(b, "model").value = "saved-model";
  await click(b, "save");
  assert.equal(Api.updateTranslationEngine.mock.callCount(), 1);
  assert.equal(field(b, "name").value, "SAVED NAME", "saved card reflects normalized server value");
  assert.equal(field(b, "model").value, "saved-model");
  assert.deepEqual(draftOf(field, a), expectedDraft("sibling"));
});

test("saving a card clears its own draft so later redraws show server values", async t => {
  const { field, click, refresh } = await setup(t);
  field(a, "name").value = "mine";
  await click(a, "save");
  assert.equal(field(a, "name").value, "MINE");
  await refresh();
  assert.equal(field(a, "name").value, "MINE");
});

test("adding a new engine keeps existing drafts, and unsaved new cards survive refreshes", async t => {
  const { field, list, append, refresh, click } = await setup(t);
  editCard(field, a, "keep");
  const first = append();
  const second = append();
  const newCards = list.querySelectorAll(".engine-card").filter(card => card.dataset.engineId === "new");
  assert.equal(newCards.length, 2);
  assert.notEqual(newCards[0].dataset.draftKey, newCards[1].dataset.draftKey);
  assert.deepEqual(draftOf(field, a), expectedDraft("keep"));
  newCards[0].querySelector('[data-field="name"]').value = "first new";
  newCards[0].querySelector('[data-field="apiKey"]').value = "new-secret";
  newCards[1].querySelector('[data-field="model"]').value = "second-model";
  await refresh();
  const after = list.querySelectorAll(".engine-card").filter(card => card.dataset.engineId === "new");
  assert.equal(after.length, 2, "unsaved new cards survive a refresh");
  assert.equal(after[0].querySelector('[data-field="name"]').value, "first new");
  assert.equal(after[0].querySelector('[data-field="apiKey"]').value, "new-secret");
  assert.equal(after[1].querySelector('[data-field="model"]').value, "second-model");
  assert.deepEqual(draftOf(field, a), expectedDraft("keep"));
  assert.ok(!list.html.includes("new-secret"));

  // 保存其中一张新卡片：它变成已保存引擎，另一张未保存卡片仍在。
  after[0].querySelector('[data-field="baseUrl"]').value = "https://first.test";
  after[0].querySelector('[data-field="model"]').value = "first-model";
  const saveButton = after[0].querySelector('[data-action="save"]');
  const event = new Event("click");
  Object.defineProperty(event, "target", { value: saveButton });
  list.dispatchEvent(event);
  await settle();
  assert.equal(Api.createTranslationEngine.mock.callCount(), 1);
  const remaining = list.querySelectorAll(".engine-card").filter(card => card.dataset.engineId === "new");
  assert.equal(remaining.length, 1);
  assert.equal(remaining[0].querySelector('[data-field="model"]').value, "second-model");
  assert.ok(list.querySelector('[data-engine-id="created"]'));
  assert.equal(field("created", "name").value, "FIRST NEW");
  void first; void second; void click;
});

test("a deleted engine does not reappear and its draft is dropped", async t => {
  const { field, click, refresh, list, rows } = await setup(t);
  editCard(field, a, "gone");
  editCard(field, b, "stay");
  await click(a, "delete");
  assert.equal(list.querySelector('[data-engine-id="a/b"]'), null);
  await refresh();
  assert.equal(list.querySelector('[data-engine-id="a/b"]'), null);
  assert.deepEqual(draftOf(field, b), expectedDraft("stay"));
  // 同 id 的引擎若之后重新出现，不应带回旧草稿。
  rows.push(cloud("a/b"));
  await refresh();
  assert.equal(field(a, "name").value, "a/b");
  assert.equal(field(a, "apiKey").value, "");
});

test("every input and select has a unique id referenced by a label", async t => {
  const { list, append } = await setup(t);
  append();
  const controls = list.querySelectorAll("input").concat(list.querySelectorAll("select"));
  assert.ok(controls.length >= 6 * 3 + 1);
  const ids = controls.map(control => control.id);
  assert.ok(ids.every(Boolean), "every control has an id");
  assert.equal(new Set(ids).size, ids.length, "ids are unique");
  const labels = list.querySelectorAll("label");
  for (const control of controls) {
    assert.ok(labels.some(label => label.attrs.for === control.id), `label for ${control.id}`);
  }
});

test("API key drafts stay in memory and survive redraws without storage writes", async t => {
  const { field, click, list } = await setup(t);
  field(a, "apiKey").value = "memory-only-secret";
  await click(b, "validate");
  assert.equal(field(a, "apiKey").value, "memory-only-secret");
  assert.ok(!list.html.includes("memory-only-secret"));
  assert.deepEqual(writes, []);
});

function mountToast(t) {
  const node = new Element("div", { id: "toast" }, document);
  node.classList = { add() {}, remove() {} };
  globalThis.requestAnimationFrame = callback => callback();
  t.after(() => { delete globalThis.requestAnimationFrame; });
  return () => node.querySelector("span")?.textContent;
}

const requestCounts = () => [
  Api.listTranslationEngines, Api.createTranslationEngine, Api.updateTranslationEngine,
  Api.validateTranslationEngine, Api.deleteTranslationEngine, Api.downloadTranslationEngine,
].map(method => method.mock.callCount());

test("changing a saved key's destination requires re-entry even after a draft redraw", async t => {
  const { rows, field, click, refresh } = await setup(t);
  rows[1].hasApiKey = true;
  await refresh();
  const message = mountToast(t);
  editCard(field, b);
  field(b, "apiKey").value = "";
  const expected = draftOf(field, b);
  for (const key of ["", "   "]) {
    field(b, "apiKey").value = key;
    field(b, "baseUrl").focus();
    const before = requestCounts();
    await click(b, "save");
    assert.deepEqual(requestCounts(), before);
    assert.equal(message(), "修改接口地址（Base URL）时必须同时重新填写 API Key，以防已有密钥被发送到新地址");
    for (const redraw of [false, true]) {
      if (redraw) await refresh();
      assert.deepEqual(draftOf(field, b), { ...expected, apiKey: key });
      assert.equal(document.activeElement, field(b, "apiKey"));
    }
  }
  field(b, "apiKey").value = "  replacement  ";
  await click(b, "save");
  assert.equal(Api.updateTranslationEngine.mock.callCount(), 1);
  assert.deepEqual(Api.updateTranslationEngine.mock.calls[0].arguments, [b, { ...expected, apiKey: "replacement" }]);
  assert.equal(field(b, "apiKey").value, "");
});

const endpoint = "https://example.org/v1";
for (const [label, original, url, key] of [
  ["key only", endpoint, endpoint, "replacement"],
  ["remove trailing slashes", `  ${endpoint}///  `, endpoint, ""],
  ["add trailing slashes and spaces", endpoint, `  ${endpoint}///  `, ""],
]) {
  test("saved key permits equivalent URL edits: " + label, async t => {
    const { rows, field, click, refresh } = await setup(t);
    Object.assign(rows[0], { hasApiKey: true, baseUrl: original });
    await refresh();
    field(a, "baseUrl").value = url;
    field(a, "apiKey").value = key;
    await click(a, "save");
    assert.equal(Api.updateTranslationEngine.mock.callCount(), 1);
    const [id, payload] = Api.updateTranslationEngine.mock.calls[0].arguments;
    assert.equal(id, a);
    assert.equal(payload.baseUrl, url.trim());
    assert.equal(payload.apiKey, key);
  });
}

test("keyless updates and new engines allow local network addresses, CPU saves without a URL", async t => {
  const { field, click, append } = await setup(t);
  field(a, "baseUrl").value = "http://localhost:8080/v1";
  await click(a, "save");
  const id = append();
  editCard(field, id);
  field(id, "apiKey").value = "";
  field(id, "baseUrl").value = "https://192.168.1.10:8443";
  await click(id, "save");
  await click(local, "save");
  assert.deepEqual(Api.updateTranslationEngine.mock.calls.map(({ arguments: [id, payload] }) =>
    [id, payload.baseUrl, payload.apiKey]), [[a, "http://localhost:8080/v1", ""], [local, "", null]]);
  assert.equal(Api.createTranslationEngine.mock.callCount(), 1);
  assert.equal(Api.createTranslationEngine.mock.calls[0].arguments[0].baseUrl, "https://192.168.1.10:8443");
});

test("invalid cloud URLs show a warning before create or update", async t => {
  const { field, click, append } = await setup(t);
  const message = mountToast(t);
  const id = append();
  editCard(field, id);
  const before = requestCounts();
  for (const target of [a, id]) {
    for (const url of ["example.org", "ftp://example.org", "https://", "http:///path", "http:example.org",
      "https://host:65536", "https://host:abc", "http://host/a b", "http://host\\suffix", "https://host/a\u0001b"]) {
      field(target, "baseUrl").value = url;
      await click(target, "save");
      assert.deepEqual(requestCounts(), before, url);
      assert.match(message(), /有效.*https?:\/\//i);
    }
  }
});
