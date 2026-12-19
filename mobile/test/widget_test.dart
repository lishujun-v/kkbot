import 'package:kkbot_mobile/glass.dart';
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

  testWidgets(
    'Glass controls follow system contrast and brightness without losing drafts',
    (tester) async {
      final platform = tester.platformDispatcher;
      addTearDown(platform.clearPlatformBrightnessTestValue);
      addTearDown(platform.clearAccessibilityFeaturesTestValue);
      platform.platformBrightnessTestValue = Brightness.light;
      await openChat(tester);
      await tester.enterText(find.byType(TextField), '日夜切换');
      for (final mode in [Brightness.dark, Brightness.light]) {
        platform.platformBrightnessTestValue = mode;
        await tester.pumpAndSettle();
        expect(
          Theme.of(tester.element(find.byType(GlassScaffold))).brightness,
          mode,
        );
        expect(find.byType(BackdropFilter), findsWidgets);
        expect(find.text('日夜切换'), findsOneWidget);
        expect(tester.takeException(), isNull);
      }
      platform.accessibilityFeaturesTestValue = const FakeAccessibilityFeatures(
        highContrast: true,
      );
      await tester.pumpAndSettle();
      expect(find.byType(BackdropFilter), findsNothing);
      expect(find.text('日夜切换'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      debugDefaultTargetPlatformOverride = null;
    },
  );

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
    for (final (dx, label) in [
      (270.0, '当前会话'),
      (270.0, '添加电脑'),
      (-270.0, '当前会话'),
      (-270.0, '保留草稿'),
      (-270.0, '交付物'),
      (270.0, '保留草稿'),
    ]) {
      await tester.dragFrom(const Offset(195, 380), Offset(dx, 0));
      await tester.pumpAndSettle();
      expect(find.text(label), findsOneWidget);
      expect(tester.testTextInput.isVisible, isFalse);
    }
    expect(find.byTooltip('更多操作'), findsNothing);
    await tester.pumpWidget(const SizedBox());
    debugDefaultTargetPlatformOverride = null;
  });

  testWidgets(
    'Work status follows the central avatar until completion and new chat clears the turn',
    (tester) async {
      await openChat(tester);
      final pc = tester
          .widgetList<ListenableBuilder>(find.byType(ListenableBuilder))
          .map((w) => w.listenable)
          .whereType<Computer>()
          .first;
      final turn = Turn('id', '测试')..phase = '正在制定计划…';
      pc.ready = true;
      pc.history.supported = true;
      pc.history.anchor = 'id';
      pc.turns.add(turn);
      pc.notifyListeners();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 240));
      final status = find.text(turn.phase);
      expect(status, findsOneWidget);
      expect(tester.getCenter(status).dx, closeTo(195, 1));
      expect(
        tester.getCenter(status).dy,
        greaterThan(tester.getCenter(find.bySemanticsLabel('对话')).dy),
      );
      expect(
        tester
            .widget<IconButton>(
              find.ancestor(
                of: find.byTooltip('新建会话'),
                matching: find.byType(IconButton),
              ),
            )
            .onPressed,
        isNull,
      );
      turn.phase = '正在处理任务…';
      pc.notifyListeners();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 240));
      expect(find.text(turn.phase), findsOneWidget);
      turn.done = true;
      turn.text = '完成';
      pc.notifyListeners();
      await tester.pumpAndSettle();
      expect(find.text(turn.phase), findsNothing);
      expect(find.text('KKBot'), findsNothing);
      await tester.tap(find.byTooltip('新建会话'));
      await tester.pumpAndSettle();
      expect(pc.turns, isEmpty);
      expect(pc.history.anchor, isNull);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets('Navigation stays fixed through keyboard transitions', (
    tester,
  ) async {
    await openChat(tester);
    expect(find.text('发送设置'), findsOneWidget);
    final tabs = [
      find.byTooltip('设备'),
      find.text('任务'),
      find.bySemanticsLabel('对话'),
      find.text('资料'),
      find.byTooltip('新建会话'),
    ];
    final centers = tabs.map(tester.getCenter).toList();
    expect(find.text('对话'), findsNothing);
    expect(centers[2].dx, closeTo(195, .1));
    expect(centers[0].dx + centers[4].dx, closeTo(390, .1));
    expect(centers[1].dx + centers[3].dx, closeTo(390, .1));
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
      await second.moveTo(tester.getCenter(find.text('上滑停止')));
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
      final edit = await tester.startGesture(tester.getCenter(hold));
      await emit('recording');
      await edit.moveTo(tester.getCenter(find.text('上滑编辑')));
      await tester.pump();
      expect(find.text('松开编辑'), findsOneWidget);
      await edit.up();
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(field).controller!.text, '草稿你好你好');
      expect(tester.testTextInput.isVisible, isTrue);
      expect(find.text('按住说话'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    },
  );

  for (final recover in [true, false]) {
    testWidgets(
      'Only a deliberate release sends one voice turn (interruption: $recover)',
      (tester) async {
        await openChat(tester);
        final pc = tester
            .widgetList<ListenableBuilder>(find.byType(ListenableBuilder))
            .map((w) => w.listenable)
            .whereType<Computer>()
            .first;
        pc.ready = true;
        final messenger = tester.binding.defaultBinaryMessenger;
        late Completer<String?> pending;
        var interrupted = false;
        messenger.setMockMethodCallHandler(localInput, (call) async {
          if (call.method == 'listen') {
            pending = Completer<String?>();
            return pending.future;
          }
          if (interrupted) {
            pending.completeError(
              PlatformException(code: 'speech', details: '已恢复的前半句'),
            );
          } else {
            pending.complete(call.method == 'finish' ? '发送测试' : null);
          }
          return null;
        });
        addTearDown(() => messenger.setMockMethodCallHandler(localInput, null));
        await tester.tap(find.byTooltip('切换到语音模式'));
        await tester.pumpAndSettle();
        Future<TestGesture> hold() async {
          final gesture = await tester.startGesture(
            tester.getCenter(find.text('按住说话')),
          );
          await messenger.handlePlatformMessage(
            localInput.name,
            localInput.codec.encodeMethodCall(const MethodCall('recording')),
            (_) {},
          );
          await tester.pump();
          expect(find.text('松开发送'), findsOneWidget);
          return gesture;
        }

        final cancel = await hold();
        await cancel.cancel();
        await tester.pumpAndSettle();
        expect(pc.turns, isEmpty);
        if (recover) {
          interrupted = true;
          final partial = await hold();
          await partial.up();
          await tester.pumpAndSettle();
          expect(pc.turns, isEmpty);
          expect(find.text('已恢复的前半句'), findsOneWidget);
        } else {
          final timed = await hold();
          pending.complete('提前结束');
          await tester.pumpAndSettle();
          await timed.up();
          expect(pc.turns, isEmpty);
        }
        await tester.tap(find.byTooltip('切换到文字模式'));
        await tester.pumpAndSettle();
        await tester.enterText(find.byType(TextField), '');
        await tester.tap(find.byTooltip('切换到语音模式'));
        await tester.pumpAndSettle();
        interrupted = false;
        final release = await hold();
        await release.up();
        await tester.pump();
        expect(pc.turns.single.prompt, '发送测试');
        await tester.pumpWidget(const SizedBox());
      },
    );
  }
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
