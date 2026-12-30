import DesktopCore
import Foundation

struct StudioTask: Decodable, Identifiable, Equatable {
    let id: String
    let title: String?
    let url: String
    let sourceType: String
    let status: String
    let progress: Int
    let currentStep: String?
    let error: String?
    let errorCode: String?
    let downloadSettings: String?
    let canResumeDownload: Bool?
    let proxyFromInstance: Bool?
    let createdAt: Int
    let updatedAt: Int
    let resourceStatus: String
    let mode: String
    let burn: String
    let needSubtitle: Bool
    let subtitleStyle: String?
    let subtitleStyleLabel: String?
    let subtitleStyleRevision: Int?
    let renderedStyleRevision: Int?

    var styleSummary: String {
        let name = subtitleStyleLabel ?? subtitleStyle ?? "跟随任务设置"
        return "字幕样式 · " + name
    }

    var displayTitle: String {
        if let title, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return title }
        return URL(fileURLWithPath: url).lastPathComponent.isEmpty ? url : URL(fileURLWithPath: url).lastPathComponent
    }

    var isActive: Bool { !["SUCCESS", "FAILED", "CANCELLED"].contains(status) }
    var isComplete: Bool { status == "SUCCESS" }
    var isAvailable: Bool { isComplete && resourceStatus == "AVAILABLE" }
    var createdDate: Date { Date(timeIntervalSince1970: Double(createdAt) / 1000) }
    var canRetry: Bool { ["FAILED", "CANCELLED"].contains(status) }
    var subtitleOperation: SubtitleOperation? {
        SubtitleOperation.current(status: status, step: currentStep)
    }
    var canCancel: Bool { isActive && subtitleOperation == nil }
    var statusText: String {
        if let subtitleOperation { return subtitleOperation.title }
        switch status {
        case "PENDING": return "等待中"
        case "DOWNLOADING": return "下载中"
        case "EXTRACTING": return "提取音频"
        case "TRANSCRIBING": return "转写中"
        case "TRANSLATING": return "翻译中"
        case "BURNING": return "压制字幕"
        case "SYNTHESIZING", "DUBBING": return "配音中"
        case "SUCCESS": return "已完成"
        case "FAILED": return "失败"
        case "CANCELLED": return "已取消"
        default: return status
        }
    }
}

struct StudioStatus: Decodable {
    let version: String
    let ready: Bool
    let activeTasks: Int
    let models: StudioPreparation

    enum CodingKeys: String, CodingKey {
        case version, ready, models
        case activeTasks = "active_tasks"
    }
}

struct StudioPreparation: Decodable {
    let state: String
    let ready: Bool
    let error: String?
    let models: [StudioModel]
}

struct StudioModel: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
    let status: String
    let phase: String
    private let rawDownloadedBytes: Int64?
    var downloadedBytes: Int64 { rawDownloadedBytes ?? 0 }
    let totalBytes: Int64?
    let error: String?
    let revision: String?

    enum CodingKeys: String, CodingKey {
        case id, name, status, phase, error, revision
        case rawDownloadedBytes = "downloaded_bytes"
        case totalBytes = "total_bytes"
    }
}

struct StudioUpdate: Decodable {
    let state: String
    let currentVersion: String
    let version: String?
    let releaseNotes: String?
    let downloadURL: URL?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case state, error
        case currentVersion = "current_version"
        case version = "latest_version"
        case releaseNotes = "release_notes"
        case downloadURL = "download_url"
    }
}

enum StudioInput {
    case file(URL)
    case link(String)
}
