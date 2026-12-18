import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:kkbot_mobile/request_card.dart';
import 'package:material_ui/material_ui.dart';

class TestComputer extends Computer {
  Object? result;
  @override
  Future<String?> respond(Data request, Object value) async {
    result = value;
    return null;
  }
}

void main() {
  for (final kind in [
    'text',
    'single_choice',
    'select',
    'multiple_choice',
    'approval',
  ]) {
    testWidgets('request card $kind', (tester) async {
      final pc = TestComputer()
        ..ready = true
        ..canApprove = true;
      addTearDown(pc.dispose);
      pc.turns.add(Turn('id', 'test'));
      final Data request = {
        'request_id': 'req',
        'type': kind == 'approval' ? 'approval_request' : 'user_question',
        'question_type': kind,
        'question': '要哪一个？',
        'options': ['甲', '乙'],
        'command': 'pwd',
        'workdir': '/tmp',
      };
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: RequestCard(pc: pc, request: request),
            ),
          ),
        ),
      );
      expect(pc.result, isNull);
      if (kind == 'approval') {
        expect(find.text('pwd'), findsOneWidget);
        await tester.tap(find.text('允许一次'));
        expect(pc.result, true);
        return;
      }
      if (kind == 'text') {
        await tester.enterText(find.byType(TextField), '内容');
      } else {
        await tester.tap(find.text('甲'));
        await tester.pump();
        await tester.tap(find.text('乙'));
      }
      await tester.pump();
      await tester.tap(find.text('提交回答'));
      expect(
        pc.result,
        kind == 'text'
            ? '内容'
            : kind == 'multiple_choice'
            ? ['甲', '乙']
            : '乙',
      );
    });
  }
}
