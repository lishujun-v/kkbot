part of 'link.dart';

class FileChanged implements Exception {}

class Transfers {
  Transfers(this.pc);
  final Computer pc;
  static const limit = 10 * 1024 * 1024;
  static const chunk = 24 * 1024;
  bool allowed = false, working = false;
  double progress = 0;
  String? _id;
  Completer<Data>? _pending;
  bool get enabled => pc.ready && allowed && !working;

  void disconnect() {
    allowed = false;
    if (_pending?.isCompleted == false) {
      _pending!.completeError(StateError('offline'));
    }
  }

  void receive(Data data) {
    if (data['id'] == _id && _pending?.isCompleted == false) {
      _pending!.complete(data);
    }
  }

  Future<Data> _request(String op, [Data fields = const {}]) async {
    if (!allowed || !pc.ready) throw StateError('offline');
    final pending = _pending = Completer<Data>();
    _id = randomId();
    try {
      pc._send({'type': 'file', 'op': op, 'id': _id, ...fields});
      final reply = await pending.future.timeout(const Duration(seconds: 20));
      if (reply['reason'] == 'changed') throw FileChanged();
      if (reply['error'] == true) throw StateError('file unavailable');
      return reply;
    } finally {
      _pending = null;
    }
  }

  Future<T> _transfer<T>(Future<T> Function() action) async {
    if (!enabled) throw StateError('unavailable');
    working = true;
    progress = 0;
    pc._changed();
    try {
      return await action();
    } finally {
      working = false;
      pc._changed();
    }
  }

  Future<void> _advance(int done, int total, Stopwatch clock) async {
    progress = done / total;
    pc._changed();
    if (pc._relay != null) {
      final wait = done * 1000 ~/ 150000 - clock.elapsedMilliseconds;
      if (wait > 0) await Future<void>.delayed(Duration(milliseconds: wait));
    }
  }

  Future<String> upload(String name, Uint8List bytes) => _transfer(() async {
    if (bytes.isEmpty || bytes.length > limit) throw ArgumentError();
    final digest = sha256.convert(bytes).toString();
    await _request('begin', {'name': name, 'size': bytes.length});
    final clock = Stopwatch()..start();
    for (int pos = 0; pos < bytes.length; pos += chunk) {
      final end = min(bytes.length, pos + chunk);
      final reply = await _request('put', {
        'offset': pos,
        'data': base64Encode(bytes.sublist(pos, end)),
      });
      if (reply['offset'] != end) throw StateError('invalid offset');
      await _advance(end, bytes.length, clock);
    }
    return digest;
  });

  Future<List<Data>> list(String message) => _transfer(() async {
    final reply = await _request('list', {'message': message});
    return (reply['items'] as List).cast<Data>();
  });

  Future<Uint8List> download(String message, String file) =>
      _download('open', {'message': message, 'file': file});

  Future<Uint8List> workspace(List<String> parts, String revision) =>
      _download('workspace', {'parts': parts, 'revision': revision});

  Future<Uint8List> _download(String op, Data fields) => _transfer(() async {
    final reply = await _request(op, fields);
    final int size = reply['size'];
    if (size < 0 || size > limit) throw StateError('invalid size');
    final result = BytesBuilder(copy: false);
    final clock = Stopwatch()..start();
    while (result.length < size) {
      final part = await _request('get', {'offset': result.length});
      final bytes = base64Decode(part['data']);
      if (bytes.length != min(chunk, size - result.length)) {
        throw StateError('invalid chunk');
      }
      result.add(bytes);
      await _advance(result.length, size, clock);
    }
    await _request('clear');
    final bytes = result.takeBytes();
    if (sha256.convert(bytes).toString() != reply['digest']) {
      throw StateError('invalid digest');
    }
    return bytes;
  });
}
