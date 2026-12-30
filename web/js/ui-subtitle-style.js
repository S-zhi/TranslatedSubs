import { Api } from "./api.js";
import { $, el } from "./utils.js";
import { toast } from "./toast.js";
import { expand, sample } from "./subtitle-preview.js";

const loadedFonts = new Map();
async function ensureFonts(catalog, preview, hint) {
  if (!globalThis.FontFace || !document.fonts) return;
  const fonts = catalog.fonts.filter(f => f.name === preview.family || f.name === preview.fallback);
  for (const font of fonts) {
    for (const weight of [400, 700]) {
      const key = font.fingerprint + weight;
      if (!loadedFonts.has(key)) {
        loadedFonts.set(key, Api.subtitleFont(font.id, weight, font.fingerprint).then(async bytes => {
          const face = new FontFace(font.name, bytes, { weight: String(weight) });
          document.fonts.add(await face.load());
        }));
      }
      try { await loadedFonts.get(key); }
      catch { hint.textContent = "预览字体加载失败"; return; }
    }
  }
}

const preset = name => ({ kind: "preset", preset: name });
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const disabledHint = "仅硬字幕可调整样式，软字幕外观由播放器决定。";
const discard = "放弃未保存的样式调整？";

export function initStyleSample() {
  const form = $("#taskForm"), preview = $("#subtitleSample"), select = $("#subtitleStyle");
  if (!preview || !select) return;
  const hint = $("#subtitleStyleHint");
  const initial = hint.textContent;
  let catalog, seq = 0;
  function draw() {
    const hard = form.elements.needSubtitle.value === "on" && form.elements.burn.value === "hard";
    select.disabled = !hard;
    preview.hidden = !hard || !catalog;
    hint.textContent = hard ? initial : disabledHint;
    if (!preview.hidden) {
      const choice = select.value ? preset(select.value) : catalog.defaultSelection;
      const selected = expand(catalog, choice);
      sample(preview, selected);
      void ensureFonts(catalog, selected, hint);
    }
  }
  async function refresh() {
    const request = ++seq;
    try {
      const next = await Api.subtitleStyles();
      if (request === seq) { catalog = next; draw(); }
    } catch { if (request === seq) hint.textContent = "样式加载失败"; }
  }
  form.addEventListener("change", draw);
  document.addEventListener("subtitle-default-change", refresh);
  document.addEventListener("viewchange", e => { if (e.detail?.view === "tasks") refresh(); });
  if (globalThis.ResizeObserver) new ResizeObserver(draw).observe(select);
  draw();
  refresh();
}

export function orderLabels(task) {
  const from = task.sourceLang?.split("-")[0], to = task.targetLang?.split("-")[0];
  if (from === "en" && to === "zh") return ["中文在上 / 英文在下", "英文在上 / 中文在下"];
  if (from === "zh" && to === "en") return ["英文在上 / 中文在下", "中文在上 / 英文在下"];
  return ["译文在上 / 原文在下", "原文在上 / 译文在下"];
}

