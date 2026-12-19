import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';

class Appearance extends ChangeNotifier {
  Appearance({this.directory});
  final Directory? directory;
  ThemeMode mode = ThemeMode.system;
  MemoryImage? wallpaper;
  bool saving = false;

  Future<File> _file(String name) async {
    final dir = directory ?? await getApplicationSupportDirectory();
    return File('${dir.path}/kkbot-$name');
  }

  Future<void> restore() async {
    try {
      final theme = await _file('theme');
      if (await theme.exists()) {
        final name = await theme.readAsString();
        mode =
            ThemeMode.values.where((m) => m.name == name).firstOrNull ??
            ThemeMode.system;
      }
      final image = await _file('background');
      if (await image.exists()) {
        wallpaper = MemoryImage(await image.readAsBytes());
      }
    } catch (_) {
      // A missing or unreadable local preference must not prevent startup.
    }
  }

  Future<void> _save(String key, Uint8List? bytes) async {
    final file = await _file(key);
    if (bytes == null) {
      if (await file.exists()) await file.delete();
    } else {
      final tmp = File('${file.path}.tmp');
      await tmp.writeAsBytes(bytes, flush: true);
      await tmp.rename(file.path);
    }
  }

  Future<void> setMode(ThemeMode value) async {
    await _save('theme', Uint8List.fromList(value.name.codeUnits));
    mode = value;
    notifyListeners();
  }

  Future<void> setWallpaper(Uint8List? bytes) async {
    if (bytes != null) {
      final codec = await ui.instantiateImageCodec(bytes);
      try {
        final frame = await codec.getNextFrame();
        frame.image.dispose();
      } finally {
        codec.dispose();
      }
    }
    await _save('background', bytes);
    final old = wallpaper;
    wallpaper = bytes == null ? null : MemoryImage(bytes);
    notifyListeners();
    await old?.evict();
  }
}

class AppearanceScope extends InheritedNotifier<Appearance> {
  const AppearanceScope({
    super.key,
    required super.notifier,
    required super.child,
  });
  static Appearance? of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppearanceScope>()?.notifier;
}
