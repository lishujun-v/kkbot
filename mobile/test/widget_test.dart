import 'dart:async';
import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:kkbot_mobile/local_input.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:kkbot_mobile/main.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  test('Only unexpired LAN or fixed-port USB codes are accepted', () {
    final code = {
      'host': '192.168.1.2',
      'port': 49179,
      'v': 1,
      'pin': 'a' * 64,
      'token': 'f' * 48,
      'expires': DateTime.now().millisecondsSinceEpoch ~/ 1000 + 90,
    };
    expect(invitation(jsonEncode(code)), code);
    final usb = {...code, 'host': 'usb'};
    expect(invitation(jsonEncode(usb)), usb);
    expect(
      () => invitation(jsonEncode({...usb, 'port': 8765})),
      throwsFormatException,
    );
    for (final change in [
      {'v': 2},
      {'pin': 'bad'},
      {'host': '127.0.0.1'},
      {'host': '8.8.8.8'},
      {'host': 'example.org'},
      {'expires': 1},
    ]) {
      expect(
        () => invitation(jsonEncode({...code, ...change})),
        throwsFormatException,
      );
    }
  });
  testWidgets('First launch offers pairing', (tester) async {
    await tester.pumpWidget(const KKBot());
    await tester.pump();
    expect(find.text('扫码连接电脑'), findsOneWidget);
  });

  Future<void> openChat(WidgetTester tester) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    FlutterSecureStorage.setMockInitialValues({
      Computer.storageKey: jsonEncode({
        'active': 'a' * 64,
        'computers': [
          {'pin': 'a' * 64, 'host': 'usb'},
        ],
      }),
    });
    await tester.pumpWidget(const KKBot());
    await tester.pumpAndSettle();
  }

  testWidgets('Swipe both ways keeps the draft and dismisses input', (
    tester,
  ) async {
    await openChat(tester);
    final field = find.byType(TextField);
    expect(tester.getSize(find.byType(AppBar)).height, 56);
    expect(tester.getSize(find.byTooltip('发送')).height, 34);
    expect(
      tester
          .getSize(
            find.ancestor(
              of: find.byTooltip('发送'),
              matching: find.byType(IconButton),
            ),
          )
          .height,
      greaterThanOrEqualTo(44),
    );
    await tester.enterText(field, '保留草稿');
    for (final label in [
      '当前会话',
      '交付物',
      '添加电脑',
      '交付物',
      '当前会话',
      '保留草稿',
    ].asMap().entries) {
      await tester.dragFrom(
        const Offset(195, 380),
        Offset(label.key < 3 ? -270 : 270, 0),
      );
      await tester.pumpAndSettle();
      expect(find.text(label.value), findsOneWidget);
      expect(tester.testTextInput.isVisible, isFalse);
    }
    await tester.tap(find.byTooltip('更多操作'));
    await tester.pumpAndSettle();
    expect(find.text('设备详情'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    debugDefaultTargetPlatformOverride = null;
  });

  testWidgets('Navigation stays fixed through keyboard transitions', (
    tester,
  ) async {
    await openChat(tester);
    expect(find.text('发送设置'), findsOneWidget);
    final tabs = [
      '对话',
      '任务',
      '资料',
      '设备',
    ].map((label) => find.text(label)).toList();
    final centers = tabs.map(tester.getCenter).toList();
    await tester.tap(find.byType(TextField));
    for (final height in [100.0, 340.0, 160.0, 0.0]) {
      tester.view.viewInsets = FakeViewPadding(bottom: height);
      await tester.pumpAndSettle();
      expect(tabs.map(tester.getCenter).toList(), centers);
      expect(
        tester.getBottomLeft(find.byTooltip('发送')).dy,
        lessThan(844 - height),
      );
      expect(tester.takeException(), isNull);
    }
    await tester.pumpWidget(const SizedBox());
    debugDefaultTargetPlatformOverride = null;
  });

  testWidgets(
    'Hold to dictate shows partials, commits once and cancels safely',
    (tester) async {
      await openChat(tester);
      final messenger = tester.binding.defaultBinaryMessenger;
      late Completer<String?> pending;
      final calls = <String>[];
      messenger.setMockMethodCallHandler(localInput, (call) async {
        calls.add(call.method);
        if (call.method == 'listen') {
          pending = Completer<String?>();
          return pending.future;
        }
        pending.complete(call.method == 'finish' ? '你好' : null);
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(localInput, null));
      Future<void> emit(String method, [String? text]) async {
        await messenger.handlePlatformMessage(
          localInput.name,
          localInput.codec.encodeMethodCall(MethodCall(method, text)),
          (_) {},
        );
        await tester.pump();
      }

      final field = find.byType(TextField);
      await tester.enterText(field, '草稿');
      await tester.tap(find.byTooltip('切换到语音模式'));
      await tester.pumpAndSettle();
      expect(tester.testTextInput.isVisible, isFalse);
      final hold = find.text('按住说话');
      final first = await tester.startGesture(tester.getCenter(hold));
      await tester.pump();
      await emit('recording');
      await emit('partial', '你');
      expect(find.text('你'), findsOneWidget);
      await first.up();
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(field).controller!.text, '草稿你好');
      final second = await tester.startGesture(tester.getCenter(hold));
      await emit('recording');
      await second.moveBy(const Offset(0, -90));
      await tester.pump();
      expect(find.text('松开取消'), findsOneWidget);
      await second.up();
      await tester.pumpAndSettle();
      await tester.tap(hold);
      await tester.pumpAndSettle();
      expect(calls, [
        'listen',
        'finish',
        'listen',
        'cancel',
        'listen',
        'cancel',
      ]);
      await tester.tap(find.byTooltip('切换到文字模式'));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(field).controller!.text, '草稿你好');
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets('Quick prompts append to a draft and focus the composer', (
    tester,
  ) async {
    await openChat(tester);
    final field = find.byType(TextField);
    await tester.enterText(field, '原有草稿');
    await tester.tap(find.text('梳理今日待办'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<TextField>(field).controller!.text,
      '原有草稿\n帮我梳理今天的待办事项，按优先级排序。',
    );
    expect(tester.testTextInput.isVisible, isTrue);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Chat keyboard can be dismissed without changing the draft', (
    tester,
  ) async {
    await openChat(tester);

    final field = find.byType(TextField);
    final dismiss = find.byTooltip('收起键盘');
    expect(dismiss, findsNothing);
    await tester.enterText(field, '第一行\n第二行');
    await tester.pumpAndSettle();
    expect(tester.testTextInput.isVisible, isTrue);
    await tester.tap(dismiss);
    await tester.pumpAndSettle();
    expect(tester.testTextInput.isVisible, isFalse);
    expect(dismiss, findsNothing);
    expect(tester.widget<TextField>(field).controller!.text, '第一行\n第二行');

    await tester.tap(field);
    await tester.pumpAndSettle();
    expect(tester.testTextInput.isVisible, isTrue);
    await tester.tap(find.text('想让电脑上的 KKBot 做什么？'));
    await tester.pumpAndSettle();
    expect(tester.testTextInput.isVisible, isFalse);
    expect(tester.widget<TextField>(field).controller!.text, '第一行\n第二行');
    await tester.pumpWidget(const SizedBox());
  });
}
