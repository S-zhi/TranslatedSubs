import Foundation
import Testing
@testable import DesktopCore

struct SubtitleStyleTests {
    @Test func sharedGoldenStyles() throws {
        var root = URL(fileURLWithPath: #filePath)
        for _ in 0..<5 { root.deleteLastPathComponent() }
        let data = try Data(contentsOf: root.appendingPathComponent("tests/fixtures/subtitle-styles-v1.json"))
        let styles = try JSONDecoder().decode([SubtitleStyleV1].self, from: data)
        let original = try JSONSerialization.jsonObject(with: data) as? NSArray
        let encoded = try JSONEncoder().encode(styles)
        let result = try JSONSerialization.jsonObject(with: encoded) as? NSArray
        #expect(original == result)
        #expect(styles.count == 4)
        #expect(styles.last?.order == .originalTop)
    }

    @Test func creationAndReburnRequests() throws {
        #expect(SubtitleStyleCatalog.creationFields("").isEmpty)
        for name in ["classic_bilingual", "dark_box", "mobile_large"] {
            #expect(SubtitleStyleCatalog.creationFields(name) == ["subtitleStyle": name])
        }
        for revision in [nil, 3] as [Int?] {
            let data = try SubtitleStyleCatalog.reburnBody(revision: revision)
            let body = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            #expect(body?["subtitleStyle"] == nil)
            #expect(body?["background"] as? Bool == true)
            #expect(body?["expectedStyleRevision"] as? Int == revision)
        }
    }
}
