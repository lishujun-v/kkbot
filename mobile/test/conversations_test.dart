import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/conversations.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('Live status sits beside the avatar before any reply', (
    tester,
  ) async {
    final pc = Computer()..ready = true;
    addTearDown(pc.dispose);
    final turn = Turn('test', '问题')..phase = '正在制定计划…';
    Widget view() => MaterialApp(home: Scaffold(body: TurnView(pc, turn)));
    await tester.pumpWidget(view());
    expect(
      tester.getCenter(find.text('正在制定计划…')).dx,
      greaterThan(tester.getCenter(find.text('KKBot')).dx),
    );
    turn.pending['x'] = {'type': 'approval_request', 'request_id': 'x'};
    expect(turn.liveStatus, '等待授权…');
    turn.pending.clear();
    turn.done = true;
    turn.text = '完成';
    await tester.pumpWidget(view());
    await tester.pumpAndSettle();
    expect(find.text('正在制定计划…'), findsNothing);
  });
  testWidgets('Returning to a scrolled chat restores messages without traces', (
    tester,
  ) async {
    final pc = Computer();
    addTearDown(pc.dispose);
    final turn = Turn.fromHistory({
      'message': 'one',
      'prompt': '你好',
      'status': 'completed',
      'text': '收到',
      'steps': [
        {'tool': 'browser', 'state': 'finished'},
      ],
    });
    Widget page(bool chat) => MaterialApp(
      home: Scaffold(
        body: chat
            ? ListView(
                key: const PageStorageKey(('desktop', 'one')),
                reverse: true,
                children: [TurnView(pc, turn), const SizedBox(height: 1200)],
              )
            : const Text('任务'),
      ),
    );
    await tester.pumpWidget(page(true));
    expect(find.textContaining('执行轨迹'), findsNothing);
    await tester.pumpAndSettle();
    await tester.drag(find.byType(ListView), const Offset(0, 80));
    await tester.pumpAndSettle();
    await tester.pumpWidget(page(false));
    await tester.pumpWidget(page(true));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('收到', findRichText: true), findsWidgets);
    expect(find.text('browser'), findsNothing);
  });

  testWidgets('History renders Markdown without a trace', (tester) async {
    final pc = Computer();
    addTearDown(pc.dispose);
    final turn = Turn.fromHistory({
      'message': 'a',
      'prompt': '你好',
      'status': 'completed',
      'text':
          '# 标题\n\n**正文**\n\n```dart\nfinal a=1;\n```\n\n![图片说明](https://example.org/private)',
      'steps': [
        {'tool': 'browser', 'state': 'finished'},
      ],
    });
    pc.turns.add(turn);
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData.dark(),
        home: Scaffold(body: SingleChildScrollView(child: TurnView(pc, turn))),
      ),
    );
    expect(find.text('标题', findRichText: true), findsWidgets);
    expect(
      find.byWidgetPredicate(
        (widget) => widget is Image && widget.image is NetworkImage,
      ),
      findsNothing,
    );
    expect(find.text('〔图片说明〕', findRichText: true), findsWidgets);
    expect(find.text('browser'), findsNothing);
    expect(find.textContaining('执行轨迹'), findsNothing);
    await tester.pumpAndSettle();
    expect(find.text('browser'), findsNothing);
  });
}
