import XCTest
import DesktopCore

final class DownloadLinkProbeStateTests: XCTestCase {
    func testBlankLinksCannotStart() {
        var state = DownloadLinkProbeState()
        for link in ["", "  ", "\t \r\n"] {
            XCTAssertFalse(state.canStart(link))
            XCTAssertNil(state.start(link))
            XCTAssertFalse(state.checking)
        }
    }

    func testTrimmedLinkAndSingleActiveRequest() throws {
        var state = DownloadLinkProbeState()
        let link = "https://example.test/a"
        XCTAssertTrue(state.canStart(link))
        let request = try XCTUnwrap(state.start(" \t\(link)\n"))
        XCTAssertEqual(request.url, link)
        XCTAssertTrue(state.checking)
        XCTAssertFalse(state.canStart(link))
        XCTAssertNil(state.start(link))
        XCTAssertTrue(state.finish(request, currentLink: "\(link) "))
        XCTAssertFalse(state.checking)
        XCTAssertFalse(state.finish(request, currentLink: link))
    }

    func testChangedLinkRejectsCompletionBeforeInvalidation() throws {
        var state = DownloadLinkProbeState()
        let request = try XCTUnwrap(state.start("A"))
        XCTAssertFalse(state.finish(request, currentLink: "B"))
        XCTAssertTrue(state.checking)
        state.invalidate()
        XCTAssertFalse(state.checking)
        XCTAssertTrue(state.canStart("B"))
        XCTAssertFalse(state.finish(request, currentLink: "A"))
    }

    func testReturningToSameLinkRejectsOldRequest() throws {
        var state = DownloadLinkProbeState()
        let first = try XCTUnwrap(state.start("A"))
        state.invalidate()
        let second = try XCTUnwrap(state.start("B"))
        state.invalidate()
        let latest = try XCTUnwrap(state.start("A"))
        XCTAssertFalse(state.finish(first, currentLink: "A"))
        XCTAssertFalse(state.finish(second, currentLink: "A"))
        XCTAssertTrue(state.checking)
        XCTAssertTrue(state.finish(latest, currentLink: "A"))
        XCTAssertFalse(state.checking)
    }
}
