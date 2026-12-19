part of 'link.dart';

class Catalog {
  Catalog(this.pc);
  final Computer pc;
  final allowed = <String>{};
  final _pending = <String, Completer<Data>>{};

  void configure(Data ready) {
    for (final op in [
      'directory',
      'workspace_read',
      'knowledge',
      'tasks',
      'schedules',
      'knowledge_import',
      'run_options',
      'workspaces',
    ]) {
      if (ready[op] == true) allowed.add(op);
    }
  }

  void disconnect() {
    allowed.clear();
    for (final completer in _pending.values) {
      completer.completeError(StateError('offline'));
    }
    _pending.clear();
  }

  void receive(Data data) => _pending.remove(data['id'])?.complete(data);

  Future<Data> read(String op, Data fields) async {
    if (!pc.ready || !allowed.contains(op)) throw StateError('unavailable');
    final id = randomId();
    final pending = _pending[id] = Completer<Data>();
    try {
      pc._send({...fields, 'type': 'catalog', 'id': id, 'op': op});
      final reply = await pending.future.timeout(const Duration(seconds: 15));
      if (reply['error'] == true) throw StateError('unavailable');
      return reply;
    } finally {
      _pending.remove(id);
    }
  }
}
