import Foundation
import DesktopCore

private enum StudioAPIError: LocalizedError {
    case http(Int), connection, invalidInput

    var errorDescription: String? {
        switch self {
        case .http(401), .http(403): return "本地服务会话已失效，请重新打开应用。"
        case .http(404): return "请求的任务或资源不存在。"
        case .http(409): return "任务状态已变化，请刷新后重试。"
        case .http(422): return "输入内容无效，请检查后重试。"
        case .http(let code): return "本地服务请求失败（HTTP \(code)）。"
        case .connection: return "无法连接本地服务，请检查服务状态后重试。"
        case .invalidInput: return "输入内容无效，请检查文件或链接。"
        }
    }
}

private struct SubtitleRequestError: Decodable, LocalizedError {
    let detail: String
    var errorDescription: String? { detail }
}

private struct ReburnAcknowledgement: Decodable {
    let ok: Bool
    let background: Bool
}

struct SubtitleAvailability: Decodable {
    let hasOriginal: Bool
    let hasTranslated: Bool
}

extension BackendClient {
    private func studioURL(_ path: String) throws -> URL {
        guard !path.hasPrefix("/"), !path.contains(".."),
              let components = URLComponents(string: path),
              components.scheme == nil, components.host == nil, components.fragment == nil,
              let url = components.url(relativeTo: origin.url)?.absoluteURL,
              origin.allows(url) else { throw DesktopError.invalidMessage }
        return url
    }

    private func studioSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.connectionProxyDictionary = [:]
        configuration.timeoutIntervalForRequest = 30
        configuration.timeoutIntervalForResource = 3600
        return URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    private func studioResponse<T: Decodable>(_ type: T.Type, data: Data, response: URLResponse,
                                               expected: URL) throws -> T {
        guard let http = response as? HTTPURLResponse, http.url == expected else {
            throw DesktopError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            if expected.pathComponents.contains("subtitles"), [400, 404, 409, 422].contains(http.statusCode),
               let reason = try? JSONDecoder().decode(SubtitleRequestError.self, from: data) {
                throw reason
            }
            throw StudioAPIError.http(http.statusCode)
        }
        guard data.count <= 16 * 1024 * 1024 else { throw DesktopError.invalidResponse }
        do { return try JSONDecoder().decode(type, from: data) }
        catch { throw DesktopError.invalidResponse }
    }

    func sendJSON<T: Decodable>(_ type: T.Type, path: String, method: String = "GET",
                                body: Data? = nil, contentType: String = "application/json") async throws -> T {
        let url = try studioURL(path)
        var req = request(url: url, method: method)
        if let body {
            req.httpBody = body
            req.setValue(contentType, forHTTPHeaderField: "Content-Type")
        }
        let session = studioSession()
        defer { session.invalidateAndCancel() }
        do {
            let (data, response) = try await session.data(for: req)
            return try studioResponse(type, data: data, response: response, expected: url)
        } catch is CancellationError { throw CancellationError() }
        catch let error as URLError {
            if error.code == .cancelled { throw CancellationError() }
            throw StudioAPIError.connection
        }
    }

    func fetchSubtitleStyles() async throws -> SubtitleStyleCatalog {
        try await sendJSON(SubtitleStyleCatalog.self, path: "api/settings/subtitle-styles")
    }

    func reburn(_ id: String, revision: Int? = nil) async throws {
        let response = try await sendJSON(ReburnAcknowledgement.self,
            path: "api/tasks/\(id)/subtitles/burn", method: "POST", body: try SubtitleStyleCatalog.reburnBody(revision: revision))
        guard response.ok && response.background else { throw DesktopError.invalidResponse }
    }

    func reburnStatus(_ id: String) async throws -> ReburnStatus {
        try await sendJSON(ReburnStatus.self, path: "api/tasks/\(id)/subtitles/burn/status")
    }

    func fetchStatus() async throws -> StudioStatus {
        try await sendJSON(StudioStatus.self, path: "api/desktop/status")
    }

    func fetchTasks() async throws -> [StudioTask] {
        let pageSize = 200
        let maximum = 2000
        var result: [StudioTask] = []
        var seen = Set<String>()
        for offset in stride(from: 0, to: maximum, by: pageSize) {
            let page = try await sendJSON([StudioTask].self, path: "api/tasks?offset=\(offset)&limit=\(pageSize)")
            for task in page where seen.insert(task.id).inserted { result.append(task) }
            if page.count < pageSize { break }
        }
        return result
    }

