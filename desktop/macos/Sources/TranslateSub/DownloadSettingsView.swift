import AppKit
import DesktopCore
import SwiftUI

let downloadHints = [
    "download_login_required": "站点需要登录或身份验证，请检查 Cookie 设置。",
    "download_forbidden": "站点拒绝访问（403），请检查访问权限、地区限制或代理。",
    "download_rate_limited": "请求过于频繁（429），请等待后再试。",
    "download_network": "网络连接失败，请检查网络或代理。"
]

private struct ProbeResponse: Decodable {
    let ok: Bool
    let errorCode: String?
    let reason: String?
}

@MainActor
struct DownloadProbeView: View {
    @ObservedObject var store: StudioStore
    @State private var result: ProbeResponse?
    @State private var probe = DownloadLinkProbeState()
    @State private var probeTask: Task<Void, Never>?
    @State private var failed = false

    var body: some View {
        HStack {
            Button("测试链接", action: testLink)
                .disabled(!probe.canStart(store.link))
            if probe.checking { ProgressView().controlSize(.small) }
            if failed { Text("链接测试失败，请检查地址或本地服务。") }
            if let result {
                if let code = result.errorCode, let hint = downloadHints[code] {
                    Text(hint)
                    Button("前往下载与网络设置") { store.section = .download }
                } else { Text(result.ok ? "链接解析成功" : result.reason ?? "链接解析失败") }
            }
        }
        .onChange(of: store.link) { _, _ in
            probe.invalidate()
            probeTask?.cancel()
            probeTask = nil
            result = nil
            failed = false
        }
    }

    private func testLink() {
        guard let client = store.client, let request = probe.start(store.link) else { return }
        failed = false
        result = nil
        probeTask = Task { @MainActor in
            let response = try? await client.sendJSON(ProbeResponse.self, path: "api/tasks/probe",
                method: "POST", body: JSONEncoder().encode(["url": request.url]))
            guard probe.finish(request, currentLink: store.link) else { return }
            probeTask = nil
            result = response
            failed = response == nil
        }
    }
}

private struct ProxyTest: Decodable {
    let ok: Bool
    let elapsedMs: Int
    let error: String?
}

@MainActor
struct DownloadSettingsView: View {
    let client: BackendClient
    @State private var settings: DownloadSettings?
    @State private var proxy = ""
    @State private var browser = ""
    @State private var notice = ""
    @State private var busy = false
    private let base = "api/settings/download"

    var body: some View {
        Form {
            Section("下载与网络") {
                if let settings {
                    cookies(settings)
                    network(settings)
                } else if !busy {
                    Button("重新加载") { load() }
                }
                if busy { ProgressView().controlSize(.small) }
                if !notice.isEmpty { Text(notice) }
            }
        }
        .formStyle(.grouped)
        .disabled(busy)
        .onAppear { load() }
    }

    @ViewBuilder private func cookies(_ value: DownloadSettings) -> some View {
        let info = value.cookies
        let sources = ["external": "后台配置的外部文件", "file": "导入文件", "browser": "浏览器 · " + (info.browser ?? "")]
        LabeledContent("Cookies", value: sources[info.source ?? ""] ?? "未配置")
        if let time = info.updatedAt {
            Text(Date(timeIntervalSince1970: Double(time) / 1000), style: .date)
            Text(Date(timeIntervalSince1970: Double(time) / 1000), style: .time)
        }
        if info.readable {
            Text("\(info.totalCount) 条 · " + sites(info.domains)).textSelection(.enabled)
        } else if info.configured { Text("文件不可读或格式无效") }
        Picker("使用方式", selection: Binding(get: { info.mode }, set: { mode in
            save("/cookies", "PATCH", ["mode": mode.rawValue])
        })) {
            Text("停用").tag(CookieMode.off)
            Text("仅在需要时重试（推荐）").tag(CookieMode.whenNeeded)
            Text("始终携带").tag(CookieMode.always)
        }
        HStack {
            Button("导入 cookies.txt") { importCookies() }
            Button("删除", role: .destructive) {
                if confirm("删除应用副本或解除引用？", "不会删除浏览器登录信息或外部文件。") {
                    save("/cookies", "DELETE")
                }
            }.disabled(!info.configured)
        }
        Text("仅为您有权访问的内容保存登录信息。支持 Netscape 格式，最大 5 MB。")
        if value.browserCookies.available {
            Picker("本机浏览器", selection: $browser) {
                ForEach(value.browserCookies.supported, id: \.self) { Text($0).tag($0) }
            }
            Button(info.browser == nil ? "读取浏览器" : "重新读取") {
                if confirm("读取 \(browser) 登录信息？", "将为本应用保存一份副本并替换当前 Cookie。") {
                    save("/cookies/browser", "POST", ["browser": browser, "confirm": true])
                }
            }
        } else { Text(value.browserCookies.unavailableReason ?? "请改用导入 cookies.txt") }
    }

