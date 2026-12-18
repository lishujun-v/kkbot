import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/composer_options.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:kkbot_mobile/materials.dart';
import 'package:kkbot_mobile/mobile_ui.dart';
import 'package:kkbot_mobile/task_center.dart';
import 'package:material_ui/material_ui.dart';

class _CatalogSpy extends Catalog {
  _CatalogSpy(super.pc);
  final requests = <String>[];

  @override
  Future<Data> read(String op, Data fields) async {
    requests.add(op);
    return {'items': <Data>[]};
  }
}

class _Desktop extends Computer {
  late final _CatalogSpy _catalog = _CatalogSpy(this);
  @override
  _CatalogSpy get catalog => _catalog;
}

void main() {
  testWidgets(
    'Task panels request data only when selected and stop polling on exit',
    (tester) async {
      final pc = _Desktop()..ready = true;
      pc.catalog.allowed.addAll(['tasks', 'schedules']);
      addTearDown(pc.dispose);
      await tester.pumpWidget(
        MaterialApp(home: Scaffold(body: TaskCenter(pc, () {}))),
      );
      await tester.pumpAndSettle();
      expect(pc.catalog.requests, isEmpty);

      await tester.tap(find.text('电脑任务'));
      await tester.pumpAndSettle();
      expect(pc.catalog.requests, ['tasks']);
      await tester.pump(const Duration(seconds: 5));
      expect(pc.catalog.requests, ['tasks', 'tasks']);

      await tester.tap(find.text('定时任务'));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 10));
      expect(pc.catalog.requests, ['tasks', 'tasks', 'schedules']);

      await tester.tap(find.text('当前会话'));
      await tester.pumpAndSettle();
      expect(pc.catalog.requests, ['tasks', 'tasks', 'schedules']);
    },
  );

  testWidgets('Markdown toggles between rendered text and literal source', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: mobileTheme(Brightness.dark),
        home: FilePreview(
          'test.md',
          utf8.encode('# 标题\n\n![远程图](https://example.org/private)'),
        ),
      ),
    );
    expect(find.text('# 标题', findRichText: true), findsNothing);
    expect(find.text('〔远程图〕', findRichText: true), findsWidgets);
    expect(find.byType(Image), findsNothing);
    await tester.tap(find.text('源码'));
    await tester.pumpAndSettle();
    expect(find.textContaining('# 标题', findRichText: true), findsOneWidget);
    await tester.tap(find.text('渲染'));
    await tester.pumpAndSettle();
    expect(find.text('标题', findRichText: true), findsWidgets);
  });

  testWidgets('Automatic mode is selectable only with desktop permission', (
    tester,
  ) async {
    final pc = _Desktop()..ready = true;
    addTearDown(pc.dispose);
    SendSettings? chosen;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () async {
                chosen = await showModalBottomSheet<SendSettings>(
                  context: context,
                  isScrollControlled: true,
                  builder: (_) => ComposerSettings(pc, const ComposerOptions()),
                );
              },
              child: const Text('打开'),
            ),
          ),
        ),
      ),
    );
    Future<void> open() async {
      await tester.tap(find.text('打开'));
      await tester.pumpAndSettle();
    }

    final auto = find.widgetWithText(ListTile, '自动模式');
    await open();
    expect(tester.widget<ListTile>(auto).enabled, isFalse);
    await tester.tap(find.text('完成'));
    await tester.pumpAndSettle();
    expect(chosen?.execution, ExecutionMode.safe);

    pc.canAutoRun = true;
    await open();
    expect(tester.widget<ListTile>(auto).enabled, isTrue);
    await tester.tap(auto);
    await tester.pumpAndSettle();
    await tester.tap(find.text('完成'));
    await tester.pumpAndSettle();
    expect(chosen?.execution, ExecutionMode.auto);
  });
}
