import SwiftUI

private struct EditorCue: Codable, Identifiable {
    var id: String
    var index: Int
    var start: Double
    var end: Double
    var text: String

    func matches(_ other: Self) -> Bool {
        index == other.index && start == other.start && end == other.end && text == other.text
    }
}

private struct EditorDocument: Decodable {
    var original: [EditorCue]
    var translated: [EditorCue]
    var hasOriginal: Bool
    var hasTranslated: Bool
    var currentVersion: String?
    var versions: [String]

    func matches(_ other: Self) -> Bool {
        func same(_ a: [EditorCue], _ b: [EditorCue]) -> Bool {
            a.count == b.count && zip(a, b).allSatisfy { $0.0.matches($0.1) }
        }
        return same(original, other.original) && same(translated, other.translated)
    }
}

private struct EditorBatch: Encodable {
    struct Track: Encodable {
        var locale: String
        var entries: [EditorCue]
    }
    var documents: [Track]
    var version: String?
}

private struct EditorSaveResult: Decodable {
    var ok: Bool
}

struct SubtitleEditorView: View {
    let client: BackendClient
    let task: StudioTask
    @Environment(\.dismiss) private var dismiss
    @State private var source: EditorDocument?
    @State private var original: [EditorCue] = []
    @State private var translated: [EditorCue] = []
    @State private var locale = "translated"
    @State private var loading = true
    @State private var saving = false
    @State private var error: String?
    @State private var confirmClose = false
    @State private var defaultSource: EditorDocument?
    @State private var confirmApply = false
    @State private var pendingVersion: String?
    @State private var confirmSwitch = false

    private var dirty: Bool {
        guard let source else { return false }
        func same(_ a: [EditorCue], _ b: [EditorCue]) -> Bool {
            a.count == b.count && zip(a, b).allSatisfy { $0.0.matches($0.1) }
        }
        return !same(original, source.original) || !same(translated, source.translated)
    }

