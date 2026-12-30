import Foundation
import XCTest
import DesktopCore

final class DownloadSettingsTests: XCTestCase {
    func testMetadataOnly() throws {
        let json = """
        {"cookies":{"configured":true,"mode":"when_needed","enabled":true,"source":"file",
          "domains":[{"domain":"example.test","count":1}],"totalCount":1,"readable":true,
          "value":"TS_COOKIE_SENTINEL_MAC","path":"/private/cookies.txt"},
         "proxy":{"configured":false},"browserCookies":{"supported":["safari"],"available":true}}
        """
        let settings = try JSONDecoder().decode(DownloadSettings.self, from: Data(json.utf8))
        XCTAssertEqual(settings.cookies.mode, .whenNeeded)
        XCTAssertEqual(settings.cookies.domains.first?.domain, "example.test")
        let encoded = String(decoding: try JSONEncoder().encode(settings), as: UTF8.self)
        XCTAssertFalse(encoded.contains("TS_COOKIE_SENTINEL_MAC"))
        XCTAssertFalse(encoded.contains("/private/"))
    }

    func testRetryBody() throws {
        for mode in [DownloadRetry.latest, .original] {
            let body = try JSONDecoder().decode([String: String].self, from: mode.requestBody())
            XCTAssertEqual(body, ["downloadSettings": mode.rawValue])
        }
    }
}
