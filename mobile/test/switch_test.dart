import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:kkbot_mobile/main.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('Switching offline desktops confirms before clearing a draft', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    FlutterSecureStorage.setMockInitialValues({
      Computer.storageKey: jsonEncode({
        'active': 'a' * 64,
        'computers': [
          for (final key in ['a', 'b'])
            {'pin': key * 64, 'host': 'usb', 'alias': '电脑$key'},
        ],
      }),
    });
    await tester.pumpWidget(const KKBot());
    await tester.pumpAndSettle();
    Future<void> navigate(String label) async {
      await tester.tap(
        label == '对话' ? find.bySemanticsLabel('对话') : find.byTooltip(label),
      );
      await tester.pumpAndSettle();
    }

    await tester.enterText(find.byType(TextField), '草稿');
    await navigate('设备');
    expect(find.text('添加电脑'), findsOneWidget);
    await tester.tap(find.text('电脑b'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await navigate('对话');
    expect(find.text('草稿'), findsOneWidget);
    await navigate('设备');
    await tester.tap(find.text('电脑b'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('继续'));
    await tester.pumpAndSettle();
    expect(find.text('草稿'), findsNothing);
    expect(
      tester.getSemantics(find.bySemanticsLabel('对话')).hint,
      startsWith('电脑b · '),
    );
    expect(find.byType(TextField), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
  });
}
