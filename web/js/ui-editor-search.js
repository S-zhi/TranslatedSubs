/* 字幕编辑器全局查找与批量替换模块。 */

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function resolveDocLists(docOrEntries, locale) {
  if (Array.isArray(docOrEntries)) {
    return [{ key: "entries", list: docOrEntries }];
  }
  if (!docOrEntries || typeof docOrEntries !== "object") return [];
  const targets = [];
  if ((locale === "original" || locale === "both") && Array.isArray(docOrEntries.original)) {
    targets.push({ key: "original", list: docOrEntries.original });
  }
  if ((locale === "translated" || locale === "both") && Array.isArray(docOrEntries.translated)) {
    targets.push({ key: "translated", list: docOrEntries.translated });
  }
  return targets;
}

function entryCountFor(docOrEntries) {
  if (Array.isArray(docOrEntries)) return docOrEntries.length;
  if (!docOrEntries || typeof docOrEntries !== "object") return 0;
  return Math.max(
    Array.isArray(docOrEntries.original) ? docOrEntries.original.length : 0,
    Array.isArray(docOrEntries.translated) ? docOrEntries.translated.length : 0,
  );
}

/**
 * 统计并在文本中执行字面量替换，避免正则特殊字符和 $1 反向引用歧义。
 */
export function replaceTextOccurrences(text, query, replacement, { caseSensitive = false } = {}) {
  const source = String(text ?? "");
  const needle = String(query ?? "");
  const next = String(replacement ?? "");
  if (!needle) return { text: source, count: 0 };

  if (caseSensitive) {
    if (!source.includes(needle)) return { text: source, count: 0 };
    const parts = source.split(needle);
    return { text: parts.join(next), count: parts.length - 1 };
  }

  const re = new RegExp(escapeRegExp(needle), "gi");
  let count = 0;
  const replaced = source.replace(re, () => {
    count += 1;
    return next;
  });
  return { text: replaced, count };
}

/**
 * 在原文/译文或双语条目中查找匹配关键字的字幕行索引列表。
 */
export function searchEntries(docOrEntries, query, { locale = "both", caseSensitive = false } = {}) {
  const needle = String(query ?? "");
  if (!needle) return [];

  const lists = resolveDocLists(docOrEntries, locale);
  if (lists.length === 0) return [];

  const total = entryCountFor(docOrEntries);
  const normalizedNeedle = caseSensitive ? needle : needle.toLowerCase();
  const matches = [];

  for (let i = 0; i < total; i += 1) {
    const matched = lists.some(({ list }) => {
      const text = String(list[i]?.text ?? "");
      if (!text) return false;
      return caseSensitive
        ? text.includes(normalizedNeedle)
        : text.toLowerCase().includes(normalizedNeedle);
    });
    if (matched) matches.push(i);
  }
  return matches;
}

/**
 * 替换指定索引字幕行中的关键字，返回变更统计并就地更新条目对象。
 */
export function replaceEntry(
  docOrEntries,
  index,
  query,
  replacement,
  { locale = "both", caseSensitive = false } = {},
) {
  const needle = String(query ?? "");
  if (!needle || !Number.isInteger(index) || index < 0) {
    return { changed: false, replacements: 0, locales: [] };
  }
  const lists = resolveDocLists(docOrEntries, locale);
  let totalReplacements = 0;
  const changedLocales = [];

  for (const { key, list } of lists) {
    const entry = list[index];
    if (!entry) continue;
    const res = replaceTextOccurrences(entry.text, needle, replacement, { caseSensitive });
    if (res.count > 0) {
      list[index] = { ...entry, text: res.text };
      totalReplacements += res.count;
      changedLocales.push(key);
    }
  }

  return {
    changed: totalReplacements > 0,
    replacements: totalReplacements,
    locales: changedLocales,
  };
}

/**
 * 批量替换所有命中条目，返回修改行数、总替换次数及受影响索引列表。
 */
export function replaceAll(
  docOrEntries,
  query,
  replacement,
  { locale = "both", caseSensitive = false } = {},
) {
  const indices = searchEntries(docOrEntries, query, { locale, caseSensitive });
  let totalReplacements = 0;
  const changedIndices = [];

  for (const idx of indices) {
    const res = replaceEntry(docOrEntries, idx, query, replacement, { locale, caseSensitive });
    if (res.changed) {
      changedIndices.push(idx);
      totalReplacements += res.replacements;
    }
  }

  return {
    changedCount: changedIndices.length,
    totalReplacements,
    changedIndices,
  };
}

/**
 * 创建字幕编辑器查找替换栏控制器。
 */
