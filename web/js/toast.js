/* 轻量 toast */

import { $ } from "./utils.js";

let dismissTimer, hideTimer, showFrame;

export function toast(msg, icon = "ph-info") {
  clearTimeout(dismissTimer);
  clearTimeout(hideTimer);
  if (showFrame != null) globalThis.cancelAnimationFrame?.(showFrame);

  const node = $("#toast");
  if (!node) return;
  node.innerHTML = `<i class="ph ${icon}" aria-hidden="true"></i><span></span>`;
  node.querySelector("span").textContent = msg;
  node.hidden = false;
  showFrame = requestAnimationFrame(() => {
    showFrame = null;
    node.classList.add("is-show");
  });
  dismissTimer = setTimeout(() => {
    node.classList.remove("is-show");
    hideTimer = setTimeout(() => (node.hidden = true), 240);
  }, 2600);
}
