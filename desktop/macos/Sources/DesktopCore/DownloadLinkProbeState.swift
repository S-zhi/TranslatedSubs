import Foundation

public struct DownloadLinkProbeState {
    public struct Request {
        fileprivate let token = UUID()
        public let url: String
    }

    private var activeToken: UUID?

    public init() {}

    public var checking: Bool { activeToken != nil }

    public func canStart(_ link: String) -> Bool {
        !checking && !trimmed(link).isEmpty
    }

    public mutating func start(_ link: String) -> Request? {
        let url = trimmed(link)
        guard !checking, !url.isEmpty else { return nil }
        let request = Request(url: url)
        activeToken = request.token
        return request
    }

    public mutating func finish(_ request: Request, currentLink: String) -> Bool {
        guard activeToken == request.token, request.url == trimmed(currentLink) else { return false }
        activeToken = nil
        return true
    }

    public mutating func invalidate() {
        activeToken = nil
    }

    private func trimmed(_ link: String) -> String {
        link.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
