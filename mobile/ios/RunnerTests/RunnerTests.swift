import CoreMedia
import Testing
@testable import Runner

struct RunnerTests {
  private func interval(_ start: Int64, _ length: Int64) -> CMTimeRange {
    CMTimeRange(start: CMTime(value: start, timescale: 10),
                duration: CMTime(value: length, timescale: 10))
  }

  @Test func pauseAndCorrections() {
    var transcript = SpeechTranscript()
    transcript.update(interval(0, 10), text: "检查代码。", final: true)
    transcript.update(interval(30, 5), text: "优化解", final: false)
    #expect(!transcript.settled)
    transcript.update(interval(30, 14), text: "优化界面。", final: true)
    transcript.update(interval(30, 14), text: "迟到的结果", final: false)
    #expect(transcript.text == "检查代码。优化界面。")
    #expect(transcript.settled)
  }

  @Test func repeatedWordsInAdjacentRanges() {
    var transcript = SpeechTranscript()
    transcript.update(interval(0, 20), text: "好的好的", final: false)
    transcript.update(interval(0, 10), text: "好的", final: true)
    transcript.update(interval(10, 10), text: "好的", final: true)
    #expect(transcript.text == "好的好的")
    #expect(transcript.settled)
  }
}
