import SwiftUI
import AppKit

struct ModelsView: View {
    @ObservedObject var store: StudioStore
    @State private var confirmDownload = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                modelHero
                modelsSection
                updateSection
            }
            .frame(maxWidth: 1080, alignment: .leading)
            .padding(.horizontal, 34)
            .padding(.vertical, 26)
            .frame(maxWidth: .infinity, alignment: .top)
        }
        .background(StudioStyle.base)
        .confirmationDialog("在系统浏览器中下载更新？", isPresented: $confirmDownload) {
            Button("打开下载链接") {
                if let url = safeDownloadURL {
                    NSWorkspace.shared.open(url)
                }
            }
            Button("取消", role: .cancel) {}
        } message: {
            Text("下载将通过浏览器进行。")
        }
    }

    private var modelHero: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 10) {
                Text("本地模型与更新")
                    .font(StudioStyle.display)
                    .foregroundStyle(.white)
                Text("管理本地处理模型与应用版本")
                    .font(.callout)
                    .foregroundStyle(StudioStyle.muted)
            }
            Spacer(minLength: 8)
            ModelCircuitArtwork()
                .frame(width: 180, height: 100)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 20)
        .background {
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .fill(LinearGradient(colors: [StudioStyle.surface, StudioStyle.accent.opacity(0.17), StudioStyle.surface], startPoint: .topLeading, endPoint: .bottomTrailing))
        }
        .overlay {
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .strokeBorder(StudioStyle.line, lineWidth: 1)
        }
    }

    private var modelsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("模型准备").font(StudioStyle.heading)
                Spacer()
                if let preparation = store.status?.models {
                    Text(preparation.ready ? "已就绪" : preparation.state == "failed" ? "需要处理" : "准备中")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(preparation.ready ? StudioStyle.positive : StudioStyle.muted)
                }
            }
            if let preparation = store.status?.models {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(preparation.models) { model in
                        modelRow(model)
                        if model.id != preparation.models.last?.id {
                            Rectangle().fill(StudioStyle.line).frame(height: 1)
                        }
                    }
                    if let error = preparation.error, !error.isEmpty {
                        Text(error).font(.callout).foregroundStyle(StudioStyle.accent)
                            .padding(.vertical, 10)
                    }
                    if preparation.state == "failed" || preparation.models.contains(where: { $0.status == "failed" }) {
                        Button("重试模型准备") { store.retryModels() }
                            .buttonStyle(StudioQuietButtonStyle())
                            .padding(.vertical, 10)
                    }
                }
                .padding(.horizontal, 18)
                .studioPanel()
            } else {
                Text("连接引擎后显示模型状态。")
                    .foregroundStyle(StudioStyle.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(18)
                    .studioPanel()
            }
        }
    }

    private func modelRow(_ model: StudioModel) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(alignment: .firstTextBaseline) {
                Text(model.name).font(.headline)
                Spacer()
                Text(statusLabel(model.status))
                    .font(.callout)
                    .foregroundStyle(model.status == "ready" ? StudioStyle.positive : StudioStyle.muted)
            }
            if let total = model.totalBytes, total > 0, model.status != "ready" {
                ProgressView(value: Double(min(max(model.downloadedBytes, 0), total)), total: Double(total))
                    .tint(StudioStyle.accent)
                Text("\(ByteCountFormatter.string(fromByteCount: model.downloadedBytes, countStyle: .file)) / \(ByteCountFormatter.string(fromByteCount: total, countStyle: .file))")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(StudioStyle.muted)
            } else if ["downloading", "converting", "checking", "installing", "loading"].contains(model.status) {
                ProgressView().controlSize(.small)
            }
            if let error = model.error, !error.isEmpty {
                Text(error).font(.callout).foregroundStyle(StudioStyle.accent)
            }
        }
        .padding(.vertical, 16)
    }

    private var updateSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("应用更新").font(StudioStyle.heading)
            VStack(alignment: .leading, spacing: 12) {
                if let update = store.update {
                    Text("当前版本 · \(update.currentVersion)")
                        .font(.headline)
                    Text(updateLabel(update.state)).foregroundStyle(StudioStyle.muted)
                    if let version = update.version, update.state == "available" {
                        Text("新版本 · \(version)").font(.headline)
                    }
                    if let notes = update.releaseNotes, !notes.isEmpty {
                        Text(notes).font(.callout).textSelection(.enabled)
                    }
                    if let error = update.error, !error.isEmpty {
                        Text(error).font(.callout).foregroundStyle(StudioStyle.accent)
                    }
                } else {
                    Text("尚未检查更新").foregroundStyle(StudioStyle.muted)
                }
                HStack {
                    Button("检查更新") { store.checkUpdate() }
                        .buttonStyle(StudioQuietButtonStyle())
                        .disabled(store.isCheckingUpdate)
                    if store.isCheckingUpdate {
                        ProgressView().controlSize(.small)
                    }
                    if store.update?.state == "available", safeDownloadURL != nil {
                        Button("下载更新") { confirmDownload = true }
                            .buttonStyle(StudioPrimaryButtonStyle())
                    }
                }
            }
            .padding(18)
            .frame(maxWidth: .infinity, alignment: .leading)
            .studioPanel()
        }
    }

    private var safeDownloadURL: URL? {
        guard let url = store.update?.downloadURL,
              url.scheme?.lowercased() == "https",
              url.host != nil, url.user == nil, url.password == nil else { return nil }
        return url
    }

    private func statusLabel(_ status: String) -> String {
        switch status {
        case "ready": return "已就绪"
        case "not_installed": return "未安装"
        case "downloading": return "下载中"
        case "converting": return "转换中"
        case "checking": return "检查中"
        case "installing": return "安装中"
        case "loading": return "加载中"
        case "failed": return "准备失败"
        default: return status
        }
    }

    private func updateLabel(_ state: String) -> String {
        switch state {
        case "checking": return "正在检查更新"
        case "current": return "已是最新版本"
        case "available": return "有新版本可用"
        case "disabled": return "当前发行版未配置更新服务"
        case "failed": return "检查更新失败"
        default: return state
        }
    }
}

