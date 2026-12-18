part of 'link.dart';

class ConversationHistory {
  ConversationHistory(this.pc);
  final Computer pc;
  bool supported = false, loading = false;
  String? error, anchor;
  int? earlier, more;
  final threads = <Data>[];
  String? _request;
  VoidCallback? _opened;
  bool get enabled => supported && pc.ready && !loading;

  void reset() {
    disconnect();
    anchor = null;
    earlier = more = null;
    threads.clear();
    error = null;
  }

  void disconnect() {
    _opened = null;
    if (loading) error = '连接断开，请重新加载';
    loading = false;
    _request = null;
    supported = false;
  }

  void list({bool next = false}) {
    if (!enabled || (next && more == null)) return;
    if (!next) threads.clear();
    _start('threads', {'type': 'threads', if (next) 'before': more});
  }

  void open(
    String id, {
    bool older = false,
    bool restoring = false,
    VoidCallback? onOpened,
  }) {
    if (!enabled || (!restoring && pc.busy && !older)) return;
    if (older && earlier == null) return;
    _opened = onOpened;
    _start(
      older
          ? 'older'
          : restoring
          ? 'restore'
          : 'open',
      {'type': 'history', 'thread': id, if (older) 'before': earlier},
    );
  }

  void fresh() {
    if (!enabled || pc.busy) return;
    pc.turns.clear();
    anchor = null;
    earlier = null;
    error = null;
    _remember();
    pc._changed();
  }

  void _remember() {
    pc.nextMode = ExecutionMode.safe;
    pc.target!
      ..remove('last')
      ..remove('prompt')
      ..remove('input')
      ..remove('thread');
    final last = pc.latest;
    if (last != null) {
      pc.target!.addAll({
        'last': last.id,
        'prompt': last.prompt,
        'input': last.input,
        'thread': last.id,
      });
    }
    unawaited(
      pc.save().catchError((Object _) {
        error = '无法保存当前会话';
        pc._changed();
      }),
    );
  }

  void _start(String request, Data data) {
    _request = request;
    loading = true;
    error = null;
    pc._send(data);
    pc._changed();
  }

  void receive(Data data) {
    final request = _request;
    if (request == null) return;
    _request = null;
    loading = false;
    final opened = _opened;
    _opened = null;
    final items = (data['items'] as List?)?.cast<Data>();
    if (items == null || (request == 'open' && items.isEmpty)) {
      error = '会话不可用，请刷新历史记录';
    } else if (request == 'threads') {
      threads.addAll(items);
      more = data['before'];
    } else {
      final rows = items.reversed.map(Turn.fromHistory).toList();
      earlier = data['before'];
      if (request == 'open') {
        opened?.call();
        pc.turns
          ..clear()
          ..addAll(rows);
        anchor = pc.latest!.id;
        _remember();
        if (pc.busy) pc._resume();
      } else {
        final ids = pc.turns.map((t) => t.id).toSet();
        pc.turns.insertAll(0, rows.where((t) => !ids.contains(t.id)));
      }
    }
    pc._changed();
  }
}
