import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  override func application(_ application: UIApplication,
                            didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
    TaskAlerts.complete(deviceToken.map { String(format: "%02x", $0) }.joined())
    super.application(application, didRegisterForRemoteNotificationsWithDeviceToken: deviceToken)
  }

  override func application(_ application: UIApplication,
                            didFailToRegisterForRemoteNotificationsWithError error: Error) {
    TaskAlerts.complete(nil)
    super.application(application, didFailToRegisterForRemoteNotificationsWithError: error)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "KKBotLocalInput") {
      LocalInput.register(with: registrar)
    }
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "KKBotTaskAlerts") {
      TaskAlerts.register(with: registrar)
    }
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "KKBotApprovalAuth") {
      ApprovalAuth.register(with: registrar)
    }
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "KKBotShortcuts") {
      ShortcutInbox.register(with: registrar)
    }
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "KKBotFileShare") {
      let channel = FlutterMethodChannel(name: "kkbot/file_share", binaryMessenger: registrar.messenger())
      channel.setMethodCallHandler { call, result in
        guard call.method == "share" else { result(FlutterMethodNotImplemented); return }
        guard let arguments = call.arguments as? [String: Any],
              let name = arguments["name"] as? String,
              !name.isEmpty, name != ".", name != "..", name.utf8.count <= 255,
              !name.contains("/"), !name.contains("\0"),
              let bytes = arguments["bytes"] as? FlutterStandardTypedData,
              bytes.data.count <= 10 * 1024 * 1024,
              let scene = UIApplication.shared.connectedScenes
                .compactMap({ $0 as? UIWindowScene })
                .first(where: { $0.activationState == .foregroundActive }),
              var presenter = scene.windows.first(where: { $0.isKeyWindow })?.rootViewController
        else {
          result(FlutterError(code: "share_unavailable", message: nil, details: nil))
          return
        }
        while let presented = presenter.presentedViewController { presenter = presented }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let file = directory.appendingPathComponent(name)
        do {
          try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
          try bytes.data.write(to: file, options: [.atomic, .completeFileProtection])
        } catch {
          try? FileManager.default.removeItem(at: directory)
          result(FlutterError(code: "share_file", message: nil, details: nil))
          return
        }
        let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        if let popover = sheet.popoverPresentationController {
          popover.sourceView = presenter.view
          popover.sourceRect = CGRect(x: presenter.view.bounds.midX, y: presenter.view.bounds.midY,
                                      width: 1, height: 1)
        }
        sheet.completionWithItemsHandler = { _, _, _, error in
          try? FileManager.default.removeItem(at: directory)
          if error != nil {
            result(FlutterError(code: "share_failed", message: nil, details: nil))
          } else {
            result(nil)
          }
        }
        presenter.present(sheet, animated: true)
      }
    }
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
  }
}
