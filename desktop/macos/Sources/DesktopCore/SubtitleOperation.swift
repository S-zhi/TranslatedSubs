public enum SubtitleOperation: Equatable {
    case saving, submitting, accepted

    public static func current(status: String, step: String?) -> Self? {
        guard status == "BURNING", let step else { return nil }
        if step.hasPrefix("reburn:") { return .accepted }
        if step.hasPrefix("subtitle_edit:") { return .saving }
        return nil
    }

    public var title: String {
        self == .saving ? "正在保存字幕" : "正在重新烧录"
    }

    public func progressText(_ progress: Int) -> String {
        self == .accepted && progress > 0 ? "\(min(progress, 99))%" : "进行中"
    }

    public static func canSubmit(status: String, hasSubtitles: Bool, pending: Self?) -> Bool {
        hasSubtitles && pending == nil && ["SUCCESS", "FAILED", "CANCELLED"].contains(status)
    }
}

public struct ReburnStatus: Decodable, Equatable {
    public let state: String?
    public let error: String?
    public let finishedAt: String?
    public let dubbedAffected: Bool?

    public var retryable: Bool { state == "failed" || state == "interrupted" }

    public var message: String? {
        if retryable {
            let reason = error ?? (state == "interrupted" ? "重新烧录已中断。" : "重新烧录失败。")
            return "字幕已保存，视频未更新。\(reason) 如有旧成片，预览和导出仍使用旧字幕。"
        }
        if state == "succeeded" {
            return "上次重新烧录已完成。" + (dubbedAffected == true ? "配音视频未随本次操作更新。" : "")
        }
        return nil
    }
}
