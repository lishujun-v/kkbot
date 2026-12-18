import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';
import 'package:kkbot_mobile/task_alerts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Computer pc;
  late TaskAlerts alerts;
  late Turn turn;
  final calls = <MethodCall>[];
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    calls.clear();
    messenger.setMockMethodCallHandler(TaskAlerts.channel, (call) async {
      calls.add(call);
      return null;
    });
    pc = Computer()..target = {'pin': 'pc', 'watchTask': 'one'};
    turn = Turn('one', 'private');
    pc.turns.add(turn);
    alerts = TaskAlerts(pc, () {});
  });
  tearDown(() {
    alerts.dispose();
    pc.dispose();
    messenger.setMockMethodCallHandler(TaskAlerts.channel, null);
  });
  test(
    'remote registration is opt-in, ephemeral and scoped to computer',
    () async {
      pc.ready = true;
      pc.push.connect('development');
      expect(calls, isEmpty);
      expect(await pc.push.configure(true), isNotNull);
      expect(pc.push.enabled, isFalse);
      final token = 'ab' * 32;
      messenger.setMockMethodCallHandler(TaskAlerts.channel, (call) async {
        expect(call.arguments, 'development');
        return token;
      });
      expect(await pc.push.configure(true), isNull);
      expect(pc.push.token, token);
      expect(pc.target!.values, isNot(contains(token)));
      pc.push.disconnect();
      expect(pc.push.token, isNull);
      expect(pc.push.enabled, isTrue);
      expect(await pc.push.configure(false), isNull);
      expect(pc.push.enabled, isFalse);
    },
  );
  testWidgets('remote task keeps unread without duplicate local notification', (
    tester,
  ) async {
    pc.target!
      ..['localAlerts'] = true
      ..['remoteTask'] = turn.id;
    alerts.view(0, false);
    turn
      ..done = true
      ..outcome = 'completed';
    alerts.update();
    await tester.pump();
    expect(alerts.unread, '任务已完成');
    expect(calls, isEmpty);
  });
  testWidgets('completion is seen once and history does not notify', (
    tester,
  ) async {
    alerts.view(2, true);
    turn
      ..done = true
      ..outcome = 'completed';
    alerts.update();
    await tester.pump();
    expect(alerts.unread, '任务已完成');
    alerts.view(0, true);
    alerts.view(3, true);
    alerts.update();
    await tester.pump();
    expect(alerts.unread, isNull);
    expect(calls.where((c) => c.method == 'show'), isEmpty);
  });
  testWidgets('replay and desktop resolution suppress obsolete questions', (
    tester,
  ) async {
    alerts.view(3, true);
    turn.pending['q'] = {'type': 'user_question'};
    alerts.update();
    turn.pending.clear();
    alerts.update();
    await tester.pump(const Duration(seconds: 1));
    expect(alerts.unread, isNull);
    turn.pending['a'] = {'type': 'approval_request'};
    alerts.update();
    pc.target = Data.of(pc.target!);
    alerts.update();
    await tester.pump(const Duration(seconds: 1));
    expect(alerts.unread, '有任务等待审批');
    turn.pending.clear();
    alerts.update();
    expect(alerts.unread, isNull);
  });
  testWidgets('notifications require opt in and never include task data', (
    tester,
  ) async {
    alerts.view(0, false);
    turn.pending['q'] = {'type': 'user_question'};
    alerts.update();
    await tester.pump(const Duration(seconds: 1));
    expect(alerts.unread, '有任务等待你回答');
    expect(calls, isEmpty);
    pc.target!['localAlerts'] = true;
    turn
      ..done = true
      ..outcome = 'failed';
    alerts.update();
    await tester.pump();
    expect(calls.single.method, 'show');
    expect(calls.single.arguments, isNull);
    expect(alerts.unread, '任务未完成');
    alerts.view(0, true);
    expect(alerts.unread, isNull);
  });
  testWidgets('switching desktops cancels a pending alert', (tester) async {
    alerts.view(2, true);
    turn.pending['q'] = {'type': 'user_question'};
    alerts.update();
    pc.target = {'pin': 'other'};
    pc.turns.clear();
    alerts.update();
    await tester.pump(const Duration(seconds: 1));
    expect(alerts.unread, isNull);
    expect(pc.target, {'pin': 'other'});
  });
}
