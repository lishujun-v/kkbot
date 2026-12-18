import ActivityKit

@available(iOS 16.2, *)
struct TaskActivity: ActivityAttributes {
  struct ContentState: Codable, Hashable {
    let phase: String
  }

  let task: String
}
