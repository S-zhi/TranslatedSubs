import Foundation
import Testing
@testable import DesktopCore

struct SubtitleOperationTests {
    @Test func operationTextAndProgress() {
        let burn = SubtitleOperation.current(status: "BURNING", step: "reburn:123")
        #expect(burn?.title == "正在重新烧录")
        #expect(burn?.progressText(0) == "进行中")
        #expect(burn?.progressText(45) == "45%")
        let save = SubtitleOperation.current(status: "BURNING", step: "subtitle_edit:123")
        #expect(save?.title == "正在保存字幕")
        #expect(save?.progressText(0) == "进行中")
        #expect(SubtitleOperation.current(status: "BURNING", step: "BURNING") == nil)
    }

    @Test func editAndReburnAvailability() {
        #expect(!SubtitleOperation.canSubmit(status: "BURNING", hasSubtitles: true, pending: nil))
        #expect(!SubtitleOperation.canSubmit(status: "SUCCESS", hasSubtitles: true, pending: .saving))
        #expect(!SubtitleOperation.canSubmit(status: "SUCCESS", hasSubtitles: false, pending: nil))
        #expect(SubtitleOperation.canSubmit(status: "SUCCESS", hasSubtitles: true, pending: nil))
    }

    @Test func resultMessages() throws {
        for state in ["failed", "interrupted"] {
            let data = Data(#"{"state":"\#(state)","error":"测试原因"}"#.utf8)
            let result = try JSONDecoder().decode(ReburnStatus.self, from: data)
            #expect(result.retryable)
            #expect(result.message?.contains("字幕已保存，视频未更新") == true)
            #expect(result.message?.contains("测试原因") == true)
        }
        let data = Data(#"{"state":"succeeded","dubbedAffected":true}"#.utf8)
        let result = try JSONDecoder().decode(ReburnStatus.self, from: data)
        #expect(!result.retryable)
        #expect(result.message?.contains("配音视频未随本次操作更新") == true)
    }
}
