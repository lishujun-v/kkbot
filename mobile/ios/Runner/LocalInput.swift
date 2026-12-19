import AVFoundation
import Flutter
import Speech
import UIKit
import Vision

final class LocalInput: NSObject, FlutterPlugin, AVSpeechSynthesizerDelegate {
  private let channel: FlutterMethodChannel
  private var speech: Dictation?
  private let voice = AVSpeechSynthesizer()

  static func register(with registrar: FlutterPluginRegistrar) {
    let channel = FlutterMethodChannel(name: "kkbot/local_input", binaryMessenger: registrar.messenger())
    let plugin = LocalInput(channel)
    registrar.addMethodCallDelegate(plugin, channel: channel)
    NotificationCenter.default.addObserver(
      plugin, selector: #selector(background), name: UIScene.didEnterBackgroundNotification,
      object: nil
    )
  }

  private var reading: AVSpeechUtterance?
  private var completion: FlutterResult?

  init(_ channel: FlutterMethodChannel) {
    self.channel = channel
    super.init()
    voice.delegate = self
    voice.usesApplicationAudioSession = true
  }

  private func endReading() {
    guard let callback = completion else { return }
    reading = nil
    completion = nil
    try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    callback(nil)
  }

  private func stopReading() {
    guard reading != nil else { return }
    voice.stopSpeaking(at: .immediate)
    endReading()
  }

  func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
    if reading === utterance { endReading() }
  }

  func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
    if reading === utterance { endReading() }
  }

  @objc private func background() {
    speech?.cancel()
    stopReading()
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    switch call.method {
    case "read":
      guard let path = call.arguments as? String else { result(nil); return }
      DispatchQueue.global(qos: .userInitiated).async {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        do {
          try VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:]).perform([request])
          let text = (request.results ?? []).compactMap {
            $0.topCandidates(1).first?.string
          }.joined(separator: "\n")
          DispatchQueue.main.async { result(text) }
        } catch {
          DispatchQueue.main.async {
            result(FlutterError(code: "image", message: "无法读取图片，请换一张重试", details: nil))
          }
        }
      }
    case "speak":
      guard speech == nil, let text = call.arguments as? String, !text.isEmpty else {
        result(FlutterError(code: "busy", message: "请先结束语音输入", details: nil))
        return
      }
      stopReading()
      do {
        let audio = AVAudioSession.sharedInstance()
        try audio.setCategory(.playback, mode: .spokenAudio)
        try audio.setActive(true)
        let utterance = AVSpeechUtterance(string: String(text.prefix(32000)))
        let language = text.range(of: "\\p{Han}", options: .regularExpression) == nil ? "en-US" : "zh-CN"
        utterance.voice = AVSpeechSynthesisVoice(language: language)
        reading = utterance
        completion = result
        voice.speak(utterance)
      } catch {
        result(FlutterError(code: "audio", message: "无法启动朗读，请检查音频输出", details: nil))
      }
    case "stopReading":
      stopReading()
      result(nil)
    case "listen":
      stopReading()
      speech?.cancel()
      let session = Dictation(channel) { [weak self] value in
        self?.speech = nil
        result(value)
      }
      speech = session
      session.start()
    case "finish":
      speech?.finish()
      result(nil)
    case "cancel":
      speech?.cancel()
      result(nil)
    default: result(FlutterMethodNotImplemented)
    }
  }
}

// A revision replaces only the audio interval it covers. A final result
// seals that interval, not the entire microphone session.
struct SpeechTranscript {
  private var segments: [(range: CMTimeRange, text: String, final: Bool)] = []
  var text: String { segments.map(\.text).joined() }
  var settled: Bool { segments.allSatisfy(\.final) }

  mutating func update(_ range: CMTimeRange, text: String, final: Bool) {
    func overlaps(_ other: CMTimeRange) -> Bool {
      other.start == range.start || (range.start < other.end && other.start < range.end)
    }
    guard !segments.contains(where: { $0.final && overlaps($0.range) }) else { return }
    segments.removeAll { overlaps($0.range) }
    segments.append((range, text, final))
    segments.sort { $0.range.start < $1.range.start }
  }
}

// The tap runs serially on the audio thread. Copy into a fresh buffer with
// the analyzer's sample rate and layout before the tap's buffer is reused.
private final class SpeechAudio {
  let converter: AVAudioConverter
  init?(_ source: AVAudioFormat, _ target: AVAudioFormat) {
    guard let converter = AVAudioConverter(from: source, to: target) else { return nil }
    converter.primeMethod = .none
    self.converter = converter
  }

  func convert(_ input: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
    let format = converter.outputFormat
    let count = ceil(Double(input.frameLength) * format.sampleRate / input.format.sampleRate)
    guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count) + 1)
    else { return nil }
    var supplied = false
    let status = converter.convert(to: output, error: nil) { _, flag in
      if supplied { flag.pointee = .noDataNow; return nil }
      supplied = true
      flag.pointee = .haveData
      return input
    }
    return status == .error ? nil : output
  }
}

