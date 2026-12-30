import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ComposerView: View {
    @ObservedObject var store: StudioStore
    @State private var isDropTargeted = false
    @State private var isActionHovered = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        GeometryReader { viewport in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    mediaStage
                        .frame(height: min(405, max(272, 272 + (viewport.size.height - 570) * 0.68)))
                    linkEntry
                    if store.file == nil, !store.link.isEmpty { DownloadProbeView(store: store) }
                    outputSettings
                    Picker("字幕样式", selection: $store.subtitlePreset) {
                        let label = store.subtitleStyles?.defaultLabel ?? ""
                        Text(label.isEmpty ? "我的默认样式" : "我的默认样式 · " + label).tag("")
                        if let catalog = store.subtitleStyles {
                            ForEach(catalog.templates, id: \.preset) { item in
                                Text(item.label).tag(item.preset)
                            }
                        }
                    }
                    .disabled(store.isSubmitting)
                    actionBar
                }
                .frame(maxWidth: 1080, alignment: .leading)
                .padding(.horizontal, 34)
                .padding(.vertical, 26)
                .frame(maxWidth: .infinity)
            }
        }
        .background(StudioStyle.base)
    }

    private var mediaStage: some View {
        GeometryReader { geometry in
            ZStack(alignment: .bottomLeading) {
                Group {
                    if let file = store.file {
                        MovieStill(url: file)
                    } else {
                        StudioArtwork()
                    }
                }
                .frame(width: geometry.size.width, height: geometry.size.height)
                .clipped()

                LinearGradient(
                    stops: [
                        .init(color: .black.opacity(0.58), location: 0),
                        .init(color: .black.opacity(0.40), location: 0.30),
                        .init(color: .black.opacity(0.10), location: 0.74),
                        .init(color: .clear, location: 1)
                    ],
                    startPoint: .leading, endPoint: .trailing
                )
                LinearGradient(
                    colors: [.clear, .black.opacity(0.35)],
                    startPoint: .center, endPoint: .bottom
                )

                VStack(alignment: .leading, spacing: 9) {
                    Text(store.file == nil ? "制作双语字幕" : "已选择视频")
                        .font(.system(size: 36, weight: .semibold))
                        .tracking(-0.7)
                        .foregroundStyle(.white)
                    Text(store.file?.lastPathComponent ?? "选择视频，生成英语与简体中文双语硬字幕。")
                        .font(.system(size: 14))
                        .foregroundStyle(.white.opacity(0.82))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    HStack(spacing: 13) {
                        Button {
                            store.openFile()
                        } label: {
                            Label(store.file == nil ? "选择视频" : "替换视频", systemImage: "plus")
                                .font(.system(size: 15, weight: .semibold))
                                .foregroundStyle(.black)
                                .padding(.horizontal, 20)
                                .padding(.vertical, 11)
                                .background(.white, in: Capsule())
                        }
                        .buttonStyle(.plain)
                        if store.file != nil {
                            Button("移除") { store.clearFile() }
                                .buttonStyle(StudioQuietButtonStyle())
                                .accessibilityLabel("移除视频")
                        } else {
                            Text("或拖入视频文件")
                                .font(.system(size: 12, weight: .medium))
                                .foregroundStyle(.white.opacity(0.72))
                        }
                    }
                    .padding(.top, 7)
                }
                .padding(26)
            }
            .foregroundStyle(.white)
            .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .strokeBorder(isDropTargeted ? StudioStyle.accent : .white.opacity(0.13),
                                  lineWidth: isDropTargeted ? 2 : 1)
                    .allowsHitTesting(false)
            }
            .contentShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
            .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                guard let provider = providers.first, provider.canLoadObject(ofClass: NSURL.self) else {
                    return false
                }
                _ = provider.loadObject(ofClass: NSURL.self) { object, _ in
                    guard let url = object as? URL, url.isFileURL else { return }
                    DispatchQueue.main.async {
                        store.link = ""
                        store.selectFile(url)
                    }
                }
                return true
            }
        }
    }

    private var linkEntry: some View {
        HStack(spacing: 12) {
            Image(systemName: "link")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(StudioStyle.muted)
            TextField("", text: $store.link, prompt: Text("或粘贴视频链接")
                .font(.system(size: 14))
                .foregroundColor(StudioStyle.muted))
                .font(.system(size: 14))
                .textFieldStyle(.plain)
                .onChange(of: store.link) { _, value in
                    if !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        store.clearFile()
                    }
                }
            if !store.link.isEmpty {
                Button {
                    store.link = ""
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .foregroundStyle(StudioStyle.muted)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("清除链接")
            }
            Button("粘贴") {
                if let value = NSPasteboard.general.string(forType: .string) {
                    store.link = value.trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
            .buttonStyle(StudioQuietButtonStyle())
        }
        .padding(.horizontal, 15)
        .padding(.vertical, 8)
        .studioPanel(radius: 15)
    }

    private var outputSettings: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("输出方式")
                .font(StudioStyle.heading)
            HStack(spacing: 15) {
                Image(systemName: "waveform")
                    .font(.system(size: 23, weight: .medium))
                    .foregroundStyle(StudioStyle.accent)
                    .frame(width: 44, height: 44)
                    .background(StudioStyle.accent.opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text("英语")
                        .font(.system(size: 15, weight: .semibold))
                    Text("转写")
                        .font(.system(size: 12))
                        .foregroundStyle(.white.opacity(0.76))
                }
                Image(systemName: "arrow.right")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(StudioStyle.muted)
                    .padding(.horizontal, 3)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text("简体中文")
                        .font(.system(size: 15, weight: .semibold))
                    Text("翻译")
                        .font(.system(size: 12))
                        .foregroundStyle(.white.opacity(0.76))
                }
                Spacer(minLength: 8)
                Text("双语硬字幕")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(StudioStyle.muted)
            }
            .padding(16)
            .studioPanel(radius: 16)
            .accessibilityElement(children: .combine)
        }
    }

    private var actionBar: some View {
        HStack(spacing: 12) {
            Button {
                store.section = .models
            } label: {
                HStack(spacing: 7) {
                    Circle()
                        .fill(store.status?.models.ready == true ? StudioStyle.positive : StudioStyle.accent)
                        .frame(width: 7, height: 7)
                    Text(store.status?.models.ready == true ? "本地模型已就绪" : "查看模型准备状态")
                        .font(.system(size: 12, weight: .medium))
                    Image(systemName: "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                }
                .foregroundStyle(StudioStyle.muted)
            }
            .buttonStyle(.plain)
            Spacer()
            Button {
                store.submit()
            } label: {
                HStack(spacing: 7) {
                    if store.isSubmitting {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "play.fill")
                    }
                    Text(store.isSubmitting ? "正在创建" : "开始处理")
                }
            }
            .buttonStyle(StudioPrimaryButtonStyle())
            .scaleEffect(isActionHovered && store.canSubmit && !reduceMotion ? 1.025 : 1)
            .brightness(isActionHovered && store.canSubmit ? 0.035 : 0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: isActionHovered)
            .onHover { isActionHovered = $0 }
            .disabled(!store.canSubmit)
        }
    }
}
