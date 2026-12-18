part of 'link.dart';

/// The registration belongs to this connection only. Never serialize the token.
class TaskPush {
  TaskPush(this.pc);
  final Computer pc;
  static const channel = MethodChannel('kkbot/task_alerts');
  String? environment;
  String? _token;
  bool busy = false;
  bool get enabled => pc.target?['remoteAlerts'] == true;
  String? get token => enabled && pc.ready ? _token : null;

  void disconnect() {
    environment = null;
    _token = null;
    busy = false;
  }

  void connect(Object? value) {
    if (value != 'development' && value != 'production') return;
    environment = value as String;
    if (enabled) unawaited(configure(true));
  }

  Future<String?> configure(bool enable) async {
    final row = pc.target;
    if (busy || row == null || !pc.ready || pc.changing || pc.disposed) {
      return '请在连接稳定后重试';
    }
    final epoch = pc._epoch;
    final old = enabled;
    busy = true;
    pc._changed();
    try {
      String? next;
      if (enable) {
        if (environment == null) return '电脑未配置 Apple 推送';
        next = await channel.invokeMethod<String>('token', environment);
        if (next == null ||
            !RegExp(r'^(?:[a-f0-9]{2}){16,256}$').hasMatch(next)) {
          return '注册失败，请检查通知权限、网络及应用的推送签名';
        }
      }
      if (pc.disposed ||
          epoch != pc._epoch ||
          pc.changing ||
          pc.target != row) {
        return '电脑连接已变化，请重试';
      }
      if (old != enable) {
        row['remoteAlerts'] = enable;
        try {
          await pc.save();
        } catch (_) {
          row['remoteAlerts'] = old;
          return '通知设置保存失败';
        }
      }
      if (epoch == pc._epoch && pc.target == row) _token = next;
      return null;
    } catch (_) {
      return '注册推送失败';
    } finally {
      if (epoch == pc._epoch) {
        busy = false;
        pc._changed();
      }
    }
  }
}
