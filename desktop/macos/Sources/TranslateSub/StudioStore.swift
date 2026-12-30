import AppKit
import Combine
import DesktopCore
import Foundation
import UniformTypeIdentifiers

enum StudioSection: Hashable {
    case create, all, active, completed, failed, models, download, detail(String)
}

@MainActor
final class StudioStore: ObservableObject {
    @Published var section: StudioSection = .create
    @Published private(set) var subtitleOperations: [String: SubtitleOperation] = [:]
    @Published private(set) var tasks: [StudioTask] = []
    @Published private(set) var status: StudioStatus?
    @Published private(set) var update: StudioUpdate?
    @Published var subtitlePreset = ""
    @Published private(set) var subtitleStyles: SubtitleStyleCatalog?
    @Published var link = ""
    @Published private(set) var file: URL?
    @Published private(set) var isSubmitting = false
    @Published private(set) var isCheckingUpdate = false
    @Published var errorMessage: String?
    @Published private(set) var connectionError: String?
    @Published private(set) var client: BackendClient?
    var onExport: ((String, ExportKind, SubtitleExportOptions) -> Void)?

    private var generation = UUID()
    private var revision = 0
    private var polling: Task<Void, Never>?
    private var refreshing: Task<Void, Never>?
    private var refreshPending = false
    private var submitting: Task<Void, Never>?
    private var checking: Task<Void, Never>?
    private var operations: [String: Task<Void, Never>] = [:]

    var canSubmit: Bool {
        guard client != nil, status?.models.ready == true, !isSubmitting else { return false }
        if file != nil { return true }
        guard let url = URL(string: link.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(), ["http", "https"].contains(scheme),
              url.host != nil else { return false }
        return true
    }

    func connect(_ client: BackendClient) {
        if self.client === client { return }
        stop()
        self.client = client
        connectionError = nil
        let current = generation
        refresh()
        polling = Task { [weak self] in
            while !Task.isCancelled {
                let busy = self?.tasks.contains(where: { $0.isActive }) == true || self?.status?.models.state == "preparing"
                try? await Task.sleep(nanoseconds: busy ? 1_500_000_000 : 4_000_000_000)
                guard !Task.isCancelled, let self, self.generation == current else { return }
                self.refresh()
            }
        }
    }

    func fail(_ message: String) {
        stop()
        connectionError = message
    }

    func stop() {
        generation = UUID()
        polling?.cancel()
        refreshing?.cancel()
        submitting?.cancel()
        checking?.cancel()
        operations.values.forEach { $0.cancel() }
        operations.removeAll()
        subtitleOperations.removeAll()
        polling = nil
        refreshing = nil
        submitting = nil
        checking = nil
        refreshPending = false
        isSubmitting = false
        isCheckingUpdate = false
        client = nil
    }

    func newTask() {
        section = .create
    }

    func openFile() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.title = "选择本地视频"
        panel.allowedContentTypes = [.movie, .video]
        if panel.runModal() == .OK, let url = panel.url { selectFile(url) }
    }

