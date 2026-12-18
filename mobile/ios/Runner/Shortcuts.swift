import AppIntents
import Flutter

final class ShortcutInbox: NSObject, FlutterPlugin {
  private static var channel: FlutterMethodChannel?
  private static var pending: [String: String]?

  static func register(with registrar: FlutterPluginRegistrar) {
    let channel = FlutterMethodChannel(name: "kkbot/shortcuts", binaryMessenger: registrar.messenger())
    Self.channel = channel
    registrar.addMethodCallDelegate(ShortcutInbox(), channel: channel)
    if #available(iOS 16.0, *) { KKBotShortcuts.updateAppShortcutParameters() }
  }

  static func stage(_ text: String, action: String) {
    pending = ["text": text, "action": action]
    channel?.invokeMethod("available", arguments: nil)
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    guard call.method == "take" else { result(FlutterMethodNotImplemented); return }
    let next = Self.pending
    Self.pending = nil
    result(next)
  }
}

@available(iOS 16.0, *)
struct DraftMessageIntent: AppIntent {
  static let title: LocalizedStringResource = "准备 KKBot 消息"
  static let openAppWhenRun = true

  @Parameter(title: "消息")
  var text: String

  @MainActor
  func perform() async throws -> some IntentResult {
    ShortcutInbox.stage(String(text.prefix(8000)), action: "chat")
    return .result()
  }
}

@available(iOS 16.0, *)
struct SaveKnowledgeIntent: AppIntent {
  static let title: LocalizedStringResource = "在 KKBot 中保存笔记"
  static let openAppWhenRun = true

  @Parameter(title: "文字或网址")
  var text: String

  @MainActor
  func perform() async throws -> some IntentResult {
    ShortcutInbox.stage(String(text.prefix(8000)), action: "knowledge")
    return .result()
  }
}

@available(iOS 16.0, *)
struct KKBotShortcuts: AppShortcutsProvider {
  static var appShortcuts: [AppShortcut] {
    AppShortcut(
      intent: DraftMessageIntent(),
      phrases: ["用 \(.applicationName) 写消息"],
      shortTitle: "准备消息",
      systemImageName: "square.and.pencil"
    )
    AppShortcut(
      intent: SaveKnowledgeIntent(),
      phrases: ["在 \(.applicationName) 中保存笔记"],
      shortTitle: "保存笔记",
      systemImageName: "bookmark"
    )
  }
}
