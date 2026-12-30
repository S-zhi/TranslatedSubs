// The translated SRT already contains the original in bilingual mode.
export function captionLines(text, bilingual, order) {
  const lines = (text || "").split(/\r\n?|\n/).map(s => s.trim()).filter(Boolean);
  if (!bilingual || lines.length !== 2) return lines.length ? [["primary", lines.join("\n")]] : [];
  const pair = [["secondary", lines[0]], ["primary", lines[1]]];
  return order === "original_top" ? pair : pair.reverse();
}

export function contentRect(video, stage, width, height) {
  const k = Math.min(video.width / width, video.height / height);
  return {
    width: width * k, height: height * k,
    left: video.left - stage.left + (video.width - width * k) / 2,
    top: video.top - stage.top + (video.height - height * k) / 2,
  };
}

export function rgba({ rgb, opacity }) {
  const alpha = 1 - Math.round((100 - opacity) * 255 / 100) / 255;
  return "rgba(" + rgb.slice(1).match(/../g).map(x => parseInt(x, 16)).concat(alpha).join(",") + ")";
}

export function expand(catalog, choice) {
  const template = catalog.templates.find(t => t.preset === (choice.preset || choice.style.basePreset));
  const style = choice.style || template.style;
  const font = id => catalog.fonts.find(f => f.id === id)?.name;
  const fallback = font(catalog.fallbackFontId);
  return { style, template, family: font(style.fontId) || fallback, fallback,
    preset: choice.kind === "preset" };
}

export function paint(layer, rect, entries, bilingual, preview) {
  layer.replaceChildren();
  layer.className = "subtitle-overlay";
  layer.setAttribute("data-i18n-ignore", "");
  Object.assign(layer.style, {
    width: rect.width + "px", height: rect.height + "px",
    left: rect.left + "px", top: rect.top + "px",
  });
  if (!entries.length) return;
  const { style, template, family, fallback, preset } = preview || {};
  const metrics = template?.metrics;
  const short = Math.min(rect.width, rect.height);
  const scale = short / 720;
  const gap = rect.height * (metrics?.line_gap_ratio || 0);
  const inset = style?.box.enabled ? 4 * scale : 0;
  Object.assign(layer.style, {
    paddingBottom: rect.height * (style ? style.bottomPercent / 100 : 0.05) + "px",
    paddingInline: rect.width * (metrics?.margin_h_ratio || 0) + "px",
    gap: Math.max(gap, 2 * inset) + "px",
    fontFamily: family ? '"' + family + '","' + fallback + '",sans-serif' : "sans-serif",
  });
  for (const entry of entries.slice().reverse()) {
    for (const [key, text] of captionLines(entry.text, bilingual && !!style, style?.order)) {
      const line = document.createElement("div");
      const ink = document.createElement("span");
      ink.textContent = text;
      line.dir = "auto";
      if (style) {
        const role = style[key];
        const metric = metrics[key];
        const size = role.size720 === template.style[key].size720
          ? short * metric.font_ratio : scale * role.size720;
        const outline = preset && metric.border_style === 3 ? 0 : scale * role.outline.width720;
        // libass uses the face's ascender + descender. Noto CJK has 1448 units per 1000 em.
        Object.assign(line.style, { fontSize: size / 1.448 + "px", lineHeight: size + "px",
          fontWeight: metric.bold ? "700" : "400", color: rgba(role.text) });
        Object.assign(ink.style, {
          webkitTextStroke: 2 * outline + "px " + rgba(role.outline), paintOrder: "stroke fill",
          backgroundColor: style.box.enabled ? rgba(style.box) : "transparent",
          padding: inset + "px",
        });
      } else {
        Object.assign(line.style, { fontSize: short / 22 + "px", color: "white", background: "#000b" });
      }
      line.append(ink);
      layer.append(line);
    }
  }
}

export function sample(container, preview, bilingual = true) {
  const width = container.clientWidth;
  if (!width) return;
  const layer = document.createElement("div");
  container.replaceChildren(layer);
  paint(layer, { width, height: width * 9 / 16, left: 0, top: 0 },
    [{ text: bilingual ? "Hello, world!\n你好，世界！" : "你好，世界！" }], bilingual, preview);
}

export function activeCues(entries, time) {
  return entries.filter(cue => cue.start <= time && time < cue.end);
}
