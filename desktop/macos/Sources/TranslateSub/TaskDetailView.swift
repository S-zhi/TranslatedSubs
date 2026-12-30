import SwiftUI
import AppKit
import AVKit
import DesktopCore

@MainActor
struct TaskDetailView: View {
    @ObservedObject var store: StudioStore
    let task: StudioTask

    @State private var player: AVPlayer?
    @State private var previewURL: URL?
    @State private var loading = false
    @State private var previewError: String?
    @State private var previewRequest: Task<Void, Never>?
    @State private var previewGeneration = UUID()
    @State private var editing = false
    @State private var choosingRetry = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                detailHeader

                if task.isActive {
                    progressPanel
                }

                if let error = task.error, !error.isEmpty {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .foregroundStyle(.red)
                        .textSelection(.enabled)
                }

                if task.canResumeDownload == true { Label("可继续下载", systemImage: "arrow.down.circle") }
                if let mode = task.downloadSettings {
                    Text(mode == "latest" ? "使用最新下载设置" : "沿用原任务设置")
                }
                if task.proxyFromInstance == true { Text("代理来自插件实例配置") }
                if task.canRetry, let code = task.errorCode, let hint = downloadHints[code] {
                    Text(hint)
                    Button("前往下载与网络设置") { store.section = .download }
                }

                if task.canCancel || task.canRetry {
                    HStack(spacing: 10) {
                        if task.canCancel {
                            Button("取消任务", role: .destructive) { store.cancel(task) }
                                .buttonStyle(StudioQuietButtonStyle())
                        }
                        if task.canRetry {
                            Button("重试", systemImage: "arrow.clockwise") {
                                if task.sourceType == "url" && task.currentStep == "DOWNLOADING" {
                                    choosingRetry = true
                                } else { store.retry(task) }
                            }
                                .buttonStyle(StudioPrimaryButtonStyle())
                        }
                    }
                }