export function createStylePanel(task, select, player, changed, isCurrent) {
  const panel = $("#stylePanel"), fields = $("#styleFields"), hint = $("#styleHint");
  if (!panel || !fields || !Api.subtitleStyles) return null;
  let catalog, saved, draft, preview, revision, rendered, invalid = false, failed = false;
  let hard = task.burn === "hard", busy = false, pending = false, missing = false;
  const bilingual = task.mode === "bilingual";
  const download = $("#exportSavedAss");
  if (download && !window.SUBTRANS_DESKTOP?.enabled) {
    download.href = Api.downloadUrl(task.id, "subtitle", { format: "ass" });
    download.hidden = false;
  }
  const controls = [];
  const dirty = () => invalid || !equal(saved, draft);
  const valid = () => !!draft && !invalid && !!catalog.fonts.length;
  const redraw = () => {
    player.syncEntries();
    if (missing && hard && preview) sample($("#styleSample"), preview, bilingual);
  };
  function sync() {
    const disabled = !hard || busy || pending || !catalog;
    select.disabled = fields.disabled = disabled;
    const current = select.options?.[0];
    if (current) current.textContent = draft?.kind === "custom" ? "自定义样式" : "跟随任务设置";
    $("#styleSample").hidden = !missing || !hard;
    if (!hard) hint.textContent = disabledHint;
    else if (!catalog) hint.textContent = failed ? "样式加载失败" : "加载中";
    else if (!catalog.fonts.length) hint.textContent = "请安装 Noto CJK 字体并检查 FFmpeg/libass";
    else if (invalid) hint.textContent = "请按标注范围输入";
    else if (!catalog.fonts.some(f => f.id === preview.style.fontId)) {
      hint.textContent = `字体 ${preview.style.fontId} 不可用，将使用 ${preview.family}`;
    } else if (dirty()) hint.textContent = "样式未保存";
    else hint.textContent = revision !== rendered ? "样式已保存，成片待重新烧录。" : "";
  }
  function activate() {
    if (!hard || !preview) return;
    player.showSource();
    redraw();
  }
  function load(choice) {
    draft = structuredClone(choice);
    preview = expand(catalog, draft);
    void ensureFonts(catalog, preview, hint);
    invalid = false;
    select.value = draft.preset || "";
    for (const { input, path } of controls) {
      const value = path.reduce((v, k) => v[k], preview.style);
      if (preview.preset && path[0] === "fontId" && !catalog.fonts.some(f => f.id === value)) {
        input.value = catalog.fallbackFontId || "";
      } else if (input.type === "checkbox") input.checked = value;
      else input.value = value;
    }
    sync();
    changed();
    redraw();
  }
  function edit() {
    const style = structuredClone(preview.style);
    invalid = false;
    for (const { input, path } of controls) {
      if (!input.validity.valid) { invalid = true; continue; }
      const parent = path.slice(0, -1).reduce((v, k) => v[k], style);
      const value = input.type === "number" ? input.valueAsNumber
        : input.type === "checkbox" ? input.checked
        : input.type === "color" ? input.value.toUpperCase() : input.value;
      if (value !== "") parent[path.at(-1)] = value;
    }
    draft = equal(style, preview.template.style) ? preset(style.basePreset) : { kind: "custom", style };
    preview = expand(catalog, draft);
    void ensureFonts(catalog, preview, hint);
    select.value = draft.preset || "";
    sync();
    changed();
    activate();
  }
  function control(label, key, type, options = []) {
    const path = key.split(".");
    const input = el(type === "select" ? "select" : "input");
    let range = "";
    if (type === "select") {
      for (const [value, text] of options) input.append(new Option(text, value));
      input.setAttribute("aria-label", label);
      fields.append(input);
    } else {
      input.type = type;
      if (type === "number") {
        const [min, max, step] = catalog.limits[path.at(-1)];
        Object.assign(input, { min, max, step, required: true });
        range = "(" + min + "–" + max + ")";
      }
      const wrap = el("label");
      const title = el("span");
      title.textContent = label;
      wrap.append(title);
      if (range) {
        const bounds = el("small");
        bounds.textContent = range;
        wrap.append(bounds);
      }
      wrap.append(input);
      fields.append(wrap);
    }
    input.addEventListener("input", edit);
    controls.push({ input, path });
  }
  async function save() {
    if (!dirty()) return revision;
    if (invalid || !draft) throw new Error();
    const selection = structuredClone(draft);
    const result = await Api.taskStyle(task.id, { expectedRevision: revision, selection });
    saved = result.selection;
    revision = result.revision;
    rendered = result.renderedStyleRevision;
    if (isCurrent()) { sync(); changed(); toast("样式已保存，成片待重新烧录。"); }
    return revision;
  }
  async function setDefault(reset) {
    if (reset && !confirm("重置全局默认样式？")) return;
    await Api.setDefaultStyle(reset ? null : draft, catalog.revision);
    document.dispatchEvent(new Event("subtitle-default-change"));
    catalog = await Api.subtitleStyles();
    if (isCurrent()) toast("后续新任务将使用更新后的默认样式");
  }
  function action(text, run, needsValid = false) {
    const button = el("button", "btn btn--ghost btn--sm");
    button.type = "button";
    button.textContent = text;
    button.onclick = async () => {
      if (needsValid && !valid()) return sync();
      pending = true;
      sync();
      changed();
      try { await run(); }
      catch (e) {
        if (isCurrent()) toast(e.status === 409 ? "样式已更改，请重新加载" : "样式保存失败");
      } finally {
        pending = false;
        if (isCurrent()) { sync(); changed(); }
      }
    };
    fields.append(button);
  }
  function build() {
    control("字体", "fontId", "select", catalog.fonts.map(f => [f.id, f.name]));
    for (const key of bilingual ? ["primary", "secondary"] : ["primary"]) {
      const heading = el("strong");
      heading.textContent = key === "primary" ? "译文" : "原文";
      fields.append(heading);
      control("字号", key + ".size720", "number");
      control("文字颜色", key + ".text.rgb", "color");
      control("文字不透明度", key + ".text.opacity", "number");
      control("描边颜色", key + ".outline.rgb", "color");
      control("描边不透明度", key + ".outline.opacity", "number");
      control("描边粗细", key + ".outline.width720", "number");
    }
    control("背景框", "box.enabled", "checkbox");
    control("背景颜色", "box.rgb", "color");
    control("背景不透明度", "box.opacity", "number");
    control("底部边距 (%)", "bottomPercent", "number");
    if (bilingual) {
      const [translation, original] = orderLabels(task);
      control("双语顺序", "order", "select", [["translation_top", translation], ["original_top", original]]);
    }
    action("保存当前任务样式", save, true);
    action("设为默认样式", () => setDefault(false), true);
    action("恢复默认", () => { load(catalog.defaultSelection); activate(); });
    action("重置全局默认", () => setDefault(true));
  }
  fields.replaceChildren();
  panel.ontoggle = () => { if (panel.open) activate(); };
  select.onchange = () => {
    if (dirty() && !confirm(discard)) { select.value = draft.preset || ""; return; }
    load(select.value ? preset(select.value) : saved);
    panel.open = true;
    activate();
  };
  sync();
  Promise.all([Api.subtitleStyles(), Api.taskStyle(task.id)]).then(([data, result]) => {
    if (!isCurrent()) return;
    catalog = data;
    saved = result.selection;
    revision = result.revision;
    rendered = result.renderedStyleRevision;
    build();
    load(saved);
    if (panel.open) activate();
  }).catch(() => { failed = true; if (isCurrent()) sync(); });
  return {
    dirty, valid, save,
    get preview() { return hard ? preview : null; },
    get blocked() { return pending || missing || (hard && !valid()); },
    get label() { return draft?.preset ? preview.template.label : preview?.family; },
    setMode(mode, locked) { hard = mode === "hard"; busy = locked; sync(); },
    setMissing(value) { missing = value; sync(); redraw(); },
    published(value) { rendered = value; sync(); },
  };
}