private final class Dictation {
  private let channel: FlutterMethodChannel
  private var completion: FlutterResult?
  private let engine = AVAudioEngine()
  private let (inputs, feed) = AsyncStream.makeStream(of: AnalyzerInput.self)
  private var analyzer: SpeechAnalyzer?
  private var worker: Task<Void, Never>?
  private var reader: Task<Void, Never>?
  private var timer: Timer?
  private var interruption: NSObjectProtocol?
  private var active = false
  private var tapped = false
  private var timedOut = false
  private var transcript = SpeechTranscript()

  init(_ channel: FlutterMethodChannel, completion: @escaping FlutterResult) {
    self.channel = channel
    self.completion = completion
  }

  func start() {
    worker = Task { @MainActor in
      guard await AVAudioApplication.requestRecordPermission() else {
        fail("请在系统设置中允许 KKBot 使用麦克风")
        return
      }
      guard completion != nil else { return }
      guard SpeechTranscriber.isAvailable,
            let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: "zh-CN"))
      else { fail("本机暂不支持普通话转写，请使用键盘输入"); return }
      guard completion != nil else { return }
      let module = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
      do {
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
          guard completion != nil else { return }
          channel.invokeMethod("preparing", arguments: "正在下载普通话模型…")
          try await request.downloadAndInstall()
        }
      } catch { fail("普通话模型下载失败，请检查网络和存储空间后重试"); return }
      guard completion != nil else { return }
      guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [module]),
            completion != nil else { fail("本机没有可用的普通话音频格式"); return }
      let session = SpeechAnalyzer(modules: [module])
      analyzer = session
      do {
        try await session.prepareToAnalyze(in: format)
        try Task.checkCancellation()
        reader = Task { @MainActor in
          do {
            for try await result in module.results {
              guard completion != nil else { return }
              transcript.update(result.range, text: String(result.text.characters), final: result.isFinal)
              channel.invokeMethod("partial", arguments: transcript.text)
            }
            if tapped { fail("语音识别意外结束，请重试") }
          } catch { fail("语音识别中断，请重试") }
        }
        try await session.start(inputSequence: inputs)
        try Task.checkCancellation()
        try record(format)
      } catch { fail("无法启动本机语音识别，请检查麦克风后重试") }
    }
  }

  private func record(_ target: AVAudioFormat) throws {
    let audio = AVAudioSession.sharedInstance()
    try audio.setCategory(.record, mode: .measurement)
    try audio.setActive(true)
    active = true
    let node = engine.inputNode
    let source = node.outputFormat(forBus: 0)
    guard source.sampleRate > 0, source.channelCount > 0,
          let audioConverter = SpeechAudio(source, target) else {
      fail("麦克风暂不可用")
      return
    }
    interruption = NotificationCenter.default.addObserver(
      forName: AVAudioSession.interruptionNotification, object: audio, queue: .main
    ) { [weak self] _ in self?.fail("录音已中断，请重试") }
    node.installTap(onBus: 0, bufferSize: 1024, format: source) { [weak self, feed] buffer, _ in
      guard let output = audioConverter.convert(buffer) else {
        DispatchQueue.main.async { self?.fail("音频转换失败，请重试") }
        return
      }
      if output.frameLength > 0 { feed.yield(AnalyzerInput(buffer: output)) }
    }
    tapped = true
    try engine.start()
    channel.invokeMethod("recording", arguments: nil)
    timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: false) { [weak self] _ in
      self?.timedOut = true
      self?.finish()
    }
  }

  private func stopAudio() {
    timer?.invalidate()
    if let interruption { NotificationCenter.default.removeObserver(interruption) }
    interruption = nil
    if tapped {
      tapped = false
      engine.stop()
      engine.inputNode.removeTap(onBus: 0)
    }
    feed.finish()
    if active {
      try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
      active = false
    }
  }

  func finish() {
    guard tapped, let analyzer else { return }
    stopAudio()
    timer = Timer.scheduledTimer(withTimeInterval: 10, repeats: false) { [weak self] _ in
      self?.fail("整理语音超时，请重试")
    }
    worker = Task { @MainActor in
      do {
        try await analyzer.finalizeAndFinishThroughEndOfInput()
        await reader?.value
        if timedOut || !transcript.settled { fail("录音已结束，请检查识别结果") }
        else { complete(transcript.text) }
      } catch { fail("未能完成语音识别，请重试") }
    }
  }

  func cancel() { complete(nil) }

  private func fail(_ message: String) {
    let text = transcript.text
    complete(FlutterError(code: "speech", message: message, details: text.isEmpty ? nil : text))
  }

  private func complete(_ value: Any?) {
    guard let callback = completion else { return }
    completion = nil
    stopAudio()
    reader?.cancel()
    worker?.cancel()
    if let analyzer { Task { await analyzer.cancelAndFinishNow() } }
    callback(value)
  }
}
