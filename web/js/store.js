/* 应用状态 + 控制层（创建/删除/重试/SSE 跟踪），用极简发布订阅驱动各视图。 */

import { Api } from "./api.js";
import { TERMINAL } from "./constants.js";
import { createNotifications } from "./notifications.js";

export const TASK_PAGE_SIZE = 50;

export const state = {
  tasks: [],
  filter: "all",       // all | active | done | failed
  searchQuery: "",     // 标题 / URL / ID 关键字搜索
  langFilter: "all",   // all | 目标语言代码
  hasMore: false,
  loadingMore: false,
  view: "tasks",       // tasks | preview | editor | storage | model-settings | other-settings
  modelKind: "llm",
  settingsTab: "engines", // engines | audio | probe | drive | plugins
  previewId: null,
  loading: true,
  loadError: null,
  loadErrorStatus: null,
};

const listeners = new Set();
const subs = new Map(); // taskId -> unsubscribe
let loadSeq = 0;

// 通知管理器：闭包持有节流/seen 状态，通过 dispatch 入口触发。
// 仅在浏览器环境下创建（window 存在）；SSR/测试环境可能没有 Notification。
const notifications = (typeof window !== "undefined")
  ? createNotifications({
      Notification: window.Notification,
      localStorage: window.localStorage,
      window,
    })
  : null;

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
function emit(detail) {
  listeners.forEach((fn) => fn(detail || {}));
}

/* ---- 视图 / 筛选 / 预览选择 ---- */
export function setFilter(f) {
  const next = f || "all";
  if (state.filter === next) return Promise.resolve();
  state.filter = next;
  emit({ type: "filter" });
  return loadTasks({ preserveList: true });
}
export function setSearchQuery(q) {
  const next = String(q ?? "").trim();
  if (state.searchQuery === next) return Promise.resolve();
  state.searchQuery = next;
  emit({ type: "filter" });
  return loadTasks({ preserveList: true });
}
export function setLangFilter(lang) {
  const next = String(lang ?? "all").trim() || "all";
  if (state.langFilter === next) return Promise.resolve();
  state.langFilter = next;
  emit({ type: "filter" });
  return loadTasks({ preserveList: true });
}
export function setView(v, options = {}) {
  if (!v || state.view === v) return;
  state.view = v;
  emit({ type: "view", history: options.history !== false });
}
export function setModelKind(kind, options = {}) {
  if (!["llm", "whisper", "tts"].includes(kind) || state.modelKind === kind) return;
  state.modelKind = kind;
  emit({ type: "model-kind", modelKind: kind, history: options.history !== false });
}
export function setSettingsTab(tab, options = {}) {
  // Legacy model navigation now lives in the dedicated model-settings view.
  if (tab === "models") {
    state.settingsTab = "models";
    const changedKind = state.modelKind !== "whisper";
    state.modelKind = "whisper";
    state.view = "model-settings";
    if (changedKind && typeof document !== "undefined") {
      document.dispatchEvent(new CustomEvent("modelkindchange", { detail: { kind: "whisper" } }));
    }
    emit({ type: "legacy-model-navigation", settingsTab: "models", modelKind: "whisper", history: true });
    return;
  }
  if (!tab || state.settingsTab === tab) return;
  state.settingsTab = tab;
  emit({ type: "settings-tab", settingsTab: tab, history: options.history !== false });
}
export function setPreviewId(id) { state.previewId = id; emit({ type: "preview" }); }

/* ---- 数据动作 ---- */
export async function loadTasks({ preserveList = false } = {}) {
  const seq = ++loadSeq;
  if (!preserveList) {
    state.loading = true;
    state.loadError = null;
    state.loadErrorStatus = null;
    emit({ type: "loading" });
  }
  try {
    const params = { limit: TASK_PAGE_SIZE + 1 };
    if (state.searchQuery) params.q = state.searchQuery;
    if (state.filter && state.filter !== "all") params.status = state.filter;
    if (state.langFilter && state.langFilter !== "all") params.targetLang = state.langFilter;
    const rows = await Api.listTasks(params);
    if (seq !== loadSeq) return;
    const list = Array.isArray(rows) ? rows : [];
    const hasMore = list.length > TASK_PAGE_SIZE;
    state.tasks = hasMore ? list.slice(0, TASK_PAGE_SIZE) : list;
    state.hasMore = hasMore;
    state.loading = false;
    state.loadingMore = false;
    state.loadError = null;
    state.loadErrorStatus = null;
    emit({ type: "loaded" });
    state.tasks.forEach(track);
  } catch (e) {
    if (seq !== loadSeq) return;
    state.loading = false;
    state.loadingMore = false;
    if (!preserveList) {
      state.loadError = e.message || "无法连接后端";
      state.loadErrorStatus = e.status || null;
    }
    emit({ type: "loaderror", preserveList, error: e });
  }
}

