/* 应用状态 + 控制层（创建/删除/重试/SSE 跟踪），用极简发布订阅驱动各视图。 */

import { Api, matchesTask } from "./api.js";
import { TERMINAL } from "./constants.js";
import { createNotifications } from "./notifications.js";

export const state = {
  tasks: [],
  searchQuery: "",
  langFilter: "",
  pages: { web: {} },
  filter: "all",       // all | active | done | failed
  view: "tasks",       // tasks | preview | editor | storage | model-settings | other-settings
  modelKind: "llm",
  settingsTab: "engines", // engines | audio | probe | drive | plugins
  previewId: null,
  editorDirty: false,
  loading: true,
  loadError: null,
  loadErrorStatus: null,
};

const listeners = new Set();
const subs = new Map(); // taskId -> unsubscribe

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
export function setFilter(filter) {
  if (state.filter === filter) return;
  state.filter = filter;
  return loadTasks();
}
export function setSearchQuery(query) {
  state.searchQuery = query.trim();
  return loadTasks();
}
export function setLangFilter(lang) {
  state.langFilter = lang;
  return loadTasks();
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
export function setEditorDirty(dirty) {
  const next = Boolean(dirty);
  if (state.editorDirty === next) return;
  state.editorDirty = next;
  emit({ type: "editor-dirty", dirty: next });
}

/* ---- 数据动作 ---- */
export const PAGE_SIZE = 50;
let generation = 0;

function taskFilters(origin) {
  return { origin, q: state.searchQuery, status: state.filter, target_lang: state.langFilter };
}

async function fetchPage(origin, before_id) {
  const result = await Api.listTasks({ ...taskFilters(origin), limit: PAGE_SIZE + 1, before_id });
  const tasks = result.slice(0, PAGE_SIZE);
  return { tasks, hasMore: result.length > PAGE_SIZE };
}

// 共享记录供预览、编辑和存储使用，队列仅保存当前查询的有序 ID。
function taskSnapshot() {
  return new Map(state.tasks.map((task) => [task.id, task]));
}

function appendTasks(page, tasks, snapshot) {
  const indices = new Map(state.tasks.map((task, i) => [task.id, i]));
  const ids = new Set(page.ids);
  for (const task of tasks) {
    const i = indices.get(task.id);
    // 请求期间被删除的任务不能复活。SSE 和本地操作会替换记录对象。
    if (i === undefined && snapshot.has(task.id)) continue;
    ids.add(task.id);
    if (i === undefined) {
      indices.set(task.id, state.tasks.length);
      state.tasks.push(task);
    } else if (state.tasks[i] === snapshot.get(task.id)) {
      state.tasks[i] = task;
    }
  }
  page.ids = [...ids];
  page.cursor = page.ids.at(-1);
}

export async function loadTasks() {
  const request = ++generation;
  const origins = Object.keys(state.pages);
  const snapshot = taskSnapshot();
  for (const origin of origins) state.pages[origin] = { ids: [] };
  state.loading = true;
  state.loadError = null;
  state.loadErrorStatus = null;
  emit({ type: "loading" });
  try {
    const pages = await Promise.all(origins.map((origin) => fetchPage(origin)));
    if (request !== generation) return;
    pages.forEach(({ tasks, hasMore }, i) => {
      const page = state.pages[origins[i]];
      page.hasMore = hasMore;
      appendTasks(page, tasks, snapshot);
    });
    state.tasks.forEach(track);
    state.loading = false;
    emit({ type: "loaded" });
  } catch (e) {
    if (request !== generation) return;
    state.loading = false;
    state.loadError = e.message || "无法连接后端";
    state.loadErrorStatus = e.status || null;
    emit({ type: "loaderror" });
  }
}

export async function loadMoreTasks(origin = "web") {
  const page = state.pages[origin];
  if (state.loading || state.loadError || !page?.hasMore || page.loading) return;
  const request = generation;
  const snapshot = taskSnapshot();
  page.loading = true;
  page.error = false;
  emit({ type: "loading-more" });
  try {
    const { tasks, hasMore } = await fetchPage(origin, page.cursor);
    if (request !== generation) return;
    appendTasks(page, tasks, snapshot);
    page.hasMore = hasMore;
    state.tasks.forEach(track);
  } catch {
    page.error = true;
  } finally {
    page.loading = false;
    if (request === generation) emit({ type: "loaded-more" });
  }
}

export async function createTask(payload, options = {}) {
  const t = payload.file
    ? await Api.createUploadTask(payload, options)
    : await Api.createTask(payload);
  const refresh = state.loading || state.filter !== "all" || state.searchQuery || state.langFilter;
  state.searchQuery = "";
  state.langFilter = "";
  state.filter = "all";
  // 先重置查询页，再插入新任务，避免刷新响应尚未包含它时丢失队列项。
  if (refresh) void loadTasks();
  state.tasks = [t, ...state.tasks.filter((task) => task.id !== t.id)];
  const page = state.pages[t.taskOrigin || "web"];
  if (page) page.ids = [t.id, ...(page.ids || []).filter((id) => id !== t.id)];
  emit({ type: "created", id: t.id });
  if (!TERMINAL.has(t.status)) {
    notifications?.prime(t.id);
  }
  track(t);
  return t;
}

export async function deleteTask(id) {
  // 后端确认删除成功后再更新本地状态，避免失败时任务从界面消失。
  await Api.deleteTask(id);
  removeTasks([id]);
}

// 只移除后端确认删除的记录，过滤或分页缺失的任务仍供其他视图使用。
export function removeTasks(ids) {
  if (!ids?.length) return;
  const deleted = new Set(ids);
  for (const id of deleted) {
    subs.get(id)?.();
    subs.delete(id);
    notifications?.forget(id);
  }
  state.tasks = state.tasks.filter((t) => !deleted.has(t.id));
  for (const page of Object.values(state.pages)) {
    page.ids = (page.ids || []).filter((id) => !deleted.has(id));
    if (deleted.has(page.cursor)) page.cursor = page.ids.at(-1);
  }
  if (deleted.has(state.previewId)) state.previewId = null;
  for (const id of deleted) emit({ type: "deleted", id });
}

function updateTask(i, update) {
  const previous = state.tasks[i];
  const task = { ...previous, ...update };
  state.tasks[i] = task;
  const origin = task.taskOrigin || "web";
  const page = state.pages[origin];
  const filters = taskFilters(origin);
  if (page && !matchesTask(previous, filters) && matchesTask(task, filters)) {
    page.ids ??= [];
    if (!page.ids.includes(task.id)) page.ids.unshift(task.id);
  }
  return task;
}

export async function cancelTask(id) {
  const t = await Api.cancelTask(id);
  const u = subs.get(id);
  if (u) u();
  subs.delete(id);
  const i = state.tasks.findIndex((x) => x.id === id);
  if (i >= 0) updateTask(i, t);
  emit({ type: "cancelled", id });
}

export async function retryTask(id, downloadSettings) {
  const t = await Api.retryTask(id, downloadSettings);
  const i = state.tasks.findIndex((x) => x.id === id);
  if (i >= 0) updateTask(i, t);
  emit({ type: "retried", id });
  if (i >= 0) {
    // 重置通知节流窗口并预登记任务 ID，避免重试后的首条 SSE 状态跃迁被吞掉。
    notifications?.forget(id);
    if (!TERMINAL.has(state.tasks[i].status)) {
      notifications?.prime(id);
    }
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
    const previous = state.tasks[i];
    const current = updateTask(i, update);
    emit({ type: "progress", id: update.id, status: update.status });
    // 触发浏览器任务通知（受偏好 / 权限 / 节流门控）。
    if (notifications) {
      notifications.notify(current, previous.status);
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

let unbindLifecycle = null;

/* 绑定页面生命周期：仅在实际离页（pagehide）时关闭进度订阅，
 * 避免 beforeunload 被编辑保护取消时中断活跃任务 SSE；bfcache 恢复时重新同步任务与订阅。 */
export function bindStoreLifecycle(windowLike = typeof window !== "undefined" ? window : null) {
  unbindLifecycle?.();
  unbindLifecycle = null;
  if (!windowLike || typeof windowLike.addEventListener !== "function") {
    return () => {};
  }
  const onPageHide = () => {
    stopAll();
  };
  const onPageShow = (event) => {
    if (event?.persisted) {
      void loadTasks();
    }
  };
  windowLike.addEventListener("pagehide", onPageHide);
  windowLike.addEventListener("pageshow", onPageShow);
  const unbind = () => {
    windowLike.removeEventListener?.("pagehide", onPageHide);
    windowLike.removeEventListener?.("pageshow", onPageShow);
    if (unbindLifecycle === unbind) unbindLifecycle = null;
  };
  unbindLifecycle = unbind;
  return unbind;
}

/* 通知模块：仅暴露给设置面板使用，避免视图层直接动 Notification。 */
export function notificationsApi() {
  return notifications;
}

/* ---- 选择器 ---- */
export function visibleTasks(origin = null) {
  const filters = taskFilters(origin);
  const tasks = taskSnapshot();
  const pages = origin ? [state.pages[origin]] : Object.values(state.pages);
  return pages.flatMap((page) => page?.ids || [])
    .map((id) => tasks.get(id))
    .filter((task) => task && matchesTask(task, filters));
}

export function completedTasks() {
  return state.tasks.filter((t) => t.status === "SUCCESS");
}