export function createEditorSearchController({
  barEl,
  searchInput,
  replaceInput,
  localeSelect,
  caseBtn,
  countEl,
  prevBtn,
  nextBtn,
  replaceOneBtn,
  replaceAllBtn,
  getDoc = () => null,
  onNavigate = () => {},
  onMatchesChange = () => {},
  onReplace = () => {},
} = {}) {
  let matches = [];
  let cursor = -1;
  let caseSensitive = false;
  let listenersBound = false;

  function currentLocale() {
    const value = localeSelect?.value;
    if (value === "original" || value === "translated" || value === "both") return value;
    return "both";
  }

  function updateCountLabel() {
    if (!countEl) return;
    if (matches.length === 0 || cursor < 0) {
      countEl.textContent = `0/${matches.length}`;
    } else {
      countEl.textContent = `${cursor + 1}/${matches.length}`;
    }
  }

  function updateCaseButton() {
    if (!caseBtn) return;
    caseBtn.classList.toggle("is-active", caseSensitive);
    caseBtn.setAttribute("aria-pressed", String(caseSensitive));
  }

  function refresh({ preserveCursor = true, navigate = false, afterIndex = -1 } = {}) {
    const doc = getDoc();
    const query = searchInput?.value || "";
    const prevIndex = cursor >= 0 ? matches[cursor] : -1;
    matches = doc && query ? searchEntries(doc, query, { locale: currentLocale(), caseSensitive }) : [];

    if (matches.length === 0) {
      cursor = -1;
    } else if (afterIndex >= 0) {
      const nextPos = matches.findIndex((idx) => idx > afterIndex);
      cursor = nextPos >= 0 ? nextPos : 0;
    } else if (preserveCursor && prevIndex >= 0) {
      const exact = matches.indexOf(prevIndex);
      if (exact >= 0) {
        cursor = exact;
      } else {
        const nextPos = matches.findIndex((idx) => idx >= prevIndex);
        cursor = nextPos >= 0 ? nextPos : 0;
      }
    } else {
      cursor = 0;
    }

    updateCountLabel();
    const activeMatchIndex = cursor >= 0 ? matches[cursor] : -1;
    onMatchesChange(matches, activeMatchIndex);
    if (navigate && activeMatchIndex >= 0) {
      onNavigate(activeMatchIndex);
    }
    return matches;
  }

  function stepMatch(delta) {
    if (matches.length === 0) {
      refresh({ preserveCursor: false, navigate: true });
      return -1;
    }
    cursor = (cursor + delta + matches.length) % matches.length;
    updateCountLabel();
    const target = matches[cursor];
    onMatchesChange(matches, target);
    onNavigate(target);
    return target;
  }

  function applyReplaceOne() {
    const doc = getDoc();
    const query = searchInput?.value || "";
    if (!doc || !query) return null;
    if (matches.length === 0 || cursor < 0) {
      refresh({ preserveCursor: false, navigate: false });
      if (matches.length === 0 || cursor < 0) return null;
    }
    const targetIndex = matches[cursor];
    const replacement = replaceInput?.value ?? "";
    const result = replaceEntry(doc, targetIndex, query, replacement, {
      locale: currentLocale(),
      caseSensitive,
    });
    if (result.changed) {
      onReplace({ changedIndices: [targetIndex], result });
      refresh({ afterIndex: targetIndex, navigate: true });
    }
    return result;
  }

  function applyReplaceAll() {
    const doc = getDoc();
    const query = searchInput?.value || "";
    if (!doc || !query) return null;
    const replacement = replaceInput?.value ?? "";
    const result = replaceAll(doc, query, replacement, {
      locale: currentLocale(),
      caseSensitive,
    });
    if (result.changedCount > 0) {
      onReplace({ changedIndices: result.changedIndices, result, isAll: true });
      refresh({ preserveCursor: false, navigate: false });
    }
    return result;
  }

  function bindEvents() {
    if (listenersBound) return;
    listenersBound = true;
    searchInput?.addEventListener("input", () => refresh({ preserveCursor: false, navigate: true }));
    searchInput?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) {
        event.preventDefault?.();
        stepMatch(event.shiftKey ? -1 : 1);
      }
    });
    localeSelect?.addEventListener("change", () => refresh({ preserveCursor: false, navigate: true }));
    caseBtn?.addEventListener("click", () => {
      caseSensitive = !caseSensitive;
      updateCaseButton();
      refresh({ preserveCursor: false, navigate: true });
    });
    prevBtn?.addEventListener("click", () => stepMatch(-1));
    nextBtn?.addEventListener("click", () => stepMatch(1));
    replaceOneBtn?.addEventListener("click", () => applyReplaceOne());
    replaceAllBtn?.addEventListener("click", () => applyReplaceAll());
  }

  bindEvents();
  updateCaseButton();
  updateCountLabel();

  return {
    setVisible(visible) {
      if (barEl) barEl.hidden = !visible;
    },
    refresh,
    stepMatch,
    applyReplaceOne,
    applyReplaceAll,
    getState() {
      return {
        matches: [...matches],
        cursor,
        activeMatchIndex: cursor >= 0 ? matches[cursor] : -1,
        caseSensitive,
        locale: currentLocale(),
      };
    },
    reset() {
      matches = [];
      cursor = -1;
      updateCountLabel();
      onMatchesChange([], -1);
    },
  };
}