                if task.isAvailable {
                    previewStage
                    exportControls
                }
            }
            .padding(.horizontal, 34)
            .padding(.vertical, 26)
            .frame(maxWidth: 1080, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .background(StudioStyle.base)
        .alert("重试下载", isPresented: $choosingRetry) {
            Button("使用最新下载设置") { store.retry(task, settings: .latest) }
                .keyboardShortcut(.defaultAction)
            Button("沿用原任务设置") { store.retry(task, settings: .original) }
            Button("取消", role: .cancel) {}
        }
        .sheet(isPresented: $editing) {
            if let client = store.client {
                SubtitleEditorView(client: client, task: task)
            }
        }
        .onDisappear { clearPreview() }
        .onChange(of: task.id) { _, _ in clearPreview() }
    }

    private var detailHeader: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(task.displayTitle)
                .font(StudioStyle.display)
                .foregroundStyle(.white)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                Label(task.statusText, systemImage: task.isComplete ? "checkmark.circle.fill" : "clock")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(task.isComplete ? StudioStyle.positive : StudioStyle.muted)
                Circle()
                    .fill(StudioStyle.muted.opacity(0.6))
                    .frame(width: 3, height: 3)
                    .accessibilityHidden(true)
                Text(task.createdDate, format: .dateTime.year().month().day().hour().minute())
                    .font(.subheadline)
                    .foregroundStyle(StudioStyle.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var progressPanel: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .firstTextBaseline) {
                Label(currentStepText, systemImage: "waveform")
                    .font(StudioStyle.heading)
                    .foregroundStyle(.white)
                Spacer()
                Text("\(task.progress)%")
                    .font(.title3.weight(.semibold).monospacedDigit())
                    .foregroundStyle(StudioStyle.accent)
            }
            ProgressView(value: Double(min(100, max(0, task.progress))), total: 100)
                .tint(StudioStyle.accent)
                .accessibilityLabel("任务进度")
        }
        .padding(20)
        .studioPanel()
    }

    private var previewStage: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let player {
                NativePreviewPlayer(player: player)
                    .frame(height: 310)
                    .frame(maxWidth: .infinity)
                    .background(.black)
                    .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
            } else {
                ZStack {
                    TaskPoster(id: task.id) { StudioArtwork() }
                        .overlay {
                            LinearGradient(
                                colors: [.black.opacity(0.28), .clear, .black.opacity(0.16)],
                                startPoint: .leading, endPoint: .trailing
                            )
                        }
                    if loading {
                        VStack(spacing: 12) {
                            ProgressView().controlSize(.large).tint(.white)
                            Text("正在准备本地视频…")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(.white)
                        }
                    } else {
                        Button {
                            loadPreview()
                        } label: {
                            VStack(spacing: 12) {
                                Image(systemName: "play.fill")
                                    .font(.system(size: 24, weight: .semibold))
                                    .foregroundStyle(.white)
                                    .padding(24)
                                    .background(.ultraThinMaterial, in: Circle())
                                    .overlay { Circle().strokeBorder(.white.opacity(0.35), lineWidth: 1) }
                                Text("加载视频预览")
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.white)
                            }
                        }
                        .buttonStyle(.plain)
                        .disabled(store.client == nil)
                        .accessibilityHint("点击后下载并加载视频")
                    }
                }
                .frame(height: 310)
                .frame(maxWidth: .infinity)
                .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .strokeBorder(.white.opacity(0.14), lineWidth: 1)
                        .allowsHitTesting(false)
                }
            }
            if let previewError {
                Text(previewError)
                    .foregroundStyle(.red)
                    .font(.subheadline)
            }
        }
    }

    private var exportControls: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("导出与校对")
                .font(StudioStyle.heading)
                .foregroundStyle(.white)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 10) { exportActions }
                VStack(alignment: .leading, spacing: 10) { exportActions }
            }
        }
    }

    @ViewBuilder
    private var exportActions: some View {
        Button("导出视频", systemImage: "square.and.arrow.up") {
            store.export(task, kind: .video)
        }
        .buttonStyle(StudioPrimaryButtonStyle())
        Menu {
            subtitleButton("翻译字幕 · SRT", locale: .translated, format: .srt)
            subtitleButton("翻译字幕 · VTT", locale: .translated, format: .vtt)
            subtitleButton("原文字幕 · SRT", locale: .original, format: .srt)
            subtitleButton("原文字幕 · VTT", locale: .original, format: .vtt)
        } label: {
            Label("导出字幕", systemImage: "captions.bubble")
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(StudioStyle.raised, in: RoundedRectangle(cornerRadius: 10))
        Button("校对字幕", systemImage: "text.bubble") { editing = true }
            .buttonStyle(StudioQuietButtonStyle())
            .disabled(store.client == nil)
    }

    private var currentStepText: String {
        switch task.currentStep {
        case "PENDING": return "排队中"
        case "DOWNLOADING": return "下载视频"
        case "EXTRACTING": return "提取音频"
        case "TRANSCRIBING": return "语音识别"
        case "TRANSLATING": return "翻译字幕"
        case "BURNING": return "烧录字幕"
        case "SYNTHESIZING": return "生成配音"
        case "DUBBING": return "封装配音"
        case "SUCCESS": return "已完成"
        case "FAILED": return "失败"
        case "CANCELLED": return "已取消"
        default: return task.statusText
        }
    }

    private func subtitleButton(_ title: String, locale: SubtitleLocale, format: SubtitleFormat) -> some View {
        Button(title) {
            store.export(task, kind: .subtitle, subtitle: SubtitleExportOptions(locale: locale, format: format))
        }
    }

    private func loadPreview() {
        guard !loading, player == nil, let client = store.client else { return }
        loading = true
        previewError = nil
        let generation = UUID()
        previewGeneration = generation
        let taskID = task.id
        previewRequest = Task {
            var downloaded: URL?
            defer {
                if let downloaded { try? FileManager.default.removeItem(at: downloaded) }
                if previewGeneration == generation {
                    loading = false
                    previewRequest = nil
                }
            }
            do {
                downloaded = try await client.download(taskID: taskID, kind: .video)
                try Task.checkCancellation()
                guard previewGeneration == generation, let downloaded else { return }
                let destination = downloaded.deletingLastPathComponent()
                    .appendingPathComponent("translatesub-preview-\(UUID().uuidString).mp4")
                try FileManager.default.moveItem(at: downloaded, to: destination)
                self.previewURL = destination
                TaskArtwork.capture(destination, for: taskID)
                player = AVPlayer(url: destination)
            } catch {
                if !Task.isCancelled && previewGeneration == generation {
                    previewError = "无法加载视频，请检查任务产物后重试。"
                }
            }
        }
    }

    private func clearPreview() {
        previewGeneration = UUID()
        previewRequest?.cancel()
        previewRequest = nil
        player?.pause()
        player = nil
        if let previewURL { try? FileManager.default.removeItem(at: previewURL) }
        previewURL = nil
        loading = false
        previewError = nil
    }
}

private struct NativePreviewPlayer: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.showsSharingServiceButton = false
        view.showsFullScreenToggleButton = true
        view.videoGravity = .resizeAspect
        view.player = player
        return view
    }

    func updateNSView(_ view: AVPlayerView, context: Context) {
        if view.player !== player {
            view.player = player
        }
    }

    static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) {
        view.player = nil
    }
}
