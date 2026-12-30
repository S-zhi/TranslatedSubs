const tracks = ["original", "translated"];

// Entries contain only scalar fields. Keep all fields for restoration, including IDs.
export function snapshot(doc) {
  return Object.fromEntries(tracks.map(locale => [
    locale, (doc?.[locale] || []).map(entry => entry && { ...entry }),
  ]));
}

function sameEntry(entry, other) {
  return entry === other || (entry && other && entry.index === other.index
    && entry.start === other.start && entry.end === other.end && entry.text === other.text);
}

export function firstChangedRow(before, after) {
  const count = Math.max(...tracks.map(locale => Math.max(
    before[locale]?.length || 0, after[locale]?.length || 0,
  )));
  for (let i = 0; i < count; i++) {
    if (tracks.some(locale => !sameEntry(before[locale]?.[i], after[locale]?.[i]))) return i;
  }
  return -1;
}

function sameContent(a, b) {
  if (a === b) return true;
  return tracks.every(locale => {
    const left = a?.[locale] || [];
    const right = b?.[locale] || [];
    return left.length === right.length && left.every((entry, i) => sameEntry(entry, right[i]));
  });
}

export function createEditorHistory({ limit = 100 } = {}) {
  const past = [];
  const future = [];
  let current = snapshot(null);
  let saved = current;
  let group = null;

  function breakCoalescing() {
    group = null;
  }

  function reset(doc) {
    past.length = future.length = 0;
    current = saved = snapshot(doc);
    breakCoalescing();
  }

  function record(before, after, { coalesceKey = null } = {}) {
    if (sameContent(before, after)) return false;
    const previous = sameContent(before, current) ? current : snapshot(before);
    const last = past.at(-1);
    current = snapshot(after);
    if (coalesceKey !== null && group === coalesceKey && last && last.after === previous) {
      last.after = current;
      if (sameContent(last.before, current)) past.pop();
    } else {
      past.push({ before: previous, after: current });
      if (past.length > limit) past.shift();
    }
    group = coalesceKey;
    future.length = 0;
    return true;
  }

  function restore(from, to, side) {
    breakCoalescing();
    if (!from.length) return null;
    const step = from.pop();
    to.push(step);
    current = step[side];
    return snapshot(current);
  }

  return {
    reset,
    record,
    // The detached current snapshot also covers callbacks fired after a mutation.
    recordChange: (doc, options) => record(current, doc, options),
    undo: () => restore(past, future, "before"),
    redo: () => restore(future, past, "after"),
    canUndo: () => past.length > 0,
    canRedo: () => future.length > 0,
    markSaved(doc) {
      saved = snapshot(doc);
      breakCoalescing();
    },
    isSaved: doc => sameContent(saved, doc),
    breakCoalescing,
  };
}
