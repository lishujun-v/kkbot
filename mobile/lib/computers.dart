part of 'link.dart';

/// Serialize whole-keychain updates so an older session cannot undo a switch.
class _Computers {
  final _entries = <String, Data>{};
  String? active;
  Future<void> _tail = Future.value();

  Future<void> load() async {
    final raw = await Computer.storage.read(key: Computer.storageKey);
    if (raw == null) return;
    final data = jsonDecode(raw) as Data;
    final legacy = data.containsKey('pin');
    final rows = legacy ? [data] : (data['computers'] as List).cast<Data>();
    for (final row in rows) {
      _entries[row['pin']] = row;
    }
    active = legacy ? data['pin'] : data['active'];
    if (!_entries.containsKey(active)) throw const FormatException();
  }

  Future<void> update(String pin, Data? record) {
    final snapshot = record == null ? null : Data.of(record);
    final write = _tail.then((_) async {
      final next = {..._entries};
      if (snapshot == null) {
        next.remove(pin);
      } else {
        next[pin] = snapshot;
      }
      final selected = snapshot == null ? next.keys.firstOrNull : pin;
      if (next.isEmpty) {
        await Computer.storage.delete(key: Computer.storageKey);
      } else {
        await Computer.storage.write(
          key: Computer.storageKey,
          value: jsonEncode({
            'active': selected,
            'computers': next.values.toList(),
          }),
        );
      }
      _entries
        ..clear()
        ..addAll(next);
      active = selected;
    });
    _tail = write.catchError((Object _) {});
    return write;
  }
}

String computerLabel(Data row) =>
    row['alias'] ??
    "${row['host'] == 'usb' ? 'Mac' : row['host']} · ${row['pin'].substring(0, 6)}";
