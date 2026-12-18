import 'dart:async';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/local_input.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  test(
    'Recognition replaces selection without splitting emoji or losing a long draft',
    () {
      final input = TextEditingController(text: '🌿旧文字。');
      input.selection = const TextSelection(baseOffset: 5, extentOffset: 2);
      expect(insertRecognition(input, '新内容'), isTrue);
      expect(input.text, '🌿新内容。');
      expect(input.selection.extentOffset, 5);
      expect(insertRecognition(input, '字' * 7996), isFalse);
      expect(input.text, '🌿新内容。');
      input.dispose();
    },
  );

  for (final scenario in ['success', 'denied', 'cancel']) {
    testWidgets('Local dictation $scenario', (tester) async {
      final messenger = tester.binding.defaultBinaryMessenger;
      final pending = Completer<String?>();
      final calls = <String>[];
      messenger.setMockMethodCallHandler(localInput, (call) async {
        calls.add(call.method);
        if (call.method == 'listen') {
          if (scenario == 'denied') {
            throw PlatformException(code: 'speech', message: '请允许麦克风');
          }
          return pending.future;
        }
        if (call.method == 'finish') pending.complete('测试');
        if (call.method == 'cancel' && !pending.isCompleted) {
          pending.complete(null);
        }
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(localInput, null));
      String? draft;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Builder(
              builder: (ctx) => TextButton(
                onPressed: () async {
                  draft = await recognize(ctx);
                },
                child: const Text('输入'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('输入'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('语音输入'));
      await tester.pumpAndSettle();
      if (scenario == 'success') {
        for (final call in [
          const MethodCall('recording'),
          const MethodCall('partial', '测试中'),
        ]) {
          await messenger.handlePlatformMessage(
            localInput.name,
            localInput.codec.encodeMethodCall(call),
            (_) {},
          );
        }
        await tester.pump();
        expect(find.text('测试中'), findsOneWidget);
        await tester.tap(find.text('完成'));
      } else if (scenario == 'denied') {
        expect(find.text('请允许麦克风'), findsOneWidget);
        await tester.tap(find.text('关闭'));
      } else {
        await tester.tap(find.text('取消'));
      }
      await tester.pumpAndSettle();
      expect(draft, scenario == 'success' ? '测试' : null);
      expect(calls, ['listen', scenario == 'success' ? 'finish' : 'cancel']);
    });
  }
}
