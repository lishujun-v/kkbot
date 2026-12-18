import SwiftUI
import WidgetKit
import ActivityKit

@main
struct TaskWidget: Widget {
  var body: some WidgetConfiguration {
    ActivityConfiguration(for: TaskActivity.self) { context in
      HStack(spacing: 12) {
        Image(systemName: "bolt.circle.fill").font(.title)
        VStack(alignment: .leading) {
          Text("KKBot").font(.headline)
          Text(label(context)).font(.subheadline)
        }
        Spacer()
      }
      .padding()
    } dynamicIsland: { context in
      DynamicIsland {
        DynamicIslandExpandedRegion(.leading) {
          Label("KKBot", systemImage: "bolt.circle.fill")
        }
        DynamicIslandExpandedRegion(.bottom) {
          Text(label(context))
        }
      } compactLeading: {
        Image(systemName: "bolt.circle.fill")
      } compactTrailing: {
        Image(systemName: context.isStale ? "wifi.exclamationmark" : "hourglass")
      } minimal: {
        Image(systemName: "bolt.circle.fill")
      }
    }
  }

  private func label(_ context: ActivityViewContext<TaskActivity>) -> String {
    if context.isStale { return "打开 KKBot 同步任务状态" }
    switch context.state.phase {
    case "queued": return "任务排队中"
    case "waiting": return "任务等待处理"
    case "completed": return "任务已完成"
    case "stopped": return "任务已结束"
    case "offline": return "打开 KKBot 重新连接"
    default: return "任务执行中"
    }
  }
}
