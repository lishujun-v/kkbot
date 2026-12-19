import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:kkbot_mobile/appearance.dart';
import 'package:kkbot_mobile/appearance_settings.dart';
import 'package:kkbot_mobile/glass.dart';

void main() {
  testWidgets('Wallpaper and theme survive restart and reset independently', (
    tester,
  ) async {
    final directory = Directory.systemTemp.createTempSync('kk-appearance');
    addTearDown(() => directory.deleteSync(recursive: true));
    final prefs = Appearance(directory: directory);
    final next = Appearance(directory: directory);
    final last = Appearance(directory: directory);
    final data = File('assets/kkbot-mark.png').readAsBytesSync();
    await tester.runAsync(() async {
      await prefs.setMode(ThemeMode.dark);
      await prefs.setWallpaper(data);
      await next.restore();
    });
    expect(next.mode, ThemeMode.dark);
    expect(next.wallpaper!.bytes, data);
    await tester.pumpWidget(
      AppearanceScope(
        notifier: next,
        child: MaterialApp(
          home: GlassScaffold(
            appBar: AppBar(),
            body: const AppearanceSettings(),
          ),
        ),
      ),
    );
    expect(find.text('深色'), findsOneWidget);
    expect(find.byType(Image), findsNWidgets(2));
    await tester.tap(find.text('主题'));
    await tester.pumpAndSettle();
    expect(find.text('跟随系统'), findsOneWidget);
    expect(find.text('浅色'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await tester.runAsync(() async {
      await next.setWallpaper(null);
      await last.restore();
    });
    expect(last.mode, ThemeMode.dark);
    expect(last.wallpaper, isNull);
  });
}