export async function loadMoreTasks() {
  if (state.loading || state.loadingMore || !state.hasMore) return [];
  const beforeId = state.tasks[state.tasks.length - 1]?.id;
  if (!beforeId) {
    state.hasMore = false;
    emit({ type: "loaded-more", addedCount: 0 });
    return [];
  }
  const seq = loadSeq;
  state.loadingMore = true;
  emit({ type: "loading-more" });
  try {
    const params = { limit: TASK_PAGE_SIZE + 1, beforeId };
    if (state.searchQuery) params.q = state.searchQuery;
    if (state.filter && state.filter !== "all") params.status = state.filter;
    if (state.langFilter && state.langFilter !== "all") params.targetLang = state.langFilter;
    const rows = await Api.listTasks(params);
    if (seq !== loadSeq) return [];
    const list = Array.isArray(rows) ? rows : [];
    const hasMore = list.length > TASK_PAGE_SIZE;
    const page = hasMore ? list.slice(0, TASK_PAGE_SIZE) : list;
    const existingIds = new Set(state.tasks.map((item) => item.id));
    const added = page.filter((item) => item && !existingIds.has(item.id));
    state.tasks = [...state.tasks, ...added];
    state.hasMore = hasMore;
    state.loadingMore = false;
    emit({ type: "loaded-more", addedCount: added.length });
    added.forEach(track);
    return added;
  } catch (e) {
    if (seq !== loadSeq) return [];
    state.loadingMore = false;
    emit({ type: "load-more-error", error: e });
    throw e;
  }
}

export async function createTask(payload, options = {}) {
  const t = payload.file
    ? await Api.createUploadTask(payload, options)
    : await Api.createTask(payload);
  const hadFilters = state.filter !== "all" || state.searchQuery !== "" || state.langFilter !== "all";
  state.tasks.unshift(t);
  state.filter = "all";
  state.searchQuery = "";
  state.langFilter = "all";
  emit({ type: "created", id: t.id });
  track(t);
  if (hadFilters) {
    loadTasks({ preserveList: true });
  }
  return t;
}

export async function deleteTask(id) {
  // 后端确认删除成功后再更新本地状态，避免失败时任务从界面消失。
  await Api.deleteTask(id);
  const u = subs.get(id);
  if (u) u();
  subs.delete(id);
  notifications?.forget(id);
  state.tasks = state.tasks.filter((t) => t.id !== id);
  if (state.previewId === id) state.previewId = null;
  emit({ type: "deleted", id });
}

export async function cancelTask(id) {
  const t = await Api.cancelTask(id);
  const u = subs.get(id);
  if (u) u();
  subs.delete(id);
  const i = state.tasks.findIndex((x) => x.id === id);
  if (i >= 0) state.tasks[i] = { ...state.tasks[i], ...t };
  emit({ type: "cancelled", id });
}

export async function retryTask(id) {
  const t = await Api.retryTask(id);
  const i = state.tasks.findIndex((x) => x.id === id);
  if (i >= 0) state.tasks[i] = { ...state.tasks[i], ...t };
  emit({ type: "retried", id });
  if (i >= 0) {
    // 重置通知节流窗口，让"任务重新开始"能被通知到。
    notifications?.forget(id);
    track(state.tasks[i]);
  }
}

/* ---- SSE 跟踪 ---- */
function track(t) {
  if (TERMINAL.has(t.status)) return;
  if (subs.has(t.id)) return;
  const unsub = Api.subscribeProgress(t.id, (update) => {
    const i = state.tasks.findIndex((x) => x.id === update.id);
    if (i < 0) return;
    const prevStatus = state.tasks[i].status;
    state.tasks[i] = { ...state.tasks[i], ...update };
    emit({ type: "progress", id: update.id, status: update.status });
    // 触发浏览器任务通知（受偏好 / 权限 / 节流门控）。
    if (notifications) {
      notifications.notify(state.tasks[i], prevStatus);
    }
    if (TERMINAL.has(update.status)) {
      const u = subs.get(update.id);
      if (u) u();
      subs.delete(update.id);
    }
  });
  subs.set(t.id, unsub);
}

export function stopAll() {
  subs.forEach((u) => u());
  subs.clear();
}

/* 通知模块：仅暴露给设置面板使用，避免视图层直接动 Notification。 */
export function notificationsApi() {
  return notifications;
}

/* ---- 选择器 ---- */
export function visibleTasks(origin = null) {
  const f = state.filter;
  const q = String(state.searchQuery || "").trim().toLowerCase();
  const lang = String(state.langFilter || "all").trim();
  return state.tasks.filter((t) => {
    if (origin && (t.taskOrigin || "web") !== origin) return false;
    if (f === "done" && t.status !== "SUCCESS") return false;
    if (f === "failed" && t.status !== "FAILED" && t.status !== "CANCELLED") return false;
    if (f === "active" && TERMINAL.has(t.status)) return false;
    if (lang && lang !== "all" && t.targetLang !== lang) return false;
    if (q) {
      const title = String(t.title || "").toLowerCase();
      const url = String(t.url || "").toLowerCase();
      const id = String(t.id || "").toLowerCase();
      if (!title.includes(q) && !url.includes(q) && !id.includes(q)) return false;
    }
    return true;
  });
}

export function completedTasks() {
  return state.tasks.filter((t) => t.status === "SUCCESS");
}
