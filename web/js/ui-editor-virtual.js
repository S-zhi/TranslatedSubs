/* 字幕编辑器轻量虚拟列表与增量 DOM 管理。 */

export const ESTIMATED_ROW_HEIGHT = 136;

/**
 * 计算虚拟滚动窗口范围与上下撑高占位高度。
 */
export function computeVisibleRange({
  totalCount,
  scrollTop = 0,
  viewportHeight = 600,
  getRowHeight = () => ESTIMATED_ROW_HEIGHT,
  defaultHeight = ESTIMATED_ROW_HEIGHT,
  overscan = 6,
} = {}) {
  const count = Math.max(0, Number(totalCount) || 0);
  if (count === 0) {
    return {
      startIndex: 0,
      endIndex: 0,
      topSpacerHeight: 0,
      bottomSpacerHeight: 0,
      totalHeight: 0,
    };
  }

  const safeScrollTop = Math.max(0, Number(scrollTop) || 0);
  const safeViewport = Number(viewportHeight) > 0 ? Number(viewportHeight) : 600;
  const safeOverscan = Math.max(0, Number(overscan) || 0);

  let offset = 0;
  let firstVisible = -1;
  let lastVisible = -1;

  const heights = new Array(count);
  for (let i = 0; i < count; i += 1) {
    const rawH = getRowHeight(i);
    const h = Number(rawH) > 0 ? Number(rawH) : defaultHeight;
    heights[i] = h;
    const nextOffset = offset + h;
    if (firstVisible === -1 && nextOffset > safeScrollTop) {
      firstVisible = i;
    }
    if (offset < safeScrollTop + safeViewport) {
      lastVisible = i;
    }
    offset = nextOffset;
  }

  if (firstVisible === -1) firstVisible = Math.max(0, count - 1);
  if (lastVisible < firstVisible) lastVisible = firstVisible;

  const startIndex = Math.max(0, firstVisible - safeOverscan);
  const endIndex = Math.min(count, lastVisible + 1 + safeOverscan);

  let topSpacerHeight = 0;
  for (let i = 0; i < startIndex; i += 1) {
    topSpacerHeight += heights[i];
  }

  let bottomSpacerHeight = 0;
  for (let i = endIndex; i < count; i += 1) {
    bottomSpacerHeight += heights[i];
  }

  return {
    startIndex,
    endIndex,
    topSpacerHeight,
    bottomSpacerHeight,
    totalHeight: offset,
  };
}

/**
 * 管理虚拟滚动挂载行、行高缓存与增量 DOM 增删改。
 */