    @ViewBuilder private func network(_ value: DownloadSettings) -> some View {
        LabeledContent("下载代理", value: value.proxy.configured ? "已配置" : "未配置")
        TextField("HTTP / SOCKS", text: $proxy, prompt: Text("http://127.0.0.1:7890"))
        Text("不支持用户名或密码。测试只连接 YouTube，不会自动保存。")
        HStack {
            Button("测试代理") {
                run {
                    let result = try await client.sendJSON(ProxyTest.self, path: base + "/proxy/test",
                        method: "POST", body: JSONEncoder().encode(["proxy": proxy]))
                    let errors = ["timeout": "连接超时", "proxy_auth_required": "代理要求认证", "invalid_proxy": "地址无效"]
                    notice = result.ok ? "连接成功 · \(result.elapsedMs) ms" : errors[result.error ?? ""] ?? "连接失败"
                }
            }.disabled(proxy.isEmpty)
            Button("保存代理") { save("/proxy", "PUT", ["proxy": proxy]) }.disabled(proxy.isEmpty)
            Button("清除") { save("/proxy", "PUT", ["proxy": NSNull()]) }
        }
    }

    private func sites(_ rows: [CookieSummary.Site]) -> String {
        rows.map { "\($0.domain) (\($0.count))" }.joined(separator: "、")
    }

    private func confirm(_ title: String, _ message: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.addButton(withTitle: "确认")
        alert.addButton(withTitle: "取消")
        return alert.runModal() == .alertFirstButtonReturn
    }

    private func run(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        notice = ""
        Task {
            defer { busy = false }
            do { try await operation() }
            catch { notice = error.localizedDescription }
        }
    }

    private func apply(_ value: DownloadSettings, refreshProxy: Bool = false) {
        settings = value
        browser = value.cookies.browser ?? value.browserCookies.supported.first ?? ""
        if refreshProxy { proxy = value.proxy.value ?? "" }
    }

    private func load() {
        run { apply(try await client.sendJSON(DownloadSettings.self, path: base), refreshProxy: true) }
    }

    private func save(_ path: String, _ method: String, _ values: [String: Any]? = nil) {
        run {
            let data = try values.map { try JSONSerialization.data(withJSONObject: $0) }
            do {
                let value = try await client.sendJSON(DownloadSettings.self, path: base + path, method: method, body: data)
                apply(value, refreshProxy: path == "/proxy")
                notice = "设置已更新"
            } catch {
                notice = path == "/cookies/browser" ? "读取失败，请检查浏览器权限或改用导入 cookies.txt。" : error.localizedDescription
            }
        }
    }

    private func importCookies() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        run {
            do {
                let file = try FileHandle(forReadingFrom: url)
                defer { try? file.close() }
                let limit = 5 * 1024 * 1024
                let bytes = try file.read(upToCount: limit + 1) ?? Data()
                guard !bytes.isEmpty else { notice = "Cookie 文件为空"; return }
                guard bytes.count <= limit else { notice = "文件超过 5 MB"; return }
                let boundary = UUID().uuidString
                var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"cookies.txt\"\r\nContent-Type: text/plain\r\n\r\n".utf8)
                body.append(bytes)
                body.append(Data("\r\n--\(boundary)--\r\n".utf8))
                let type = "multipart/form-data; boundary=\(boundary)"
                let preview = try await client.sendJSON(CookieSummary.self, path: base + "/cookies/preview",
                                                        method: "POST", body: body, contentType: type)
                guard confirm("确认替换 Cookie？", "\(preview.totalCount) 条 · " + sites(preview.domains)) else { return }
                apply(try await client.sendJSON(DownloadSettings.self, path: base + "/cookies/file",
                                               method: "PUT", body: body, contentType: type))
                notice = "Cookie 已保存"
            } catch { notice = "导入失败，请检查文件权限和 Netscape 格式。" }
        }
    }
}
