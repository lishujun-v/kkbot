import 'dart:async';
import 'package:flutter/services.dart';
import 'link.dart';

/// Only the current phone submission is watched. History and replayed events
/// must never generate new terminal alerts.
class TaskAlerts {
  TaskAlerts(this.pc, this.refresh) {
    pc.addListener(update);
    _heartbeat = Timer.periodic(const Duration(minutes: 1), (_) {
      if (foreground && pc.ready) _updateLive(heartbeat: true);
    });
  }
  final Computer pc;
  final VoidCallback refresh;
  static const channel = MethodChannel('kkbot/task_alerts');
  Timer? _timer;
  late final Timer _heartbeat;
  String? _liveState;
  bool _startingLive = false;

  String _phase(Turn turn) {
    if (turn.done) return turn.outcome == 'completed' ? 'completed' : 'stopped';
    if (!pc.ready) return 'offline';
    if (turn.pending.isNotEmpty || turn.phase == '请在电脑端处理请求') return 'waiting';
    return turn.phase == '排队中' ? 'queued' : 'running';
  }

  Future<bool> _live(String action, Turn turn) async {
    try {
      return await channel.invokeMethod<bool>(action, {
            'task': turn.id,
            'phase': _phase(turn),
          }) ==
          true;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }

  Future<bool> startLive() async {
    final turn = pc.latest;
    if (_startingLive ||
        !foreground ||
        !pc.ready ||
        turn == null ||
        turn.done ||
        turn.run == null) {
      return false;
    }
    _startingLive = true;
    try {
      final started = await _live('live_start', turn);
      if (started) unawaited(_live('live_update', turn));
      return started;
    } finally {
      _startingLive = false;
    }
  }

  void _updateLive({bool heartbeat = false}) {
    final turn = pc.latest;
    if (turn == null || turn.run == null) return;
    final key = '${turn.id}/${_phase(turn)}';
    if (!heartbeat && key == _liveState) return;
    _liveState = key;
    unawaited(_live('live_update', turn));
  }

  bool foreground = true;
  int page = 0;
  String? _candidate;
  String? get unread {
    final row = pc.target;
    if (row == null || row['unreadTask'] != pc.latest?.id) return null;
    return row['unreadLabel'];
  }

  static Future<bool> requestPermission() async {
    try {
      return await channel.invokeMethod<bool>('request') == true;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> _system(String action) async {
    try {
      await channel.invokeMethod<void>(action);
    } on PlatformException {
      // System delivery is optional. The in-app indicator stays available.
    } on MissingPluginException {
      return;
    }
  }

  void view(int index, bool active) {
    page = index;
    foreground = active;
    if (active && index <= 1 && unread != null) {
      _clear(pc.target!);
      _save();
    }
    if (active) unawaited(_system('clear'));
  }

  void _clear(Data row) {
    row.remove('unreadTask');
    row.remove('unreadLabel');
  }

  void _save() {
    unawaited(pc.save().catchError((Object _) {}));
  }

  void update() {
    _updateLive();
    final t = pc.latest;
    final row = pc.target;
    if (pc.ready && foreground && page <= 1 && unread != null) {
      _clear(row!);
      _save();
    }
    final watched = t != null && row != null && row['watchTask'] == t.id;
    final request = watched ? t.pending.entries.firstOrNull : null;
    final key = !watched
        ? null
        : t.done
        ? 'end'
        : request?.key;
    final candidate = key == null ? null : '${row!['pin']}/${t!.id}/$key';
    if (candidate == _candidate) return;
    _candidate = candidate;
    _timer?.cancel();
    if (!watched) return;
    if (key == null) {
      if (unread != null) {
        _clear(row);
        _save();
        unawaited(_system('clear'));
      }
      return;
    }
    // Allow a burst of resolved requests on reconnect to settle.
    void deliver() {
      final current = pc.target;
      if (pc.latest != t ||
          current == null ||
          current['pin'] != row['pin'] ||
          current['watchTask'] != t.id) {
        return;
      }
      if (!t.done && current['notifiedRequest'] == key) return;
      if (t.done) {
        current.remove('watchTask');
        current.remove('notifiedRequest');
      } else {
        current['notifiedRequest'] = key;
      }
      _clear(current);
      if (!foreground || page > 1) {
        current['unreadTask'] = t.id;
        current['unreadLabel'] = t.done
            ? switch (t.outcome) {
                'completed' => '任务已完成',
                'cancelled' => '任务已停止',
                'interrupted' => '任务已中断',
                _ => '任务未完成',
              }
            : request!.value['type'] == 'approval_request'
            ? '有任务等待审批'
            : '有任务等待你回答';
        if (!foreground &&
            current['localAlerts'] == true &&
            current['remoteTask'] != t.id) {
          unawaited(_system('show'));
        }
      }
      _save();
      refresh();
    }

    if (t.done) {
      deliver();
    } else {
      _timer = Timer(const Duration(milliseconds: 450), deliver);
    }
  }

  void dispose() {
    _heartbeat.cancel();
    _timer?.cancel();
    pc.removeListener(update);
  }
}
