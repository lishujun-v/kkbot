import Flutter
import LocalAuthentication
import UIKit

final class ApprovalAuth: NSObject, FlutterPlugin {
  private var active: LAContext?

  static func register(with registrar: FlutterPluginRegistrar) {
    let channel = FlutterMethodChannel(name: "kkbot/approval_auth", binaryMessenger: registrar.messenger())
    let plugin = ApprovalAuth()
    registrar.addMethodCallDelegate(plugin, channel: channel)
    NotificationCenter.default.addObserver(plugin, selector: #selector(plugin.cancel),
      name: UIScene.didEnterBackgroundNotification, object: nil)
  }

  @objc private func cancel() {
    active?.invalidate()
    active = nil
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    let reason: String
    switch call.method {
    case "approve": reason = "允许当前电脑执行本次命令"
    case "enable": reason = "为这台电脑开启审批身份验证"
    case "disable": reason = "为这台电脑关闭审批身份验证"
    default: result(FlutterMethodNotImplemented); return
    }
    let context = LAContext()
    context.localizedFallbackTitle = ""
    let policy = LAPolicy.deviceOwnerAuthenticationWithBiometrics
    guard active == nil, context.canEvaluatePolicy(policy, error: nil) else {
      result(false)
      return
    }
    active = context
    context.evaluatePolicy(policy, localizedReason: reason) { success, _ in
      DispatchQueue.main.async {
        let current = self.active === context
        if current { self.active = nil }
        context.invalidate()
        result(current && success)
      }
    }
  }
}
