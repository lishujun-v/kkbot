import 'dart:async';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late Computer pc;
  late Data request;
  late Completer<bool> result;
  late List<String> calls;
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    result = Completer<bool>();
    calls = [];
    messenger.setMockMethodCallHandler(ApprovalAuth.channel, (call) {
      calls.add(call.method);
      return result.future;
    });
    request = {'type': 'approval_request', 'request_id': 'r', 'command': 'pwd'};
    pc = Computer()
      ..ready = true
      ..canApprove = true
      ..target = {'pin': 'first', 'biometricApproval': true};
    pc.turns.add(Turn('one', 'test')..pending['r'] = request);
  });
  tearDown(() {
    messenger.setMockMethodCallHandler(ApprovalAuth.channel, null);
    pc.dispose();
  });
  test('cancelled disable retains guard', () async {
    result.complete(false);
    expect(await pc.auth.verify('disable'), isNotNull);
    expect(pc.auth.enabled, isTrue);
    expect(calls, ['disable']);
  });
  for (final change in [
    'resolved',
    'switched',
    'background',
    'revoked',
    'cancelled',
    'replaced',
  ]) {
    test('approval blocked when $change', () async {
      final pending = pc.respond(request, true);
      expect(pc.auth.busy, isTrue);
      expect(await pc.respond(request, true), isNotNull);
      switch (change) {
        case 'resolved':
          pc.latest!.pending.clear();
        case 'switched':
          pc.target = {'pin': 'second'};
        case 'background':
          pc.auth.background();
        case 'revoked':
          pc.canApprove = false;
        case 'replaced':
          pc.latest!.pending['r'] = Data.of(request);
      }
      result.complete(change != 'cancelled');
      expect(await pending, isNotNull);
      expect(pc.auth.busy, isFalse);
      expect(pc.latest!.sending, isEmpty);
      expect(calls, ['approve']);
    });
  }
}
