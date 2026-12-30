import Foundation

public enum CookieMode: String, Codable, CaseIterable {
    case off, whenNeeded = "when_needed", always
}

public struct CookieSummary: Codable {
    public struct Site: Codable {
        public let domain: String
        public let count: Int
    }
    public let domains: [Site]
    public let totalCount: Int
}

public struct DownloadSettings: Codable {
    public struct Cookies: Codable {
        public let configured: Bool
        public let mode: CookieMode
        public let enabled: Bool
        public let source: String?
        public let browser: String?
        public let updatedAt: Int?
        public let domains: [CookieSummary.Site]
        public let totalCount: Int
        public let readable: Bool
    }
    public struct Proxy: Codable {
        public let configured: Bool
        public let value: String?
    }
    public struct Browser: Codable {
        public let supported: [String]
        public let available: Bool
        public let unavailableReason: String?
    }
    public let cookies: Cookies
    public let proxy: Proxy
    public let browserCookies: Browser
}

public enum DownloadRetry: String, Codable {
    case latest, original

    public func requestBody() throws -> Data {
        try JSONEncoder().encode(["downloadSettings": self])
    }
}
