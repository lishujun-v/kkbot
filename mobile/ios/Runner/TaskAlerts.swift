import ActivityKit
import Flutter
import UIKit
import UserNotifications

final class TaskAlerts: NSObject, FlutterPlugin {
  private let center = UNUserNotificationCenter.current()
  private let identifier = "kkbot.task"

  private static var pending: FlutterResult?
  private static var generation = 0

  static func complete(_ token: String?) {
    let callback = pending
    pending = nil
    callback?(token)
  }

  static func register(with registrar: FlutterPluginRegistrar) {
    let channel = FlutterMethodChannel(name: "kkbot/task_alerts", binaryMessenger: registrar.messenger())
    registrar.addMethodCallDelegate(TaskAlerts(), channel: channel)
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    switch call.method {
    case "live_start", "live_update":
      guard #available(iOS 16.2, *),
            let args = call.arguments as? [String: String],
            let task = args["task"], task.count == 32,
            let phase = args["phase"],
            ["queued", "running", "waiting", "completed", "stopped", "offline"].contains(phase)
      else { result(false); return }
      Task { @MainActor in
        let state = TaskActivity.ContentState(phase: phase)
        let current = Activity<TaskActivity>.activities.first { $0.attributes.task == task }
        let content = ActivityContent(state: state, staleDate: Date().addingTimeInterval(120))
        if call.method == "live_start" {
          guard ActivityAuthorizationInfo().areActivitiesEnabled else { result(false); return }
          if current == nil {
            do {
              for activity in Activity<TaskActivity>.activities {
                await activity.end(nil, dismissalPolicy: .immediate)
              }
              _ = try Activity.request(attributes: TaskActivity(task: task), content: content, pushType: nil)
            } catch { result(false); return }
          }
        } else if let current {
          if ["completed", "stopped"].contains(phase) {
            await current.end(ActivityContent(state: state, staleDate: nil),
                              dismissalPolicy: .after(Date().addingTimeInterval(180)))
          } else {
            await current.update(content)
          }
        }
        result(true)
      }
    case "token":
      guard let environment = call.arguments as? String,
            ["development", "production"].contains(environment),
            Bundle.main.object(forInfoDictionaryKey: "KKBotAPNs") as? String == environment,
            Self.pending == nil else {
        result(nil)
        return
      }
      Self.pending = result
      Self.generation += 1
      let generation = Self.generation
      DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
        if generation == Self.generation { Self.complete(nil) }
      }
      center.getNotificationSettings { settings in
        DispatchQueue.main.async {
          guard generation == Self.generation, Self.pending != nil else { return }
          guard settings.authorizationStatus == .authorized else {
            Self.complete(nil)
            return
          }
          UIApplication.shared.registerForRemoteNotifications()
        }
      }
    case "request":
      center.requestAuthorization(options: [.alert, .sound]) { allowed, _ in
        DispatchQueue.main.async { result(allowed) }
      }
    case "clear":
      center.removePendingNotificationRequests(withIdentifiers: [identifier])
      center.removeDeliveredNotifications(withIdentifiers: [identifier])
      result(nil)
    case "show":
      let content = UNMutableNotificationContent()
      content.title = "KKBot"
      content.body = "任务有更新，打开应用查看"
      content.sound = .default
      center.add(UNNotificationRequest(identifier: identifier, content: content, trigger: nil)) { error in
        DispatchQueue.main.async {
          if error != nil {
            result(FlutterError(code: "delivery", message: nil, details: nil))
          } else {
            result(nil)
          }
        }
      }
    default:
      result(FlutterMethodNotImplemented)
    }
  }
}
