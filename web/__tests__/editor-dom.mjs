import { ESTIMATED_ROW_HEIGHT } from "../js/ui-editor-virtual.js";

function makeClassList() {
  const set = new Set();
  return {
    add(...names) { names.forEach((n) => set.add(n)); },
    remove(...names) { names.forEach((n) => set.delete(n)); },
    toggle(n, force) {
      if (force === undefined) {
        if (set.has(n)) set.delete(n); else set.add(n);
      } else if (force) set.add(n); else set.delete(n);
    },
    contains(n) { return set.has(n); },
  };
}

function isDescendantOf(node, ancestor) {
  let cur = node;
  while (cur) {
    if (cur === ancestor) return true;
    cur = cur.parentNode || null;
  }
  return false;
}

export function makeElement(tag = "div", id = "") {
  const listeners = {};
  const attrs = {};
  const node = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    classList: makeClassList(),
    dataset: {},
    style: {},
    hidden: false,
    disabled: false,
    value: "",
    textContent: "",
    title: "",
    scrollTop: 0,
    clientHeight: 600,
    scrollHeight: 40,
    offsetHeight: ESTIMATED_ROW_HEIGHT,
    parentNode: null,
    children: [],
    _detachCount: 0,
    _innerHTML: "",
    _queryMap: {},
    set innerHTML(val) {
      this._innerHTML = String(val);
      if (this.className.includes("subrow")) {
        const startMatch = this._innerHTML.match(/data-field="start"[^>]*value="([^"]*)"/);
        const endMatch = this._innerHTML.match(/data-field="end"[^>]*value="([^"]*)"/);
        const numMatch = this._innerHTML.match(/class="subrow__num[^"]*"[^>]*>(\d+)</);
        const numBtn = makeElement("button");
        numBtn.textContent = numMatch ? numMatch[1] : "";
        numBtn.parentNode = this;
        const startInput = makeElement("input");
        startInput.value = startMatch ? startMatch[1] : "00:00.000";
        startInput.parentNode = this;
        const endInput = makeElement("input");
        endInput.value = endMatch ? endMatch[1] : "00:01.000";
        endInput.parentNode = this;
        const originalText = makeElement("textarea");
        originalText.dataset.locale = "original";
        originalText.className = "subrow__text";
        originalText.parentNode = this;
        const translatedText = makeElement("textarea");
        translatedText.dataset.locale = "translated";
        translatedText.className = "subrow__text";
        translatedText.parentNode = this;
        this._ops = Array.from(this._innerHTML.matchAll(/data-op="([^"]+)"/g), ([, op]) => {
          const button = makeElement("button");
          button.dataset.op = op;
          button.parentNode = this;
          return button;
        });
        this._queryMap = {
          ".subrow__num": numBtn,
          '[data-field="start"]': startInput,
          '[data-field="end"]': endInput,
          '[data-locale="original"]': originalText,
          '[data-locale="translated"]': translatedText,
        };
        this._textareas = [originalText, translatedText];
      }
    },
    get innerHTML() { return this._innerHTML; },
    get childNodes() { return this.children; },
    addEventListener(type, fn) {
      listeners[type] = listeners[type] || [];
      listeners[type].push(fn);
    },
    async dispatch(type, event = {}) {
      for (const fn of listeners[type] || []) await fn(event);
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      this.children.push(child);
      child.parentNode = this;
      return child;
    },
    insertBefore(child, refNode) {
      if (child.parentNode) child.parentNode.removeChild(child);
      if (refNode === null || refNode === undefined) {
        this.children.push(child);
      } else {
        const idx = this.children.indexOf(refNode);
        if (idx < 0) throw new Error("Reference node is not a child of this node");
        this.children.splice(idx, 0, child);
      }
      child.parentNode = this;
      return child;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx < 0) throw new Error("Child node is not a child of this node");
      this.children.splice(idx, 1);
      child.parentNode = null;
      child._detachCount += 1;
      if (globalThis.document && isDescendantOf(globalThis.document.activeElement, child)) {
        globalThis.document.activeElement = null;
      }
      return child;
    },
    append(...nodes) {
      for (const child of nodes) this.appendChild(child);
    },
    replaceChildren(...nodes) {
      for (const existing of [...this.children]) {
        this.removeChild(existing);
      }
      for (const child of nodes) {
        this.appendChild(child);
      }
    },
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    },
    focus() {
      if (globalThis.document) globalThis.document.activeElement = this;
    },
    closest() { return this._editorRoot || null; },
    querySelector(selector) {
      if (this._queryMap[selector]) return this._queryMap[selector];
      if (selector === "i") return this._icon || (this._icon = makeElement("i"));
      if (selector === ".sr-only") return this._sr || (this._sr = makeElement("span"));
      if (selector === "span") return this._span || (this._span = makeElement("span"));
      return null;
    },
    querySelectorAll(selector) {
      if (selector === ".subrow__text") return this._textareas || [];
      if (selector === ".subrow") return this.children.filter((c) => c.className.includes("subrow"));
      if (selector === "[data-op]") return this._ops || [];
      return [];
    },
    scrollIntoView() {},
    get lastElementChild() { return this.children[this.children.length - 1] || null; },
  };
  return node;
}
