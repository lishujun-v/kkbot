import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/link.dart';

Future<void> until(bool Function() ready) async {
  for (var i = 0; i < 200; i++) {
    if (ready()) return;
    await Future<void>.delayed(const Duration(milliseconds: 30));
  }
  fail('Timeout waiting for desktop');
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const python = String.fromEnvironment('KKBOT_PYTHON');
  test(
    'Flutter to desktop TLS, proof, resume, cancel',
    () async {
      FlutterSecureStorage.setMockInitialValues({});
      final server = await Process.start(
        python,
        ['test/desktop_fixture.py'],
        environment: {'PYTHONPATH': '..'},
      );
      server.stderr.listen(stderr.add);
      final lines = StreamIterator(
        server.stdout.transform(utf8.decoder).transform(const LineSplitter()),
      );
      final pc = Computer();
      addTearDown(() async {
        if (!pc.disposed) pc.dispose();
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
      await expectLater(
        pinnedSocket({...info, 'pin': '0' * 64}),
        throwsA(isA<HandshakeException>()),
      );
      unawaited(pc.connect(info));
      expect(await lines.moveNext(), isTrue);
      await until(() => pc.code.isNotEmpty);
      expect(pc.code, lines.current);
      server.stdin.writeln('confirm');
      await until(() => pc.ready);
      final tasks = await pc.catalog.read('tasks', {});
      final task = (tasks['active'] as List).single;
      expect(task['preview'], '电脑发起的任务');
      expect(task['status'], 'running');
      Future<Data> schedule(String action, [Data fields = const {}]) =>
          pc.catalog.read('schedules', {'action': action, ...fields});
      final definition = {
        'prompt': '手机创建的定时任务',
        'next_at': DateTime.now().millisecondsSinceEpoch / 1000 + 3600,
        'interval_seconds': 120,
      };
      expect((await schedule('create', definition))['status'], 'ok');
      final jobs = await schedule('list', {'after': ''});
      final job = (jobs['items'] as List).single['id'];
      expect(
        (await schedule('detail', {'job': job}))['item']['prompt'],
        definition['prompt'],
      );
      expect((await schedule('run', {'job': job}))['status'], 'ok');
      Data? result;
      for (var i = 0; i < 30 && result == null; i++) {
        final detail = (await schedule('detail', {'job': job}))['item'] as Data;
        if (detail['last_result'] == 'response') result = detail;
        await Future<void>.delayed(const Duration(milliseconds: 40));
      }
      expect(result?['enabled'], 1);
      expect(result?['next_at'], definition['next_at']);
      expect((await schedule('delete', {'job': job}))['status'], 'ok');
      final notes = await pc.catalog.read('knowledge', {'query': '编码'});
      final node = notes['items'].single['node'];
      expect(
        (await pc.catalog.read('knowledge', {'node': node}))['content'],
        '编码器用于特征提取',
      );
      final root = await pc.catalog.read('directory', {});
      expect(
        (root['items'] as List).any((item) => item['name'] == '测试'),
        isTrue,
      );
      await expectLater(
        pc.catalog.read('directory', {
          'parts': ['..'],
        }),
        throwsStateError,
      );
      final folder = await pc.catalog.read('directory', {
        'parts': ['测试'],
      });
      final revision = folder['items'].single['revision'];
      expect(
        utf8.decode(await pc.files.workspace(['测试', '说明.md'], revision)),
        'example',
      );
      await expectLater(
        pc.files.workspace(['测试', '说明.md'], 'old'),
        throwsA(isA<FileChanged>()),
      );
      final option = await pc.catalog.read('run_options', {});
      expect(option['models'].single['id'], 'selected');
      final folders = await pc.catalog.read('workspaces', {});
      expect(folders['items'].any((row) => row['name'] == '测试'), isTrue);
      final saved = await pc.catalog.read('knowledge_import', {
        'content': '手机笔记',
      });
      expect(saved['created'], isTrue);
      expect(
        (await pc.catalog.read('knowledge', {
          'node': saved['node'],
        }))['content'],
        '手机笔记',
      );
      await pc.submit(
        'hello',
        model: 'selected',
        taskMode: 'research',
        workspace: ['测试'],
      );
      await until(() => pc.latest!.text == '你好');
      expect(pc.busy, isTrue);
      await until(() => !pc.busy);
      expect(pc.latest!.text, '你好，手机');
      expect(pc.latest!.phase, isEmpty);
      final phases = <String>{};
      void recordPhase() => phases.add(pc.latest!.liveStatus);
      pc.addListener(recordPhase);
      await pc.submit('resume');
      await until(() => pc.latest!.text == '你好');
      pc.removeListener(recordPhase);
      expect(
        phases,
        containsAll(['正在制定计划…', '正在等待模型响应…', '模型请求失败，正在重试…', '正在处理任务…']),
      );
      pc.foreground();
      expect(pc.ready, isTrue);
      unawaited(pc.connect(pc.target!));
      await until(() => pc.ready && !pc.busy);
      expect(pc.latest!.text, '你好，手机');
      expect(pc.canApprove, isTrue);
      expect(pc.canAutoRun, isTrue);
      pc.nextMode = ExecutionMode.auto;
      await pc.submit('auto task');
      await until(() => !pc.busy);
      expect(pc.latest!.text, '自动模式已执行');
      expect(pc.nextMode, ExecutionMode.auto);
      await pc.submit('auto followup');
      await until(() => !pc.busy);
      expect(pc.latest!.text, '自动模式已执行');
      pc.nextMode = ExecutionMode.ask;
      await pc.submit('workflow');
      await until(() => pc.latest!.pending.isNotEmpty);
      final question = pc.latest!.pending.values.single;
      expect(question['question'], '选择内容');
      unawaited(pc.connect(pc.target!));
      await until(() => pc.ready && pc.latest!.phase == '执行中');
      pc.respond(question, ['图', '文']);
      await until(
        () => pc.latest!.pending.values.any((r) => r['command'] == 'pwd'),
      );
      pc.respond(pc.latest!.pending.values.single, false);
      await until(() => !pc.busy);
      expect(pc.latest!.text, '图文False');
      expect(pc.nextMode, ExecutionMode.ask);
      pc.history.list();
      await until(() => !pc.history.loading);
      final first = pc.history.threads.single['message'];
      pc.history.fresh();
      expect(pc.nextMode, ExecutionMode.safe);
      expect(pc.turns, isEmpty);
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      final calls = <String>[];
      messenger.setMockMethodCallHandler(ApprovalAuth.channel, (call) async {
        calls.add(call.method);
        return true;
      });
      addTearDown(
        () => messenger.setMockMethodCallHandler(ApprovalAuth.channel, null),
      );
      expect(await pc.auth.verify('enable'), isNull);
      await pc.submit('new conversation');
      await until(() => !pc.busy);
      pc.nextMode = ExecutionMode.ask;
      await pc.submit('workflow');
      await until(() => pc.latest!.pending.isNotEmpty);
      await pc.respond(pc.latest!.pending.values.single, ['图']);
      await until(
        () => pc.latest!.pending.values.any((r) => r['command'] == 'pwd'),
      );
      expect(await pc.respond(pc.latest!.pending.values.single, true), isNull);
      await until(() => !pc.busy);
      expect(pc.latest!.text, '图True');
      expect(calls, ['enable', 'approve']);
      await until(() => !pc.busy);
      pc.history.list();
      await until(() => !pc.history.loading);
      expect(pc.history.threads.length, 2);
      pc.history.open(first);
      await until(() => !pc.history.loading);
      expect(pc.turns.map((t) => t.prompt), [
        'hello',
        'resume',
        'auto task',
        'auto followup',
        'workflow',
      ]);
      expect(pc.latest!.text, '图文False');
      await pc.submit('continue conversation');
      await until(() => !pc.busy);
      pc.history.open(first);
      await until(() => !pc.history.loading);
      expect(pc.turns.length, 6);
      expect(pc.latest!.prompt, 'continue conversation');
      expect(pc.latest!.text, '你好，手机');
      final reconnect = {
        ...pc.target!,
        'routes': {
          ...pc.target!['routes'] as Data,
          'remote': {'url': 'https://127.0.0.1/signal'},
        },
      };
      final dialStatuses = <String>[];
      void recordDial() {
        if (pc.status.startsWith('正在连接') &&
            pc.status != dialStatuses.lastOrNull) {
          dialStatuses.add(pc.status);
        }
      }

      pc.addListener(recordDial);
      unawaited(pc.connect(reconnect));
      await until(() => pc.ready);
      pc.removeListener(recordDial);
      expect(dialStatuses, ['正在连接 · 加密中继', '正在连接 · 局域网']);
      pc.dispose();
      final restored = Computer();
      addTearDown(() {
        if (!restored.disposed) restored.dispose();
      });
      unawaited(restored.restore());
      await until(
        () => restored.ready && !restored.busy && !restored.history.loading,
      );
      expect(restored.turns.length, 6);
      expect(restored.auth.enabled, isTrue);
      expect(restored.latest!.text, '你好，手机');
      final bytes = Uint8List(65537)..fillRange(0, 65537, 97);
      final digest = await restored.files.upload('样本.txt', bytes);
      await restored.submit('transfer', attachment: digest, name: '样本.txt');
      await until(() => !restored.busy);
      expect(restored.latest!.text, '[下载](<结果.txt>)');
      final mid = restored.latest!.id;
      final files = await restored.files.list(mid);
      expect(files.single['name'], '结果.txt');
      expect(await restored.files.download(mid, files.single['file']), bytes);
      await restored.submit('stop');
      await until(() => restored.latest!.text == '你好');
      restored.stop();
      await until(() => !restored.busy);
      expect(restored.latest!.text, '任务已停止');

      Future<Data> readPacket() async {
        expect(
          await lines.moveNext().timeout(const Duration(seconds: 16)),
          isTrue,
        );
        return jsonDecode(lines.current) as Data;
      }

      Future<void> reconnectPhone() async {
        unawaited(restored.connect(restored.target!));
        await until(() => restored.ready);
      }

      final sending = restored.submit(
        'loss:first',
        model: 'selected',
        workspace: ['测试'],
      );
      await restored.submit('loss:first');
      await sending;
      final firstPacket = await readPacket();
      expect(firstPacket['message'], restored.latest!.id);
      // No explicit disconnect: missing receipt must trigger the lookup.
      expect(await readPacket(), firstPacket);
      await until(() => !restored.busy);
      expect(restored.latest!.outcome, 'completed');

      await restored.submit('loss:ack');
      expect((await readPacket())['prompt'], 'loss:ack');
      await reconnectPhone();
      await until(() => !restored.busy);
      expect(restored.latest!.outcome, 'completed');

      await restored.submit('loss:both');
      final lost = await readPacket();
      expect(lost['prompt'], 'loss:both');
      await reconnectPhone();
      expect(await readPacket(), lost);
      await reconnectPhone();
      await until(() => !restored.busy);
      expect(restored.latest!.outcome, 'unknown');
      await reconnectPhone();

      for (final kind in ['attachment', 'auto', 'ask']) {
        if (kind == 'auto') restored.nextMode = ExecutionMode.auto;
        if (kind == 'ask') restored.nextMode = ExecutionMode.ask;
        await restored.submit(
          'loss:$kind',
          attachment: kind == 'attachment' ? digest : null,
        );
        expect((await readPacket())['prompt'], 'loss:$kind');
        await reconnectPhone();
        await until(() => !restored.busy);
        expect(restored.latest!.outcome, 'unknown');
      }
      restored.nextMode = ExecutionMode.safe;
      await restored.submit('loss:cold');
      expect((await readPacket())['prompt'], 'loss:cold');
      restored.dispose();
      final cold = Computer();
      addTearDown(cold.dispose);
      await cold.restore();
      await until(() => cold.ready && !cold.busy);
      expect(cold.latest!.outcome, 'unknown');
      server.stdin.writeln('counts');
      expect(await readPacket(), {'loss:first': 1, 'loss:ack': 1});
    },
    skip: python.isEmpty
        ? 'Pass KKBOT_PYTHON to run the desktop fixture'
        : false,
  );
}
