part of 'link.dart';

/// A successful biometric check is consumed by one action on one connection.
class ApprovalAuth {
  ApprovalAuth(this.pc);
  final Computer pc;
  static const channel = MethodChannel('kkbot/approval_auth');
  bool busy = false;
  int _generation = 0;
  bool get enabled => pc.target?['biometricApproval'] == true;

  void background() => _generation++;

  Future<String?> verify(String action) async {
    if (busy || !pc.ready || pc.changing || pc.disposed) return '请在连接稳定后重试';
    final epoch = pc._epoch;
    final generation = _generation;
    final row = pc.target!;
    busy = true;
    pc._changed();
    try {
      if (await channel.invokeMethod<bool>(action) != true) {
        return '未通过身份验证，操作已取消';
      }
      if (pc.disposed ||
          !pc.ready ||
          pc.changing ||
          row != pc.target ||
          epoch != pc._epoch ||
          generation != _generation) {
        return '连接或应用状态已变化，请重试';
      }
      if (action == 'approve') return null;
      final old = enabled;
      row['biometricApproval'] = action == 'enable';
      try {
        await pc.save();
      } catch (_) {
        row['biometricApproval'] = old;
        return '审批设置保存失败';
      }
      return null;
    } catch (_) {
      return '无法验证身份，请检查系统生物识别设置';
    } finally {
      busy = false;
      pc._changed();
    }
  }
}
