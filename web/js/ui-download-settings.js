import { Api } from "./api.js";
import { state, setSettingsTab, setView, subscribe } from "./store.js";

const hints = new Map([
  ["download_login_required", "站点要求登录或验证，请检查 Cookie 设置。"],
  ["download_forbidden", "站点拒绝访问（403），请检查访问权限、地区限制或代理。"],
  ["download_rate_limited", "请求过于频繁（429），请等待后再试。"],
  ["download_network", "网络连接失败，请检查网络或代理设置。"],
]);

export function downloadHint(code) {
  return hints.get(code) || "";
}

export function appendDownloadLink(parent, code) {
  if (!downloadHint(code)) return;
  const button = document.createElement("button");
  button.className = "btn btn--ghost btn--sm";
  button.type = "button";
  button.textContent = "前往下载与网络设置";
  button.addEventListener("click", () => {
    setSettingsTab("download");
    setView("other-settings");
  });
  parent.append(button);
}

function summary(data) {
  return data.totalCount + " 条 · " + data.domains.map(d => d.domain + " (" + d.count + ")").join("、");
}

export function proxyMessage(result) {
  if (result.ok) return "连接成功 · " + result.elapsedMs + " ms";
  return "测试失败 · " + ({
    timeout: "连接超时", proxy_auth_required: "代理需要认证，暂不支持用户名或密码",
    invalid_proxy: "代理地址无效",
  }[result.error] || "连接失败，请检查代理");
}

export function initDownloadSettings(root = document.querySelector("#downloadSettings"), api = Api) {
  if (!root) return;
  const field = name => root.querySelector("#dl-" + name);
  const notice = field("notice");
  let active = false;
  let busy = false;
  let savedMode = "when_needed";
  function render({ cookies, browserCookies, proxy }, updateProxy = false) {
    const source = { browser: "浏览器 · " + cookies.browser, file: "导入文件", external: "后台配置的外部文件" };
    field("source").textContent = [source[cookies.source] || "未配置",
      cookies.updatedAt && new Date(cookies.updatedAt).toLocaleString()].filter(Boolean).join(" · ");
    field("domains").textContent = cookies.readable ? summary(cookies) : cookies.configured ? "文件不可读或格式无效" : "";
    savedMode = cookies.mode;
    field("mode").value = savedMode;
    field("delete").disabled = !cookies.configured;
    const selected = field("browser").value;
    field("browser").replaceChildren(...browserCookies.supported.map(b => new Option(b, b)));
    field("browser").value = cookies.browser || selected || browserCookies.supported[0];
    field("read").textContent = cookies.browser ? "重新读取" : "读取浏览器";
    field("read").disabled = field("browser").disabled = !browserCookies.available;
    field("reason").textContent = browserCookies.unavailableReason || "";
    if (updateProxy) field("proxy").value = proxy.value || "";
    field("proxy-status").textContent = proxy.configured ? "已配置" : "未配置";
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    field("controls").disabled = true;
    notice.textContent = "处理中…";
    try {
      notice.textContent = await action() || "";
    } catch (e) {
      field("mode").value = savedMode;
      notice.textContent = e.message || "操作失败，请重试";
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
      if (window.confirm(summary(preview) + "\n确认保存并替换当前 Cookie？")) {
        return save("/cookies/file", "PUT", form);
      }
    });
  };
  field("read").onclick = () => {
    const browser = field("browser").value;
    if (window.confirm("读取 " + browser + " 登录信息并保存副本？仅用于您有权访问的内容。")) {
      return run(() => save("/cookies/browser", "POST", { browser, confirm: true }));
    }
  };
  field("mode").onchange = () => run(() => save("/cookies", "PATCH", { mode: field("mode").value }));
  field("delete").onclick = () => {
    if (window.confirm("删除应用副本或解除外部引用？不会删除浏览器登录信息或外部文件。")) {
      return run(() => save("/cookies", "DELETE"));
    }
  };
  const proxy = () => field("proxy").value.trim();
  field("test").onclick = () => run(async () => proxyMessage(await call("/proxy/test", "POST", { proxy: proxy() })));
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
