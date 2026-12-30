import DesktopCore
import SwiftUI

struct TaskListView: View {
    @ObservedObject var store: StudioStore
    @State private var search = ""

    private var title: String {
        switch store.section {
        case .active: return "处理中"
        case .completed: return "已完成"
        case .failed: return "失败或取消"
        default: return "全部任务"
        }
    }

    private var filtered: [StudioTask] {
        store.tasks.filter { task in
            let matchesSection: Bool
            switch store.section {
            case .active: matchesSection = task.isActive
            case .completed: matchesSection = task.isComplete
            case .failed: matchesSection = !task.isActive && !task.isComplete
            default: matchesSection = true
            }
            let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
            return matchesSection && (query.isEmpty || task.displayTitle.localizedCaseInsensitiveContains(query)
                || task.url.localizedCaseInsensitiveContains(query))
        }
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    HStack(alignment: .lastTextBaseline, spacing: 12) {
                        Text(title)
                            .font(StudioStyle.display)
                            .foregroundStyle(.white)
                        Text("\(filtered.count) 项")
                            .font(.system(size: 14, weight: .medium).monospacedDigit())
                            .foregroundStyle(StudioStyle.muted)
                        Spacer()
                    }
                    .accessibilityAddTraits(.isHeader)

                    if filtered.isEmpty {
                        TaskShelfEmpty(searching: !search.isEmpty, clear: { search = "" },
                                       create: { store.newTask() })
                            .frame(maxWidth: .infinity)
                            .padding(.top, 48)
                    } else {
                        LazyVStack(spacing: 7) {
                            ForEach(filtered) { task in
                                Button {
                                    store.section = .detail(task.id)
                                } label: {
                                    StudioTaskRow(task: task, pending: store.subtitleOperations[task.id])
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                }
                .frame(maxWidth: 1080, alignment: .leading)
                .padding(.horizontal, geometry.size.width < 760 ? 26 : 36)
                .padding(.vertical, 26)
                .frame(maxWidth: .infinity)
            }
        }
        .searchable(text: $search, placement: .toolbar, prompt: "搜索任务")
        .onChange(of: store.section) { _, _ in search = "" }
    }
}

private struct TaskShelfEmpty: View {
    let searching: Bool
    let clear: () -> Void
    let create: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: searching ? "magnifyingglass" : "rectangle.stack")
                .font(.system(size: 32, weight: .light))
                .foregroundStyle(StudioStyle.accent)
                .frame(width: 76, height: 76)
                .studioPanel(radius: 22)
                .accessibilityHidden(true)
            Text(searching ? "没有匹配的任务" : "暂无任务")
                .font(StudioStyle.heading)
                .foregroundStyle(.white)
            Text(searching ? "试试其他关键词。" : "提交任务后，可在这里查看处理进度和结果。")
                .font(.system(size: 14))
                .foregroundStyle(StudioStyle.muted)
            if searching {
                Button("清除搜索", action: clear)
                    .buttonStyle(StudioQuietButtonStyle())
            } else {
                Button("新建任务", action: create)
                    .buttonStyle(StudioPrimaryButtonStyle())
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 30)
    }
}

private struct StudioTaskRow: View {
    let task: StudioTask
    let pending: SubtitleOperation?
    private var operation: SubtitleOperation? { task.subtitleOperation ?? pending }
    @State private var hovering = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var tint: Color {
        if task.isActive { return StudioStyle.accent }
        if task.isComplete { return StudioStyle.positive }
        return StudioStyle.muted
    }

    var body: some View {
        HStack(spacing: 17) {
            TaskPoster(id: task.id) {
                TaskCover(id: task.id)
            }
                .frame(width: 112, height: 68)
                .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                Text(task.displayTitle)
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                HStack(spacing: 7) {
                    Circle()
                        .fill(tint)
                        .frame(width: 6, height: 6)
                        .accessibilityHidden(true)
                    Text(operation?.title ?? task.statusText)
                        .foregroundStyle(tint)
                    Text("·")
                        .foregroundStyle(StudioStyle.muted)
                    Text(task.createdDate, format: .dateTime.year().month().day().hour().minute())
                        .foregroundStyle(StudioStyle.muted)
                }
                .font(.system(size: 12, weight: .medium))
                .lineLimit(1)
                if let operation {
                    Text(operation.progressText(task.isActive ? task.progress : 0))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(StudioStyle.muted)
                } else if task.isActive {
                    HStack(spacing: 8) {
                        ProgressView(value: Double(min(max(task.progress, 0), 100)), total: 100)
                            .tint(StudioStyle.accent)
                            .frame(maxWidth: 220)
                        Text("\(min(max(task.progress, 0), 100))%")
                            .font(.system(size: 11, weight: .medium).monospacedDigit())
                            .foregroundStyle(StudioStyle.muted)
                    }
                }
            }
            Spacer(minLength: 8)
            Image(systemName: "chevron.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(hovering ? Color.white : StudioStyle.muted)
                .accessibilityHidden(true)
        }
        .padding(12)
        .background(hovering ? StudioStyle.raised : StudioStyle.surface,
                    in: RoundedRectangle(cornerRadius: 17, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 17, style: .continuous)
                .strokeBorder(hovering ? Color.white.opacity(0.20) : StudioStyle.line, lineWidth: 1)
        }
        .contentShape(RoundedRectangle(cornerRadius: 17, style: .continuous))
        .onHover { hovering = $0 }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: hovering)
        .accessibilityElement(children: .combine)
    }
}

private struct TaskCover: View {
    let id: String

    private var seed: UInt64 {
        id.utf8.reduce(UInt64(14695981039346656037)) { ($0 ^ UInt64($1)) &* 1099511628211 }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 11, style: .continuous)
        let warm = seed % 2 == 0
        ZStack {
            LinearGradient(colors: [
                warm ? Color(red: 0.68, green: 0.28, blue: 0.30) : Color(red: 0.37, green: 0.37, blue: 0.43),
                warm ? Color(red: 0.20, green: 0.13, blue: 0.20) : Color(red: 0.20, green: 0.16, blue: 0.20)
            ], startPoint: .topLeading, endPoint: .bottomTrailing)
            Canvas { context, size in
                for index in 0..<17 {
                    let value = (seed >> UInt64(index * 3)) & 7
                    let height = size.height * (0.12 + Double(value) * 0.065)
                    let x = size.width * (0.12 + Double(index) * 0.047)
                    let rect = CGRect(x: x, y: (size.height - height) / 2, width: 1.6, height: height)
                    context.fill(Path(roundedRect: rect, cornerRadius: 0.8),
                                 with: .color(.white.opacity(0.68)))
                }
            }
        }
        .clipShape(shape)
        .overlay { shape.strokeBorder(Color.white.opacity(0.12), lineWidth: 1) }
    }
}
