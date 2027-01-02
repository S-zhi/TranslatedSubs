/* 浅色 / 深色主题切换（跟随系统，可手动覆盖） */

import { $ } from "./utils.js";

const KEY = "subtrans_theme";
let initializedButton;

export function initTheme() {
  const btn = $("#themeToggle");
  if (btn === initializedButton) return;

  const root = document.documentElement;
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  const mode = saved || root.getAttribute("data-theme");
  root.setAttribute("data-theme", mode === "dark" || mode === "light" ? mode : "auto");

  const followsSystem = () => root.getAttribute("data-theme") === "auto";
  const isDark = () => followsSystem() ? system.matches : root.getAttribute("data-theme") === "dark";
  const syncIcon = () => {
    const dark = isDark();
    btn.innerHTML = `<i class="ph ${dark ? "ph-sun" : "ph-moon"}" aria-hidden="true"></i>`;
  };
  syncIcon();

  const onSystemChange = () => {
    if (followsSystem()) syncIcon();
  };
  if (system.addEventListener) system.addEventListener("change", onSystemChange);
  else system.addListener(onSystemChange);

  btn.addEventListener("click", () => {
    const next = isDark() ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem(KEY, next); } catch (e) {}
    syncIcon();
  });
  initializedButton = btn;
}
