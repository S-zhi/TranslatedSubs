import Foundation

public struct SubtitleStyleV1: Codable, Equatable, Sendable {
    public struct Color: Codable, Equatable, Sendable {
        public let rgb: String
        public let opacity: Int
    }
    public struct Outline: Codable, Equatable, Sendable {
        public let rgb: String
        public let opacity: Int
        public let width720: Double
    }
    public struct Role: Codable, Equatable, Sendable {
        public let size720: Int
        public let text: Color
        public let outline: Outline
    }
    public struct Box: Codable, Equatable, Sendable {
        public let enabled: Bool
        public let rgb: String
        public let opacity: Int
    }
    public enum Order: String, Codable, Sendable {
        case translationTop = "translation_top"
        case originalTop = "original_top"
    }
    public let version: Int
    public let basePreset: String
    public let fontId: String
    public let primary: Role
    public let secondary: Role
    public let box: Box
    public let bottomPercent: Double
    public let order: Order
}

public struct SubtitleStyleCatalog: Decodable, Sendable {
    public struct Template: Decodable, Sendable {
        public let preset: String
        public let label: String
        public let style: SubtitleStyleV1
    }
    public struct Font: Decodable, Sendable {
        public let id: String
        public let name: String
    }
    public struct Selection: Codable, Sendable {
        public let kind: String
        public let preset: String?
        public let style: SubtitleStyleV1?
    }
    public let templates: [Template]
    public let fonts: [Font]
    public let defaultSelection: Selection
    public let fallbackFontId: String?
    public let revision: Int

    public var defaultLabel: String {
        if let style = defaultSelection.style {
            let font = fonts.first { $0.id == style.fontId }?.name ?? style.fontId
            return "\(font) · \(style.primary.size720) px"
        }
        return templates.first { $0.preset == defaultSelection.preset }?.label ?? ""
    }

    public static func creationFields(_ preset: String) -> [String: String] {
        preset.isEmpty ? [:] : ["subtitleStyle": preset]
    }

    public static func reburnBody(revision: Int?) throws -> Data {
        var fields: [String: Any] = ["background": true]
        if let revision { fields["expectedStyleRevision"] = revision }
        return try JSONSerialization.data(withJSONObject: fields)
    }
}