private struct ModelCircuitArtwork: View {
    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width * 0.56, y: size.height * 0.5)
            let chip = CGRect(x: center.x - 23, y: center.y - 23, width: 46, height: 46)
            for index in 0..<5 {
                let offset = CGFloat(index - 2) * 8
                var traces = Path()
                traces.move(to: CGPoint(x: chip.minX, y: center.y + offset))
                traces.addLine(to: CGPoint(x: chip.minX - 12 - CGFloat(index % 2) * 5, y: center.y + offset))
                traces.addLine(to: CGPoint(x: 12 + CGFloat(index % 2) * 5, y: center.y + offset * 2))
                traces.move(to: CGPoint(x: chip.maxX, y: center.y + offset))
                traces.addLine(to: CGPoint(x: chip.maxX + 12 + CGFloat(index % 2) * 5, y: center.y + offset))
                traces.addLine(to: CGPoint(x: size.width - 8, y: center.y + offset * 2))
                context.stroke(traces, with: .color(StudioStyle.accent.opacity(0.4)), lineWidth: 1)
            }
            context.fill(Path(roundedRect: chip, cornerRadius: 9), with: .color(StudioStyle.raised))
            context.stroke(Path(roundedRect: chip, cornerRadius: 9), with: .color(StudioStyle.accent.opacity(0.8)), lineWidth: 1)
            for index in 0..<7 {
                let x = center.x + CGFloat(index - 3) * 4
                let height = CGFloat([7, 13, 20, 27, 20, 13, 7][index])
                var bar = Path()
                bar.move(to: CGPoint(x: x, y: center.y - height / 2))
                bar.addLine(to: CGPoint(x: x, y: center.y + height / 2))
                context.stroke(bar, with: .color(StudioStyle.accent), style: StrokeStyle(lineWidth: 2, lineCap: .round))
            }
        }
    }
}