    func submit(_ input: StudioInput, preset: String = "") async throws -> StudioTask {
        let styleFields = SubtitleStyleCatalog.creationFields(preset)
        switch input {
        case .link(let value):
            let link = value.trimmingCharacters(in: .whitespacesAndNewlines)
            guard let url = URL(string: link), ["http", "https"].contains(url.scheme?.lowercased() ?? ""),
                  url.host != nil else { throw StudioAPIError.invalidInput }
            var fields: [String: Any] = [
                "url": link, "sourceLang": "en", "targetLang": "zh-CN",
                "mode": "bilingual", "burn": "hard", "model": "local:base.en",
                "engine": "local-opus-en-zh", "needSubtitle": true
            ]
            for (key, value) in styleFields { fields[key] = value }
            let body = try JSONSerialization.data(withJSONObject: fields)
            return try await sendJSON(StudioTask.self, path: "api/tasks", method: "POST", body: body)
        case .file(let url):
            return try await uploadStudioFile(url, styleFields: styleFields)
        }
    }

    private func uploadStudioFile(_ file: URL, styleFields: [String: String]) async throws -> StudioTask {
        let access = file.startAccessingSecurityScopedResource()
        defer { if access { file.stopAccessingSecurityScopedResource() } }
        let boundary = "TranslateSub-\(UUID().uuidString)"
        let staged = FileManager.default.temporaryDirectory.appendingPathComponent("translatesub-upload-\(UUID().uuidString)")
        guard FileManager.default.createFile(atPath: staged.path, contents: nil,
                                              attributes: [.posixPermissions: 0o600]) else {
            throw DesktopError.fileOperation
        }
        defer { try? FileManager.default.removeItem(at: staged) }
        do {
            let output = try FileHandle(forWritingTo: staged)
            defer { try? output.close() }
            func write(_ text: String) throws { try output.write(contentsOf: Data(text.utf8)) }
            let fields = [
                "sourceLang": "en", "targetLang": "zh-CN", "mode": "bilingual",
                "burn": "hard", "model": "local:base.en", "engine": "local-opus-en-zh",
                "needSubtitle": "true", "ttsEnabled": "false"
            ]
            for (key, value) in fields.merging(styleFields, uniquingKeysWith: { _, new in new }) {
                try write("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(key)\"\r\n\r\n\(value)\r\n")
            }
            let filename = file.lastPathComponent.replacingOccurrences(of: "\\", with: "_")
                .replacingOccurrences(of: "\"", with: "_")
                .replacingOccurrences(of: "\r", with: "_").replacingOccurrences(of: "\n", with: "_")
            try write("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\nContent-Type: application/octet-stream\r\n\r\n")
            let input = try FileHandle(forReadingFrom: file)
            defer { try? input.close() }
            while let chunk = try input.read(upToCount: 1024 * 1024), !chunk.isEmpty {
                try Task.checkCancellation()
                try output.write(contentsOf: chunk)
            }
            try write("\r\n--\(boundary)--\r\n")
        } catch is CancellationError { throw CancellationError() }
        catch { throw DesktopError.fileOperation }

        let url = try studioURL("api/tasks/upload")
        var req = request(url: url, method: "POST")
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        let session = studioSession()
        defer { session.invalidateAndCancel() }
        do {
            let (data, response) = try await session.upload(for: req, fromFile: staged)
            return try studioResponse(StudioTask.self, data: data, response: response, expected: url)
        } catch is CancellationError { throw CancellationError() }
        catch let error as URLError {
            if error.code == .cancelled { throw CancellationError() }
            throw StudioAPIError.connection
        }
    }

    func cancelTask(_ id: String) async throws {
        guard BridgeCommand.validTaskID(id) else { throw DesktopError.invalidMessage }
        _ = try await sendJSON(StudioTask.self, path: "api/tasks/\(id)/cancel", method: "POST")
    }

    func retryTask(_ id: String, settings: DownloadRetry? = nil) async throws {
        guard BridgeCommand.validTaskID(id) else { throw DesktopError.invalidMessage }
        _ = try await sendJSON(StudioTask.self, path: "api/tasks/\(id)/retry", method: "POST", body: settings?.requestBody())
    }

    func retryModels() async throws {
        _ = try await sendJSON(StudioPreparation.self, path: "api/desktop/models/retry", method: "POST")
    }

    func fetchUpdate(force: Bool = true) async throws -> StudioUpdate {
        try await sendJSON(StudioUpdate.self, path: "api/desktop/updates?force=\(force)")
    }
}