    private var path: String { "api/tasks/\(task.id)/subtitles" }
    private func versionPath(_ version: String?) -> String {
        guard let version else { return path }
        var components = URLComponents()
        components.queryItems = [URLQueryItem(name: "version", value: version)]
        return path + "?" + (components.percentEncodedQuery ?? "")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("字幕校对").font(StudioStyle.display)
                    Text(task.displayTitle)
                        .font(.subheadline)
                        .foregroundStyle(StudioStyle.muted)
                        .lineLimit(1)
                }
                Spacer()
                Button("关闭") { close() }
                    .buttonStyle(StudioQuietButtonStyle())
                    .keyboardShortcut(.cancelAction)
            }
            .padding(.bottom, 24)

            if loading {
                Spacer()
                ProgressView("正在读取字幕…").frame(maxWidth: .infinity)
                Spacer()
            } else if let source {
                HStack(spacing: 14) {
                    Picker("字幕轨道", selection: $locale) {
                        if source.hasOriginal { Text("原文").tag("original") }
                        if source.hasTranslated { Text("译文").tag("translated") }
                    }
                    .pickerStyle(.segmented)
                    .frame(maxWidth: 220)
                    Spacer()
                    Menu {
                        Button("当前字幕") { switchVersion(nil) }
                        ForEach(source.versions, id: \.self) { version in
                            Button(version) { switchVersion(version) }
                        }
                    } label: {
                        Label(source.currentVersion ?? "当前字幕", systemImage: "clock.arrow.circlepath")
                            .font(.subheadline)
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .disabled(saving)
                    .accessibilityLabel("字幕版本")
                    .accessibilityValue(source.currentVersion ?? "当前字幕")
                }
                .padding(.bottom, 14)

                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        if locale == "original" {
                            ForEach($original) { $cue in cueRow($cue) }
                        } else {
                            ForEach($translated) { $cue in cueRow($cue) }
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                }
                .studioPanel(radius: 18)
                .disabled(saving)
            } else {
                Spacer()
                Button("重新加载") { Task { await load() } }
                    .buttonStyle(StudioQuietButtonStyle())
                    .frame(maxWidth: .infinity)
                Spacer()
            }
            if let error {
                Text(error)
                    .font(.callout)
                    .foregroundStyle(StudioStyle.accent)
                    .textSelection(.enabled)
                    .padding(.top, 10)
            }
            HStack(spacing: 16) {
                Text("先备份当前字幕，再应用到默认字幕。已压制的视频保持不变。")
                    .font(.caption)
                    .foregroundStyle(StudioStyle.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button {
                    confirmApply = true
                } label: {
                    if saving { ProgressView().controlSize(.small) }
                    else { Text("保存并应用") }
                }
                .buttonStyle(StudioPrimaryButtonStyle())
                .disabled(!dirty || saving || loading || source == nil)
                .keyboardShortcut("s", modifiers: .command)
            }
            .padding(.top, 18)
        }
        .padding(28)
        .frame(minWidth: 620, idealWidth: 780, minHeight: 440, idealHeight: 600)
        .foregroundStyle(.white)
        .background(StudioStyle.base)
        .preferredColorScheme(.dark)
        .interactiveDismissDisabled(dirty || saving)
        .confirmationDialog("有未保存的修改", isPresented: $confirmClose) {
            Button("放弃修改", role: .destructive) { dismiss() }
            Button("继续编辑", role: .cancel) {}
        } message: {
            Text("关闭后本次修改将丢失。")
        }
        .confirmationDialog("将修改应用到默认字幕？", isPresented: $confirmApply) {
            Button("备份并应用") { Task { await save() } }
            Button("取消", role: .cancel) {}
        } message: {
            Text("当前默认字幕将先备份为新版本。已压制的视频不会改变。")
        }
        .confirmationDialog("切换版本会丢失未保存的修改", isPresented: $confirmSwitch) {
            Button("放弃修改并切换", role: .destructive) {
                Task { await load(version: pendingVersion) }
            }
            Button("继续编辑", role: .cancel) {}
        }
        .task { await load() }
    }

    private func cueRow(_ cue: Binding<EditorCue>) -> some View {
        SubtitleCueEditor(cue: cue)
    }

    private func close() {
        guard !saving else { return }
        if dirty { confirmClose = true } else { dismiss() }
    }

    private func switchVersion(_ version: String?) {
        guard version != source?.currentVersion else { return }
        if dirty {
            pendingVersion = version
            confirmSwitch = true
        } else {
            Task { await load(version: version) }
        }
    }

    @MainActor private func load(version: String? = nil) async {
        loading = true
        error = nil
        defer { loading = false }
        do {
            let doc = try await client.sendJSON(EditorDocument.self, path: versionPath(version))
            let current: EditorDocument
            if version == nil { current = doc }
            else { current = try await client.sendJSON(EditorDocument.self, path: path) }
            defaultSource = current
            source = doc
            original = doc.original
            translated = doc.translated
            locale = doc.hasTranslated ? "translated" : "original"
        } catch {
            self.error = "读取字幕失败，请确认任务已生成字幕后重试。"
        }
    }

    @MainActor private func save() async {
        guard let source, !saving else { return }
        let tracks = [
            EditorBatch.Track(locale: "original", entries: original),
            EditorBatch.Track(locale: "translated", entries: translated)
        ].filter { !$0.entries.isEmpty }
        guard !tracks.isEmpty, tracks.allSatisfy({ track in
            track.entries.allSatisfy { $0.start.isFinite && $0.end.isFinite && $0.start >= 0 && $0.end > $0.start }
        }) else {
            error = "每条字幕的结束时间必须大于开始时间，且时间不能为负数。"
            return
        }
        saving = true
        error = nil
        defer { saving = false }
        var backupVersion: String?
        do {
            // IDs are regenerated on each GET, so compare content only.
            let latest = try await client.sendJSON(EditorDocument.self, path: versionPath(source.currentVersion))
            guard source.matches(latest) else {
                error = "当前字幕已被其他操作修改。请保留你的修改并重新打开编辑器后核对。"
                return
            }
            guard let defaultSource else { error = "请重新加载默认字幕。"; return }
            let current = try await client.sendJSON(EditorDocument.self, path: path)
            guard defaultSource.matches(current) else {
                error = "默认字幕已被其他操作修改，请重新打开编辑器后核对。"
                return
            }
            let backup = [
                EditorBatch.Track(locale: "original", entries: current.original),
                EditorBatch.Track(locale: "translated", entries: current.translated)
            ].filter { !$0.entries.isEmpty }
            guard !backup.isEmpty else { error = "没有可备份的默认字幕。"; return }
            let version = "v" + String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(15))
            let backupBody = try JSONEncoder().encode(EditorBatch(documents: backup, version: version))
            let backedUp = try await client.sendJSON(EditorSaveResult.self, path: path + "/batch", method: "PUT", body: backupBody)
            guard backedUp.ok else { error = "备份失败，默认字幕未应用修改。"; return }
            backupVersion = version

            // The API has no conditional write. Recheck after backup to reduce
            // the chance of overwriting a concurrent edit.
            let beforeApply = try await client.sendJSON(EditorDocument.self, path: path)
            guard current.matches(beforeApply) else {
                error = "备份后默认字幕发生变化，已停止应用。"
                return
            }
            let body = try JSONEncoder().encode(EditorBatch(documents: tracks, version: nil))
            let result = try await client.sendJSON(EditorSaveResult.self, path: path + "/batch", method: "PUT", body: body)
            guard result.ok else { error = "备份已完成，应用字幕失败。"; return }
            dismiss()
        } catch {
            if let backupVersion {
                self.error = "备份 \(backupVersion) 已完成，应用结果无法确认。请重新打开编辑器核对默认字幕。"
            } else {
                self.error = "保存字幕失败，请检查本地服务后重试。"
            }
        }
    }
}

