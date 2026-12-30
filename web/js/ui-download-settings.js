import { getLocale, setTranslatedText, translate } from "./i18n.js";
import { Api } from "./api.js";
import { state, setSettingsTab, setView, subscribe } from "./store.js";

const hints = new Map([
  ["download_login_required", "站点要求登录或验证，请检查 Cookie 设置。"],
  ["download_forbidden", "站点拒绝访问（403），请检查访问权限、地区限制或代理。"],
  ["download_rate_limited", "请求过于频繁（429），请等待后再试。"],
  ["download_network", "网络连接失败，请检查网络或代理设置。"],
]);

export function downloadHintSource(code) {
  return hints.get(code) || "";
}

export function downloadHint(code) {
  return translate(downloadHintSource(code));
}

export function appendDownloadLink(parent, code) {
  if (!hints.has(code)) return;
  const button = document.createElement("button");
  button.className = "btn btn--ghost btn--sm";
  button.type = "button";
  setTranslatedText(button, "前往下载与网络设置");
  button.addEventListener("click", () => {
    setSettingsTab("download");
    setView("other-settings");
  });
  parent.append(button);
}

function summary(data) {
  const locale = getLocale();
  const separator = locale === "zh-CN" ? "、" : locale === "ar" ? "، " : ", ";
  const domains = data.domains.map(d => `${d.domain} (${d.count})`).join(separator);
  return translate(`${data.totalCount} 条 · ${domains}`);
}

export function proxyMessage(result) {
  if (result.ok) return translate(`连接成功 · ${result.elapsedMs} ms`);
  return translate("测试失败") + " · " + translate({
    timeout: "连接超时", proxy_auth_required: "代理需要认证，暂不支持用户名或密码",
    invalid_proxy: "代理地址无效",
  }[result.error] || "连接失败，请检查代理");
}

// Never echo raw HTTP errors, which may contain uploaded data or proxy credentials.
const settingsErrors = new Set([
  "请检查请求字段和文件格式", "文件超过 5 MB", "文件为空", "Cookie 文件为空", "请导入 Netscape 格式的 cookies.txt",
  "未找到 Cookie 条目", "请填写 HTTP 或 SOCKS 代理地址", "暂不支持包含用户名或密码的代理",
  "代理地址无效", "无法保存 Cookie，请检查目录权限", "请选择支持的浏览器并确认读取",
  "此环境不可读取浏览器，请导入 cookies.txt", "无法读取或解密浏览器数据，请检查权限或改用导入 cookies.txt",
  "请选择 Cookie 使用方式", "已解除引用，文件删除失败，请检查权限",
]);

export function initDownloadSettings(root = document.querySelector("#downloadSettings"), api = Api) {
  if (!root) return;
  const field = name => root.querySelector("#dl-" + name);
  const notice = field("notice");
  let active = false;
  let busy = false;
  let savedMode = "when_needed";
  let currentCookies;
  let proxyResult;
  function renderSummary(cookies) {
    const source = { browser: "浏览器 · " + cookies.browser, file: "导入文件", external: "后台配置的外部文件" };
    field("source").textContent = [translate(source[cookies.source] || "未配置"),
      cookies.updatedAt && new Date(cookies.updatedAt).toLocaleString(getLocale())].filter(Boolean).join(" · ");
    field("domains").textContent = cookies.readable ? summary(cookies) : cookies.configured ? translate("文件不可读或格式无效") : "";
  }
  // Refresh composed labels without resetting the proxy draft or browser selection.
  globalThis.document?.addEventListener?.("localechange", () => {
    if (currentCookies) renderSummary(currentCookies);
    if (proxyResult) notice.textContent = proxyMessage(proxyResult);
  });
  function render({ cookies, browserCookies, proxy }, updateProxy = false) {
    currentCookies = cookies;
    renderSummary(cookies);
    savedMode = cookies.mode;
    field("mode").value = savedMode;
    field("delete").disabled = !cookies.configured;
    const selected = field("browser").value;
    field("browser").replaceChildren(...browserCookies.supported.map(b => new Option(b, b)));
    field("browser").value = cookies.browser || selected || browserCookies.supported[0];
    setTranslatedText(field("read"), cookies.browser ? "重新读取" : "读取浏览器");
    field("read").disabled = field("browser").disabled = !browserCookies.available;
    setTranslatedText(field("reason"), browserCookies.unavailableReason
      ? "容器、远程或共享环境不可读取浏览器，请导入 cookies.txt" : "");
    if (updateProxy) field("proxy").value = proxy.value || "";
    setTranslatedText(field("proxy-status"), proxy.configured ? "已配置" : "未配置");
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    field("controls").disabled = true;
    proxyResult = null;
    setTranslatedText(notice, "处理中…");
    try {
      const message = await action();
      setTranslatedText(notice, message || "");
    } catch (e) {
      field("mode").value = savedMode;
      const message = e.detail?.message || e.message;
      const fallback = e.status ? "下载设置操作失败" : "操作失败，请重试";
      setTranslatedText(notice, settingsErrors.has(message) ? message : fallback);
    } finally {
      field("controls").disabled = busy = false;
    }
  }
  const call = (...args) => api.downloadSettings(...args);
  const save = async (path, method, body) => {
    render(await call(path, method, body), path === "/proxy");
    return "设置已更新";
  };
  field("import").onclick = () => field("file").click();
  field("file").onchange = async event => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    await run(async () => {
      const form = new FormData();
      form.append("file", file, "cookies.txt");
      const preview = await call("/cookies/preview", "POST", form);
      if (window.confirm(summary(preview) + "\n" + translate("确认保存并替换当前 Cookie？"))) {
        return save("/cookies/file", "PUT", form);
      }
    });
  };
  field("read").onclick = () => {
    const browser = field("browser").value;
    if (window.confirm(translate(`读取 ${browser} 登录信息并保存副本？仅用于您有权访问的内容。`))) {
      return run(() => save("/cookies/browser", "POST", { browser, confirm: true }));
    }
  };
  field("mode").onchange = () => run(() => save("/cookies", "PATCH", { mode: field("mode").value }));
  field("delete").onclick = () => {
    if (window.confirm(translate("删除应用副本或解除外部引用？不会删除浏览器登录信息或外部文件。"))) {
      return run(() => save("/cookies", "DELETE"));
    }
  };
  const proxy = () => field("proxy").value.trim();
  field("test").onclick = () => run(async () => {
    proxyResult = await call("/proxy/test", "POST", { proxy: proxy() });
    return proxyMessage(proxyResult);
  });
  field("save").onclick = () => run(() => save("/proxy", "PUT", { proxy: proxy() || null }));
  field("clear").onclick = () => run(() => save("/proxy", "PUT", { proxy: null }));
  function sync() {
    const visible = state.view === "other-settings" && state.settingsTab === "download";
    if (!active && visible) run(async () => render(await call(), true));
    active = visible;
  }
  subscribe(sync);
  sync();
}
