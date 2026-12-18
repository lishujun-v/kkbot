import AVFoundation
import Flutter
import Speech
import UIKit
import Vision

final class LocalInput: NSObject, FlutterPlugin {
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

  init(_ channel: FlutterMethodChannel) { self.channel = channel }

  @objc private func background() {
    speech?.cancel()
    voice.stopSpeaking(at: .immediate)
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
      if voice.isSpeaking {
        voice.stopSpeaking(at: .immediate)
      } else if let text = call.arguments as? String, !text.isEmpty, speech == nil {
        let utterance = AVSpeechUtterance(string: String(text.prefix(32000)))
        let language = text.range(of: "\\p{Han}", options: .regularExpression) == nil ? "en-US" : "zh-CN"
        utterance.voice = AVSpeechSynthesisVoice(language: language)
        voice.speak(utterance)
      }
      result(nil)
    case "listen":
      voice.stopSpeaking(at: .immediate)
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

// One object per recording. Late permission and recognition callbacks cannot
// complete or start a subsequent recording.
private final class Dictation {
  private let channel: FlutterMethodChannel
  private var completion: FlutterResult?
  private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN"))
  private let engine = AVAudioEngine()
  private let request = SFSpeechAudioBufferRecognitionRequest()
  private var task: SFSpeechRecognitionTask?
  private var timer: Timer?
  private var active = false
  private var tapped = false
  private var text = ""

  init(_ channel: FlutterMethodChannel, completion: @escaping FlutterResult) {
    self.channel = channel
    self.completion = completion
  }

  func start() {
    guard recognizer?.supportsOnDeviceRecognition == true else {
      fail("本机暂不支持离线普通话识别，请使用键盘输入")
      return
    }
    SFSpeechRecognizer.requestAuthorization { [weak self] status in
      DispatchQueue.main.async {
        guard let self = self, self.completion != nil else { return }
        guard status == .authorized else {
          self.fail("请在系统设置中允许 KKBot 使用语音识别，或使用键盘输入")
          return
        }
        AVAudioSession.sharedInstance().requestRecordPermission { [weak self] allowed in
          DispatchQueue.main.async {
            guard let self = self, self.completion != nil else { return }
            if allowed { self.record() }
            else { self.fail("请在系统设置中允许 KKBot 使用麦克风，或使用键盘输入") }
          }
        }
      }
    }
  }

  private func record() {
    guard let recognizer = recognizer, recognizer.isAvailable else {
      fail("语音识别暂不可用，请使用键盘输入")
      return
    }
    do {
      let audio = AVAudioSession.sharedInstance()
      try audio.setCategory(.record, mode: .measurement)
      try audio.setActive(true)
      active = true
      let node = engine.inputNode
      let format = node.outputFormat(forBus: 0)
      guard format.sampleRate > 0, format.channelCount > 0 else {
        fail("麦克风暂不可用")
        return
      }
      request.requiresOnDeviceRecognition = true
      request.shouldReportPartialResults = true
      task = recognizer.recognitionTask(with: request) { [weak self] result, error in
        DispatchQueue.main.async {
          guard let self = self, self.completion != nil else { return }
          if let result = result {
            self.text = result.bestTranscription.formattedString
            self.channel.invokeMethod("partial", arguments: self.text)
            if result.isFinal { self.complete(self.text); return }
          }
          if error != nil {
            if self.text.isEmpty { self.fail("未能识别语音，请重试或使用键盘输入") }
            else { self.complete(self.text) }
          }
        }
      }
      node.installTap(onBus: 0, bufferSize: 1024, format: format) { [request] buffer, _ in
        request.append(buffer)
      }
      tapped = true
      try engine.start()
      channel.invokeMethod("recording", arguments: nil)
      timer = Timer.scheduledTimer(withTimeInterval: 55, repeats: false) { [weak self] _ in
        self?.finish()
      }
    } catch { fail("麦克风启动失败，请检查是否被占用") }
  }

  private func stopAudio() {
    timer?.invalidate()
    if tapped {
      engine.stop()
      engine.inputNode.removeTap(onBus: 0)
      tapped = false
      request.endAudio()
    }
    if active {
      try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
      active = false
    }
  }

  func finish() {
    guard tapped else { return }
    stopAudio()
    timer = Timer.scheduledTimer(withTimeInterval: 3, repeats: false) { [weak self] _ in
      guard let self = self else { return }
      self.complete(self.text)
    }
  }

  func cancel() { complete(nil) }

  private func fail(_ message: String) {
    complete(FlutterError(code: "speech", message: message, details: nil))
  }

  private func complete(_ value: Any?) {
    guard let callback = completion else { return }
    completion = nil
    stopAudio()
    task?.cancel()
    task = nil
    callback(value)
  }
}