private struct SubtitleCueEditor: View {
    @Binding var cue: EditorCue
    private enum Field: Hashable { case start, end, text }
    @FocusState private var field: Field?
    private var editing: Bool { field != nil }

    var body: some View {
        HStack(alignment: .top, spacing: 16) {
            Text(String(format: "%02d", cue.index))
                .font(.system(size: 16, weight: .semibold, design: .monospaced))
                .foregroundStyle(editing ? StudioStyle.accent : StudioStyle.muted)
                .frame(width: 32, alignment: .leading)
                .padding(.top, 3)
                .accessibilityLabel("字幕段落 \(cue.index)")
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 7) {
                    TextField("开始秒数", value: $cue.start, format: .number.precision(.fractionLength(0...3)).grouping(.never))
                        .focused($field, equals: .start)
                        .accessibilityLabel("开始秒数")
                    Text("—").foregroundStyle(StudioStyle.muted)
                    TextField("结束秒数", value: $cue.end, format: .number.precision(.fractionLength(0...3)).grouping(.never))
                        .focused($field, equals: .end)
                        .accessibilityLabel("结束秒数")
                    Text("秒").foregroundStyle(StudioStyle.muted)
                }
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundStyle(StudioStyle.muted)
                .textFieldStyle(.plain)
                .frame(maxWidth: 250, alignment: .leading)

                TextField("字幕文本", text: $cue.text, axis: .vertical)
                    .textFieldStyle(.plain)
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(.white)
                    .lineLimit(1...6)
                    .focused($field, equals: .text)
                    .accessibilityLabel("第 \(cue.index) 段字幕文本")
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 14)
        .background {
            if editing {
                RoundedRectangle(cornerRadius: 12)
                    .fill(StudioStyle.accent.opacity(0.10))
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(StudioStyle.accent.opacity(0.38), lineWidth: 1)
            }
        }
        .overlay(alignment: .bottom) {
            if !editing {
                Rectangle()
                    .fill(StudioStyle.line)
                    .frame(height: 1)
                    .padding(.leading, 60)
            }
        }
    }
}
