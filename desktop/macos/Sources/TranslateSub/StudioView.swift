import SwiftUI

struct StudioView: View {
    @ObservedObject var store: StudioStore
    @State private var returnSection: StudioSection = .all

    private let library: [(StudioSection, String, String)] = [
        (.all, "全部任务", "tray.full"),
        (.active, "处理中", "clock"),
        (.completed, "已完成", "checkmark.circle"),
        (.failed, "失败或取消", "exclamationmark.circle")
    ]

    private var sidebarSelection: Binding<StudioSection?> {
        Binding(
            get: {
                if case .detail = store.section { return returnSection }
                return store.section
            },
            set: { section in
                guard let section else { return }
                store.section = section
            }
        )
    }

    var body: some View {
        NavigationSplitView {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 3) {
                    studioSidebarItem(.create, title: "新建任务", icon: "plus.square")
                    studioSidebarHeading("任务库").padding(.top, 18)
                    ForEach(library, id: \.0) { item in
                        studioSidebarItem(item.0, title: item.1, icon: item.2)
                    }
                    studioSidebarHeading("设置").padding(.top, 18)
                    studioSidebarItem(.download, title: "下载与网络", icon: "network")
                    studioSidebarItem(.models, title: "本地模型与更新", icon: "cpu")
                }
                .padding(.horizontal, 11)
                .padding(.vertical, 5)
            }
            .navigationSplitViewColumnWidth(min: 205, ideal: 222, max: 260)
            .safeAreaInset(edge: .top, spacing: 0) {
                HStack(spacing: 11) {
                    StudioMark(size: 35)
                    Text("TranslateSub")
                        .font(.system(size: 18, weight: .bold))
                        .tracking(-0.6)
                        .foregroundStyle(.white)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 19)
                .padding(.top, 13)
                .padding(.bottom, 15)
                .accessibilityElement(children: .combine)
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                HStack(spacing: 10) {
                    ZStack {
                        Circle().fill(StudioStyle.raised).frame(width: 30, height: 30)
                        Image(systemName: "waveform")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(StudioStyle.muted)
                    }
                    VStack(alignment: .leading, spacing: 3) {
                        Text("本地引擎")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(.white)
                        HStack(spacing: 5) {
                            Circle()
                                .fill(store.connectionError != nil ? StudioStyle.accent :
                                      (store.status?.ready == true ? StudioStyle.positive : StudioStyle.muted))
                                .frame(width: 6, height: 6)
                            Text(studioEngineState)
                                .font(.system(size: 11))
                                .foregroundStyle(StudioStyle.muted)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 15)
                .background(StudioStyle.base)
                .overlay(alignment: .top) { StudioStyle.line.frame(height: 1) }
            }
            .background(StudioStyle.base)

        } detail: {
            Group {
                if let error = store.connectionError {
                    ContentUnavailableView {
                        Label("本地引擎连接失败", systemImage: "exclamationmark.triangle")
                    } description: {
                        Text(error)
                    }
                } else if store.client == nil {
                    VStack(spacing: 12) {
                        ProgressView().controlSize(.large)
                        Text("正在连接本地引擎…").foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    switch store.section {
                    case .create:
                        ComposerView(store: store)
                    case .all, .active, .completed, .failed:
                        TaskListView(store: store)
                    case .download:
                        if let client = store.client { DownloadSettingsView(client: client) }
                    case .models:
                        ModelsView(store: store)
                    case .detail(let id):
                        if let task = store.tasks.first(where: { $0.id == id }) {
                            TaskDetailView(store: store, task: task)
                        } else {
                            ContentUnavailableView("任务不存在", systemImage: "tray")
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(StudioStyle.base)

        }
        .toolbar {
            ToolbarItemGroup(placement: .navigation) {
                if case .detail = store.section {
                    Button {
                        store.section = returnSection
                    } label: {
                        Label("返回任务列表", systemImage: "chevron.left")
                    }
                    .help("返回任务列表")
                }
            }
            ToolbarItemGroup(placement: .primaryAction) {
                Button {
                    store.refresh()
                } label: {
                    Label("刷新", systemImage: "arrow.clockwise")
                }
                .help("刷新任务与引擎状态")
                .disabled(store.client == nil)
                Button {
                    store.newTask()
                } label: {
                    Label("新建任务", systemImage: "plus")
                }
                .help("新建任务")
            }
        }
        .navigationTitle("")
        .preferredColorScheme(.dark)
        .tint(StudioStyle.accent)
        .background(StudioStyle.base)
        .onChange(of: store.section) { old, new in
            if case .detail = new {
                switch old {
                case .all, .active, .completed, .failed: returnSection = old
                default: returnSection = .all
                }
            }
        }
        .alert("操作失败", isPresented: Binding(
            get: { store.errorMessage != nil },
            set: { if !$0 { store.errorMessage = nil } }
        )) {
            Button("好", role: .cancel) { store.errorMessage = nil }
        } message: {
            Text(store.errorMessage ?? "")
        }
    }


}

private extension StudioView {
    func studioSidebarHeading(_ title: String) -> some View {
        Text(title)
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(StudioStyle.muted)
            .textCase(nil)
    }

    func studioSidebarItem(_ section: StudioSection, title: String, icon: String) -> some View {
        let selected = sidebarSelection.wrappedValue == section
        let count = studioTaskCount(section)
        return Button {
            sidebarSelection.wrappedValue = section
        } label: {
            HStack(spacing: 10) {
                Image(systemName: icon)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(selected ? StudioStyle.accent : StudioStyle.muted)
                    .frame(width: 20)
                    .accessibilityHidden(true)
                Text(title)
                    .font(.system(size: 13, weight: selected ? .semibold : .medium))
                    .foregroundStyle(selected ? .white : StudioStyle.muted)
                Spacer(minLength: 0)
                if count > 0 {
                    Text("\(count)")
                        .font(.system(size: 11, weight: .medium, design: .rounded).monospacedDigit())
                        .foregroundStyle(selected ? .white : StudioStyle.muted)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(StudioSidebarButtonStyle(selected: selected))
        .accessibilityLabel(title)
        .accessibilityValue(count > 0 ? "\(count)" : "")
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }

    var studioEngineState: String {
        if store.connectionError != nil { return "连接失败" }
        guard let status = store.status else { return "连接中" }
        return status.ready ? "已就绪" : "准备中"
    }

    func studioTaskCount(_ section: StudioSection) -> Int {
        switch section {
        case .all: return store.tasks.count
        case .active: return store.tasks.filter { $0.isActive }.count
        case .completed: return store.tasks.filter { $0.isComplete }.count
        case .failed: return store.tasks.filter { $0.canRetry }.count
        default: return 0
        }
    }
}

private struct StudioSidebarButtonStyle: ButtonStyle {
    let selected: Bool
    @State private var hovering = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.isFocused) private var focused

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 9, style: .continuous)
        configuration.label
            .background {
                shape.fill(selected ? StudioStyle.accent.opacity(0.16) :
                           Color.white.opacity(hovering || focused ? 0.07 : 0))
                if selected || focused {
                    shape.strokeBorder(.white.opacity(focused ? 0.28 : 0.09), lineWidth: 1)
                }
            }
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
            .opacity(configuration.isPressed ? 0.8 : 1)
            .onHover { hovering = $0 }
            .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: hovering)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
    }
}
