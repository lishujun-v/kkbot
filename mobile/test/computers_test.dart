import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';
import 'desktop_test.dart' show until;

const python = String.fromEnvironment('KKBOT_PYTHON');

Future<Data> pair(Computer pc) async {
  final server = await Process.start(
    python,
    ['test/desktop_fixture.py'],
    environment: {'PYTHONPATH': '..'},
  );
  server.stderr.listen(stderr.add);
  final lines = StreamIterator(
    server.stdout.transform(utf8.decoder).transform(const LineSplitter()),
  );
  addTearDown(() async {
    await server.stdin.close();
    await lines.cancel();
    await server.exitCode.timeout(
      const Duration(seconds: 3),
      onTimeout: () {
        server.kill();
        return -1;
      },
    );
  });
  expect(await lines.moveNext(), isTrue);
  final info = jsonDecode(lines.current) as Data;
  unawaited(pc.connect(info));
  expect(await lines.moveNext(), isTrue);
  await until(() => pc.code.isNotEmpty);
  expect(pc.code, lines.current);
  server.stdin.writeln('confirm');
  await until(() => pc.ready);
  return pc.target!;
}

void main() {
  test(
    'legacy keychain, two independent desktops, failed pairing and removal',
    () async {
      FlutterSecureStorage.setMockInitialValues({});
      final old = Computer();
      final a = await pair(old);
      await old.submit('电脑甲');
      await until(() => !old.busy);
      old.dispose();
      FlutterSecureStorage.setMockInitialValues({
        Computer.storageKey: jsonEncode(a),
      });
      final pc = Computer();
      addTearDown(pc.dispose);
      await pc.restore();
      await until(() => pc.ready && !pc.busy && !pc.history.loading);
      expect(pc.latest!.prompt, '电脑甲');
      await pc.rename('办公室');
      pc.nextMode = ExecutionMode.ask;
      final b = await pair(pc);
      expect(b['seed'], isNot(a['seed']));
      expect(pc.turns, isEmpty);
      expect(pc.nextMode, ExecutionMode.safe);
      expect(pc.history.anchor, isNull);
      expect(pc.computers.length, 2);
      await pc.submit('电脑乙');
      await until(() => !pc.busy);
      await pc.connect({...b, 'pin': '0' * 64, 'token': 'a' * 48});
      expect(pc.previous, b['pin']);
      expect(pc.computers.length, 2);
      expect(pc.canApprove || pc.files.allowed || pc.canStop, isFalse);
      await pc.select(a['pin']);
      await until(() => pc.ready && !pc.busy && !pc.history.loading);
      expect(pc.turns.single.prompt, '电脑甲');
      expect(computerLabel(pc.target!), '办公室');
      await pc.forget();
      await until(() => pc.ready && !pc.busy && !pc.history.loading);
      expect(pc.turns.single.prompt, '电脑乙');
      expect(pc.computers.keys.single, b['pin']);
      await pc.forget();
      expect(await Computer.storage.read(key: Computer.storageKey), isNull);
    },
    skip: python.isEmpty,
  );
}
