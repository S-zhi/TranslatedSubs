const segmenter = typeof Intl.Segmenter === "function"
  ? new Intl.Segmenter(undefined, { granularity: "grapheme" })
  : null;

export function graphemes(text) {
  return segmenter ? Array.from(segmenter.segment(text), part => part.segment) : Array.from(text);
}

// Offsets are UTF-16 indices, like textarea.selectionStart and String.slice.
export function chooseTextCut(text, ratio = 0.5, mode = "middle") {
  const multiline = text.includes("\n");
  if (mode === "middle" && multiline) {
    const lines = text.split("\n");
    const half = Math.ceil(lines.length / 2);
    const cut = lines.slice(0, half).join("\n").length;
    return { cut, left: text.slice(0, cut), right: text.slice(cut + 1) };
  }
  const chars = graphemes(text);
  const first = chars.findIndex(c => c.trim());
  let last = chars.length - 1;
  while (last >= 0 && !chars[last].trim()) last--;
  if (first < 0 || first === last) {
    return { cut: text.length, left: text, right: "", singleChar: first >= 0 };
  }

  const target = ratio * chars.length;
  let bestSpace = null;
  let bestPunctuation = null;
  const nearer = (best, i) => best === null || Math.abs(i - target) < Math.abs(best - target);
  for (let i = first + 1; i <= last; i++) {
    if (!chars[i].trim() && nearer(bestSpace, i)) bestSpace = i;
    if (/^[，。、；：！？,.;:!?]$/u.test(chars[i - 1]) && nearer(bestPunctuation, i)) {
      bestPunctuation = i;
    }
  }
  const fallback = Math.max(first + 1, Math.min(last, Math.round(target)));
  let boundary = bestSpace ?? bestPunctuation ?? fallback;
  if (/\p{Script=Han}/u.test(text) && bestPunctuation !== null && nearer(bestSpace, bestPunctuation)) {
    boundary = bestPunctuation;
  }
  // A newline alone shouldn't override the ratio in unspaced text.
  if (multiline && bestPunctuation === null && !/[^\S\r\n]/u.test(text)) {
    const wordChar = c => /^[\p{L}\p{N}]/u.test(c) && !/^\p{Script=Han}/u.test(c);
    if (!wordChar(chars[fallback - 1]) || !wordChar(chars[fallback])) boundary = fallback;
  }
  const cut = chars.slice(0, boundary).join("").length;
  return { cut, left: text.slice(0, cut).trimEnd(), right: text.slice(cut).trimStart() };
}

export function planSplit({ doc, locales, index, mode = "middle", playhead, caret }) {
  const present = locales.filter(locale => doc[locale]?.[index]);
  const timing = doc.translated?.[index] || doc.original?.[index];
  const fail = reason => ({ ok: false, reason });
  if (!timing || !present.length) return fail("没有可编辑的字幕");
  const start = Math.round(timing.start * 1000);
  const end = Math.round(timing.end * 1000);
  const duration = end - start;
  if (duration < 400) return fail("当前条目时长太短，无法再拆分");

  let ratio = 0.5;
  let time = start + duration / 2;
  if (mode === "playhead") {
    if (!Number.isFinite(playhead)) return fail("播放器尚未加载");
    time = playhead * 1000;
    if (time <= start || time >= end) return fail("播放头不在当前字幕内");
    if (time <= start + 100 || time >= end - 100) return fail("拆分点太靠近字幕起止时间");
    ratio = (time - start) / duration;
  } else if (mode === "caret") {
    if (!caret || !present.includes(caret.locale)) return fail("请先在本条字幕中放置光标");
    const text = doc[caret.locale][index].text || "";
    const chars = graphemes(text);
    let offset = 0;
    let count = 0;
    while (count < chars.length && offset < caret.offset) offset += chars[count++].length;
    if (offset !== caret.offset || !count || count === chars.length) {
      return fail("请将光标放在两个完整字符之间");
    }
    ratio = count / chars.length;
    time = start + duration * ratio;
    if (time < start + 100 || time > end - 100) return fail("拆分点太靠近字幕起止时间");
  }

  const cuts = {};
  const parts = {};
  let singleChar = false;
  for (const locale of present) {
    const text = doc[locale][index].text || "";
    const split = mode === "caret" && locale === caret.locale
      ? { cut: caret.offset, left: text.slice(0, caret.offset), right: text.slice(caret.offset) }
      : chooseTextCut(text, ratio, mode);
    cuts[locale] = split.cut;
    parts[locale] = [split.left, split.right];
    if (split.singleChar) singleChar = true;
  }
  return { ok: true, cutTime: Math.round(time) / 1000, cuts, parts, singleChar };
}