export function createVirtualSubList({
  container,
  buildRow,
  syncRowIndex,
  onMountRow = () => {},
  beforeUnmount = () => {},
  createElement = (tag) => document.createElement(tag),
  defaultHeight = ESTIMATED_ROW_HEIGHT,
  overscan = 6,
} = {}) {
  const mountedRows = new Map(); // index -> rowElement
  const rowHeights = new Map();  // index -> measured px
  let totalCount = 0;
  let currentRange = { startIndex: 0, endIndex: 0, topSpacerHeight: 0, bottomSpacerHeight: 0, totalHeight: 0 };
  let topSpacer = null;
  let bottomSpacer = null;
  let scrollScheduled = false;

  function getRowHeight(index) {
    return rowHeights.get(index) || defaultHeight;
  }

  function measureMountedHeights() {
    for (const [idx, row] of mountedRows.entries()) {
      const h = Number(row?.offsetHeight);
      if (h > 0) rowHeights.set(idx, h);
    }
  }

  function ensureSpacer(existing, cls, height) {
    if (height <= 0) return null;
    const node = existing || createElement("div");
    node.className = cls;
    if (node.style) {
      node.style.height = `${Math.round(height)}px`;
      node.style.flex = "none";
      node.style.pointerEvents = "none";
    }
    return node;
  }

  function detachNode(node) {
    if (!node) return;
    if (container && typeof container.removeChild === "function") {
      if (node.parentNode === container) {
        container.removeChild(node);
        return;
      }
      if (node.parentNode === undefined) {
        const list = container.childNodes || container.children;
        if (list && Array.from(list).includes(node)) {
          container.removeChild(node);
          return;
        }
      }
    }
    if (typeof node.remove === "function") {
      node.remove();
    }
  }

  function canReconcileIncrementally(node) {
    return Boolean(
      node
      && typeof node.insertBefore === "function"
      && typeof node.removeChild === "function"
      && (node.childNodes || Array.isArray(node.children)),
    );
  }

  function reconcileContainerChildren(ordered) {
    if (!container) return;
    if (!canReconcileIncrementally(container)) {
      if (typeof container.replaceChildren === "function") {
        container.replaceChildren(...ordered);
      }
      return;
    }

    const desiredSet = new Set(ordered);
    const liveList = container.childNodes || container.children;

    // 仅移除离开窗口的节点及残留非行节点，保留仍在视口内的已挂载节点不脱离 DOM。
    for (const child of Array.from(liveList)) {
      if (!desiredSet.has(child)) {
        container.removeChild(child);
      }
    }

    // 仅将新进入窗口的节点插入到正确位置，保留节点原位不动以维持焦点和 IME 合成状态。
    let cursorIdx = 0;
    for (const desired of ordered) {
      const current = liveList[cursorIdx] || null;
      if (current === desired) {
        cursorIdx += 1;
        continue;
      }
      if (current) {
        container.insertBefore(desired, current);
      } else if (typeof container.appendChild === "function") {
        container.appendChild(desired);
      } else {
        container.insertBefore(desired, null);
      }
      cursorIdx += 1;
    }
  }

  function unmountRow(index, { commit = true } = {}) {
    const row = mountedRows.get(index);
    if (!row) return;
    if (commit) beforeUnmount(row, index);
    detachNode(row);
    mountedRows.delete(index);
  }

  function syncContainerChildren(range) {
    if (!container) return;
    const ordered = [];
    const newlyMounted = [];

    topSpacer = ensureSpacer(topSpacer, "editor__spacer editor__spacer--top", range.topSpacerHeight);
    if (topSpacer) ordered.push(topSpacer);

    for (let i = range.startIndex; i < range.endIndex; i += 1) {
      let row = mountedRows.get(i);
      if (!row) {
        row = buildRow(i);
        mountedRows.set(i, row);
        newlyMounted.push([row, i]);
      }
      ordered.push(row);
    }

    bottomSpacer = ensureSpacer(bottomSpacer, "editor__spacer editor__spacer--bottom", range.bottomSpacerHeight);
    if (bottomSpacer) ordered.push(bottomSpacer);

    reconcileContainerChildren(ordered);
    for (const [row, idx] of newlyMounted) {
      onMountRow(row, idx);
    }
    measureMountedHeights();
  }

  function computeRange() {
    return computeVisibleRange({
      totalCount,
      scrollTop: container?.scrollTop || 0,
      viewportHeight: container?.clientHeight || 600,
      getRowHeight,
      defaultHeight,
      overscan,
    });
  }

  function reset(nextTotalCount) {
    for (const row of mountedRows.values()) {
      detachNode(row);
    }
    mountedRows.clear();
    rowHeights.clear();
    detachNode(topSpacer);
    detachNode(bottomSpacer);
    topSpacer = null;
    bottomSpacer = null;
    totalCount = Math.max(0, Number(nextTotalCount) || 0);
    if (container) container.scrollTop = 0;
    currentRange = computeRange();
    if (totalCount === 0) {
      return currentRange;
    }
    syncContainerChildren(currentRange);
    return currentRange;
  }

  function updateViewport({ commitUnmounted = true } = {}) {
    scrollScheduled = false;
    if (totalCount === 0) return currentRange;
    measureMountedHeights();
    const nextRange = computeRange();
    for (const idx of Array.from(mountedRows.keys())) {
      if (idx < nextRange.startIndex || idx >= nextRange.endIndex) {
        unmountRow(idx, { commit: commitUnmounted });
      }
    }
    currentRange = nextRange;
    syncContainerChildren(currentRange);
    return currentRange;
  }

  function handleScroll() {
    if (typeof requestAnimationFrame !== "function") {
      updateViewport();
      return;
    }
    if (scrollScheduled) return;
    scrollScheduled = true;
    requestAnimationFrame(() => updateViewport());
  }

  function shiftHeightsAfter(startIdx, delta) {
    const next = new Map();
    for (const [idx, h] of rowHeights.entries()) {
      if (idx < startIdx) next.set(idx, h);
      else if (idx + delta >= startIdx) next.set(idx + delta, h);
    }
    rowHeights.clear();
    for (const [idx, h] of next.entries()) rowHeights.set(idx, h);
  }

  function applyDelete(deletedIdx, nextTotalCount) {
    totalCount = Math.max(0, Number(nextTotalCount) || 0);
    unmountRow(deletedIdx, { commit: false });

    const shifted = new Map();
    for (const [idx, row] of mountedRows.entries()) {
      if (idx > deletedIdx) {
        const nextIdx = idx - 1;
        syncRowIndex(row, nextIdx);
        shifted.set(nextIdx, row);
      } else {
        shifted.set(idx, row);
      }
    }
    mountedRows.clear();
    for (const [idx, row] of shifted.entries()) mountedRows.set(idx, row);

    shiftHeightsAfter(deletedIdx + 1, -1);
    return updateViewport({ commitUnmounted: false });
  }

  function applyMergeNext(mergedIdx, nextTotalCount) {
    totalCount = Math.max(0, Number(nextTotalCount) || 0);
    unmountRow(mergedIdx, { commit: false });
    unmountRow(mergedIdx + 1, { commit: false });
    rowHeights.delete(mergedIdx);
    rowHeights.delete(mergedIdx + 1);

    const shifted = new Map();
    for (const [idx, row] of mountedRows.entries()) {
      if (idx > mergedIdx + 1) {
        const nextIdx = idx - 1;
        syncRowIndex(row, nextIdx);
        shifted.set(nextIdx, row);
      } else {
        shifted.set(idx, row);
      }
    }
    mountedRows.clear();
    for (const [idx, row] of shifted.entries()) mountedRows.set(idx, row);

    shiftHeightsAfter(mergedIdx + 2, -1);
    return updateViewport({ commitUnmounted: false });
  }

  function applySplit(splitIdx, nextTotalCount) {
    totalCount = Math.max(0, Number(nextTotalCount) || 0);
    unmountRow(splitIdx, { commit: false });
    rowHeights.delete(splitIdx);

    const shifted = new Map();
    for (const [idx, row] of mountedRows.entries()) {
      if (idx > splitIdx) {
        const nextIdx = idx + 1;
        syncRowIndex(row, nextIdx);
        shifted.set(nextIdx, row);
      } else {
        shifted.set(idx, row);
      }
    }
    mountedRows.clear();
    for (const [idx, row] of shifted.entries()) mountedRows.set(idx, row);

    shiftHeightsAfter(splitIdx + 1, 1);
    return updateViewport({ commitUnmounted: false });
  }

  function applyAdd(nextTotalCount) {
    totalCount = Math.max(0, Number(nextTotalCount) || 0);
    if (totalCount === 0) return currentRange;
    scrollToIndex(totalCount - 1, { block: "end" });
    return currentRange;
  }

  function refreshRow(index) {
    if (!mountedRows.has(index)) return;
    unmountRow(index, { commit: false });
    syncContainerChildren(currentRange);
  }

  function scrollToIndex(index, { block = "nearest" } = {}) {
    if (!container || index < 0 || index >= totalCount) return null;
    if (!mountedRows.has(index)) {
      let targetOffset = 0;
      for (let i = 0; i < index; i += 1) targetOffset += getRowHeight(i);
      const viewport = Number(container.clientHeight) > 0 ? Number(container.clientHeight) : 600;
      if (block === "end") {
        container.scrollTop = Math.max(0, targetOffset + getRowHeight(index) - viewport);
      } else if (block === "center") {
        container.scrollTop = Math.max(0, targetOffset - viewport / 2 + getRowHeight(index) / 2);
      } else {
        container.scrollTop = targetOffset;
      }
      updateViewport();
    }
    const row = mountedRows.get(index) || null;
    if (row && typeof row.scrollIntoView === "function") {
      row.scrollIntoView({ block });
    }
    return row;
  }

  if (container && typeof container.addEventListener === "function") {
    container.addEventListener("scroll", handleScroll);
  }

  return {
    reset,
    updateViewport,
    applyDelete,
    applyMergeNext,
    applySplit,
    applyAdd,
    refreshRow,
    scrollToIndex,
    getMountedRow(index) {
      return mountedRows.get(index) || null;
    },
    getMountedRows() {
      return Array.from(mountedRows.entries()).sort(([a], [b]) => a - b);
    },
    getRange() {
      return { ...currentRange };
    },
    getTotalCount() {
      return totalCount;
    },
    destroy() {
      if (container && typeof container.removeEventListener === "function") {
        container.removeEventListener("scroll", handleScroll);
      }
    },
  };
}