    func selectFile(_ url: URL) {
        let extensions: Set<String> = ["mp4", "mov", "mkv", "webm", "avi", "m4v", "flv", "ts", "mpeg", "mpg", "wmv"]
        var isDirectory: ObjCBool = false
        guard url.isFileURL, FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory),
              !isDirectory.boolValue, extensions.contains(url.pathExtension.lowercased()) else {
            errorMessage = "请选择受支持的视频文件，文件夹无法作为视频导入。"
            return
        }
        file = url
        link = ""
        section = .create
    }

    func clearFile() { file = nil }

    func refresh() {
        guard let client else { return }
        guard refreshing == nil else {
            refreshPending = true
            return
        }
        let current = generation
        let version = revision
        refreshing = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.generation == current {
                    self.refreshing = nil
                    if self.refreshPending {
                        self.refreshPending = false
                        self.refresh()
                    }
                }
            }
            do {
                async let status = client.fetchStatus()
                async let tasks = client.fetchTasks()
                async let styles = try? client.fetchSubtitleStyles()
                let result = try await (status, tasks)
                let catalog = await styles
                guard !Task.isCancelled, self.generation == current, self.revision == version else { return }
                if let catalog { self.subtitleStyles = catalog }
                self.applyStatus(result.0)
                self.tasks = result.1
                // Only a refresh started after the POST can release an accepted job.
                self.subtitleOperations = self.subtitleOperations.filter { $0.value != .accepted }
                self.connectionError = nil
            } catch {
                guard !Task.isCancelled, self.generation == current, self.revision == version else { return }
                self.connectionError = self.message(for: error)
            }
        }
    }

    func submit() {
        guard canSubmit, let client else { return }
        let input: StudioInput = file.map { .file($0) } ?? .link(link.trimmingCharacters(in: .whitespacesAndNewlines))
        let preset = subtitlePreset
        isSubmitting = true
        let current = generation
        submitting = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.generation == current {
                    self.isSubmitting = false
                    self.submitting = nil
                }
            }
            do {
                // Health checks briefly mark the coordinator as preparing. Wait for its
                // authoritative ready snapshot before admitting a new task.
                var fresh = try await client.fetchStatus()
                for _ in 0..<12 where !fresh.ready && fresh.models.state == "preparing" {
                    try await Task.sleep(nanoseconds: 500_000_000)
                    fresh = try await client.fetchStatus()
                }
                guard !Task.isCancelled, self.generation == current else { return }
                self.applyStatus(fresh)
                guard fresh.ready else {
                    self.errorMessage = fresh.models.error ?? "本地模型尚未就绪，请查看模型准备状态后重试。"
                    return
                }
                let task = try await client.submit(input, preset: preset)
                guard !Task.isCancelled, self.generation == current else { return }
                self.revision += 1
                self.tasks.removeAll { $0.id == task.id }
                self.tasks.insert(task, at: 0)
                self.section = .detail(task.id)
                // Preserve a new draft entered while the upload was running.
                switch input {
                case .file(let url):
                    TaskArtwork.capture(url, for: task.id)
                    if self.file == url { self.file = nil }
                case .link(let value):
                    if self.link.trimmingCharacters(in: .whitespacesAndNewlines) == value { self.link = "" }
                }
                self.refresh()
            } catch {
                guard !Task.isCancelled, self.generation == current else { return }
                self.errorMessage = self.message(for: error)
                // A lost response may have created the task. Refresh before another attempt.
                self.revision += 1
                self.refresh()
            }
        }
    }

    func beginSubtitleOperation(_ id: String, saving: Bool) -> Bool {
        guard let task = tasks.first(where: { $0.id == id }),
              SubtitleOperation.canSubmit(status: task.status, hasSubtitles: task.needSubtitle,
                                          pending: subtitleOperations[id]) else { return false }
        subtitleOperations[id] = saving ? .saving : .submitting
        return true
    }

    func endSubtitleOperation(_ id: String, accepted: Bool = false) {
        subtitleOperations[id] = accepted ? .accepted : nil
        revision += 1
        refresh()
    }

    func submitReburn(_ id: String, styleRevision: Int?) async throws {
        subtitleOperations[id] = .submitting
        do {
            guard let client else { throw DesktopError.invalidResponse }
            try await client.reburn(id, revision: styleRevision)
            endSubtitleOperation(id, accepted: true)
        } catch {
            endSubtitleOperation(id)
            throw error
        }
    }

    func cancel(_ task: StudioTask) {
        perform(key: task.id) { try await $0.cancelTask(task.id) }
    }

    func retry(_ task: StudioTask, settings: DownloadRetry? = nil) {
        perform(key: task.id) { try await $0.retryTask(task.id, settings: settings) }
    }

    func retryModels() {
        perform(key: "models") { try await $0.retryModels() }
    }

    private func perform(key: String, action: @escaping (BackendClient) async throws -> Void) {
        guard let client, operations[key] == nil else { return }
        let current = generation
        operations[key] = Task { [weak self] in
            guard let self else { return }
            defer { if self.generation == current { self.operations[key] = nil } }
            do {
                try await action(client)
            } catch {
                if !Task.isCancelled, self.generation == current {
                    self.errorMessage = self.message(for: error)
                }
            }
            guard !Task.isCancelled, self.generation == current else { return }
            self.revision += 1
            self.refresh()
        }
    }

    func checkUpdate() {
        guard let client, !isCheckingUpdate else { return }
        isCheckingUpdate = true
        let current = generation
        checking = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.generation == current {
                    self.isCheckingUpdate = false
                    self.checking = nil
                }
            }
            do {
                var result = try await client.fetchUpdate(force: true)
                guard !Task.isCancelled, self.generation == current else { return }
                self.update = result
                for _ in 0..<45 where result.state == "checking" {
                    try await Task.sleep(nanoseconds: 1_000_000_000)
                    result = try await client.fetchUpdate(force: false)
                    guard !Task.isCancelled, self.generation == current else { return }
                    self.update = result
                }
                if result.state == "checking" {
                    self.errorMessage = "更新检查超时，请稍后重试。"
                }
            } catch {
                if !Task.isCancelled, self.generation == current {
                    self.errorMessage = self.message(for: error)
                }
            }
        }
    }

    func export(_ task: StudioTask, kind: ExportKind, subtitle: SubtitleExportOptions = .default) {
        onExport?(task.id, kind, subtitle)
    }

    private func applyStatus(_ incoming: StudioStatus) {
        // Preserve the last verified ready state while the server rechecks
        // already-ready models. A failed or changing model still takes effect.
        if let previous = status, previous.models.ready,
           incoming.models.state == "preparing", !incoming.models.models.isEmpty,
           incoming.models.models.allSatisfy({ $0.status == "ready" }) {
            status = StudioStatus(version: incoming.version, ready: true, activeTasks: incoming.activeTasks,
                                  models: StudioPreparation(state: "ready", ready: true, error: nil,
                                                            models: incoming.models.models))
        } else {
            status = incoming
        }
    }

    private func message(for error: Error) -> String {
        if let error = error as? LocalizedError, let description = error.errorDescription {
            return description
        }
        return "无法连接本地服务，请稍后重试。"
    }
}
