import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data' show BytesBuilder;
import 'package:crypto/crypto.dart';
import 'package:cryptography/cryptography.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'package:flutter/services.dart' show MethodChannel;
import 'connection_error.dart';
import 'usb.dart';
import 'remote.dart';
import 'tunnel.dart';

part 'approval_auth.dart';
part 'push.dart';
part 'catalog.dart';
part 'history.dart';
part 'computers.dart';
part 'transfers.dart';

typedef Data = Map<String, dynamic>;

enum ExecutionMode {
  safe('安全模式'),
  ask('授权模式'),
  auto('自动模式');

  const ExecutionMode(this.label);
  final String label;
}

String hex(List<int> data) =>
    data.map((n) => n.toRadixString(16).padLeft(2, '0')).join();
String randomId() {
  final rng = Random.secure();
  return hex(List.generate(16, (_) => rng.nextInt(256)));
}

Data invitation(String raw) {
  final d = jsonDecode(raw) as Data;
  final usb = d['host'] == 'usb';
  final addr = InternetAddress.tryParse(d['host'] as String);
  if (usb) {
    if (d['port'] != usbPort) throw const FormatException();
  } else {
    if (addr == null ||
        addr.type != InternetAddressType.IPv4 ||
        addr.address != d['host']) {
      throw const FormatException();
    }
    final b = addr.rawAddress;
    if (!(b[0] == 10 ||
        b[0] == 192 && b[1] == 168 ||
        b[0] == 172 && b[1] >= 16 && b[1] <= 31)) {
      throw const FormatException();
    }
  }
  if (d['v'] != 1 ||
      d['port'] is! int ||
      d['port'] < 1 ||
      d['port'] > 65535 ||
      !RegExp(r'^[0-9a-f]{64}$').hasMatch(d['pin']) ||
      !RegExp(r'^[0-9a-f]{48}$').hasMatch(d['token']) ||
      d['expires'] is! int ||
      d['expires'] * 1000 <= DateTime.now().millisecondsSinceEpoch) {
    throw const FormatException();
  }
  return {
    for (final k in ['v', 'host', 'port', 'pin', 'token', 'expires']) k: d[k],
  };
}

Future<SecureSocket> pinnedSocket(
  Data target, {
  UsbReceiver? receiver,
  bool fallback = false,
}) async {
  bool matches(X509Certificate cert) =>
      sha256.convert(cert.der).toString() == target['pin'];
  final context = SecurityContext(withTrustedRoots: false);
  final socket = target['host'] == 'usb'
      ? await (receiver ?? UsbReceiver()).accept(
          context,
          matches,
          fallback: fallback,
        )
      : await SecureSocket.connect(
          target['host'],
          target['port'],
          context: context,
          onBadCertificate: matches,
          timeout: Duration(seconds: fallback ? 3 : 8),
        );
  if (socket.peerCertificate == null || !matches(socket.peerCertificate!)) {
    socket.destroy();
    throw const HandshakeException('电脑证书不一致');
  }
  return socket;
}

class Turn {
  Turn(this.id, this.prompt, {String? input}) : input = input ?? prompt;
  final String id, prompt, input;
  String text = '', phase = '正在发送';
  String? run;
  // Only a live, unacknowledged send can be retried. Never rebuild it from history.
  ({Data packet, String pin, String seed, DateTime until})? _retryPacket;
  bool _checking = false, _stopped = false;
  int cursor = 0;
  bool done = false;
  String get liveStatus {
    if (_stopped) return '正在停止任务…';
    if (pending.isNotEmpty) {
      return pending.values.first['type'] == 'user_question'
          ? '等待你的回答…'
          : '等待授权…';
    }
    return switch (phase) {
      '排队中' => '等待执行…',
      '执行中' => '正在处理任务…',
      _ => phase,
    };
  }

  String? outcome;
  Turn.fromHistory(Data row)
    : id = row['message'],
      prompt = row['prompt'],
      input = row['input'] ?? row['prompt'] {
    done = !['running', 'queued'].contains(row['status']);
    if (!done) return;
    outcome = row['status'];
    phase = '';
    text = row['text'] ?? (outcome == 'cancelled' ? '任务已停止' : '任务中断或未完成');
  }
  final pending = <String, Data>{};
  final sending = <String>{};
  final errors = <String>{};
}

class Computer extends ChangeNotifier {
  static const storage = FlutterSecureStorage();
  static const storageKey = 'kkbot.lan.v1';
  Data? target;
  String status = '尚未连接', code = '';
  bool ready = false, canStop = false, disposed = false;
  bool canApprove = false, canAutoRun = false;
  ExecutionMode nextMode = ExecutionMode.safe;
  bool allowsMode(ExecutionMode mode) => switch (mode) {
    ExecutionMode.safe => true,
    ExecutionMode.ask => canApprove,
    ExecutionMode.auto => canAutoRun,
  };
  SecureSocket? _socket;
  RemoteLink? _remote;
  TlsRelay? _relay;
  String path = '';
  UsbReceiver? _usb;
  Timer? _retry, _ping, _receipt, _probe;
  int _epoch = 0;
  late final push = TaskPush(this);
  late final auth = ApprovalAuth(this);
  late final catalog = Catalog(this);
  late final files = Transfers(this);
  late final history = ConversationHistory(this);
  void _changed() {
    if (!disposed) notifyListeners();
  }

  void _resume() {
    final t = latest!;
    t._checking = true;
    if (t.run == null) t.phase = '正在核对送达状态';
    _send({'type': 'resume', 'message': t.id, 'after': t.cursor});
    _changed();
  }

  void _deliver(Turn t, Data packet) {
    t._checking = false;
    _receipt?.cancel();
    // A timeout only initiates a lookup on a fresh connection, never a run.
    _receipt = Timer(const Duration(seconds: 12), () {
      if (ready && latest == t && !t.done && t.run == null) {
        unawaited(connect(target!));
      }
    });
    try {
      _send(packet);
    } catch (_) {
      unawaited(connect(target!));
    }
  }

  final turns = <Turn>[];
  Turn? get latest => turns.lastOrNull;
  bool _canRetry = false;
  bool get canRetry =>
      _canRetry &&
      (target?['expires'] ?? 0) * 1000 > DateTime.now().millisecondsSinceEpoch;
  void retryInvitation() {
    if (canRetry) {
      unawaited(connect(target!));
    } else {
      _status('二维码已过期，请重新扫码');
    }
  }

  bool get busy => latest?.done == false;

  final _book = _Computers();
  Map<String, String> get computers =>
      _book._entries.map((pin, row) => MapEntry(pin, computerLabel(row)));
  String? get previous => _book.active;
  bool changing = false;

  Future<void> restore() async {
    changing = true;
    try {
      await _book.load();
      if (!disposed && previous != null) _activate(previous!);
    } catch (_) {
      if (!disposed) _status('无法读取设备，请检查手机钥匙串');
    } finally {
      changing = false;
      _changed();
    }
  }

  void _reset() {
    _disconnect();
    canAutoRun = canApprove = canStop = false;
    nextMode = ExecutionMode.safe;
    history.reset();
    turns.clear();
    target = null;
  }

  void _activate(String pin) {
    _reset();
    final saved = Data.of(_book._entries[pin]!);
    if (saved['last'] != null) {
      history.anchor = saved.containsKey('thread')
          ? saved['thread']
          : saved['last'];
      turns.add(Turn(saved['last'], saved['prompt'], input: saved['input']));
    }
    unawaited(connect(saved));
  }

  Future<void> select(String pin) async {
    if (changing || !_book._entries.containsKey(pin)) return;
    _reset();
    changing = true;
    _status('正在切换电脑');
    try {
      await _book._tail;
      if (disposed) return;
      await _book.update(pin, _book._entries[pin]!);
      if (!disposed) _activate(pin);
    } catch (_) {
      if (!disposed) _status('切换失败，请重试');
    } finally {
      changing = false;
      _changed();
    }
  }

  Future<void> setLocalAlerts(bool enabled) async {
    final row = target!;
    final old = row['localAlerts'];
    row['localAlerts'] = enabled;
    try {
      await save();
    } catch (_) {
      row['localAlerts'] = old;
      rethrow;
    } finally {
      _changed();
    }
  }

  Future<void> rename(String name) async {
    final row = target!;
    final value = name.trim();
    if (value.isEmpty || row.containsKey('token')) return;
    row['alias'] = value;
    await save();
    _changed();
  }

  void _status(String value) {
    status = value;
    if (!disposed) notifyListeners();
  }

  void _disconnect() {
    history.disconnect();
    files.disconnect();
    catalog.disconnect();
    push.disconnect();
    _epoch++;
    _canRetry = false;
    _ping?.cancel();
    _receipt?.cancel();
    _probe?.cancel();
    latest?._checking = false;
    _retry?.cancel();
    _usb?.cancel();
    _usb = null;
    _relay?.close();
    _relay = null;
    _remote?.close();
    _remote = null;
    _socket?.destroy();
    _socket = null;
    ready = false;
    latest?.sending.clear();
    code = '';
  }

  void _send(Data data) {
    final bytes = utf8.encode('${jsonEncode(data)}\n');
    if (_remote != null) {
      _remote!.add(bytes);
    } else {
      _socket!.add(bytes);
    }
  }

  Future<Stream<List<int>>> _dial(Data info, int epoch) async {
    final routes = info.containsKey('token') ? null : info['routes'] as Data?;
    final remote = routes?['remote'] as Data?;
    const forceTurn = bool.fromEnvironment('KKBOT_RELAY_ONLY');
    const tlsOnly = bool.fromEnvironment('KKBOT_TLS_ONLY');
    final hosts = <String>{
      if (remote != null && (!forceTurn || tlsOnly)) 'relay',
      if (routes?['usb'] == true && Platform.isIOS) 'usb',
      if (routes?['lan'] != null) routes!['lan'],
      if (routes == null || (routes['usb'] != true && routes['lan'] == null))
        info['host'],
      if (remote != null && !tlsOnly) 'rtc',
    };
    for (final host in hosts) {
      if (epoch != _epoch) throw const SocketException('cancelled');
      path = switch (host) {
        'relay' => '加密中继',
        'rtc' => 'WebRTC',
        'usb' => 'USB',
        _ => '局域网',
      };
      _status('正在连接 · $path');
      if (epoch != _epoch) throw const SocketException('cancelled');
      final relay = host == 'relay' ? (_relay = TlsRelay()) : null;
      final link = host == 'rtc' ? (_remote = RemoteLink()) : null;
      final receiver = host == 'usb' ? (_usb = UsbReceiver()) : null;
      try {
        if (link != null) {
          await link
              .dial(remote!, randomId())
              .timeout(const Duration(seconds: 18));
          if (epoch != _epoch || link.closed) {
            throw const SocketException('WebRTC unavailable');
          }
          return link.input.stream;
        }
        final destination = {...info, 'host': host};
        if (relay != null) {
          destination['port'] = await relay
              .open(remote!)
              .timeout(const Duration(seconds: 8));
          destination['host'] = '127.0.0.1';
          if (epoch != _epoch) throw const SocketException('cancelled');
        }
        final socket = await pinnedSocket(
          destination,
          receiver: receiver,
          fallback: relay != null || host != hosts.last,
        );
        if (epoch != _epoch) {
          socket.destroy();
          throw const SocketException('cancelled');
        }
        _socket = socket;
        return socket.cast<List<int>>();
      } catch (_) {
        relay?.close();
        link?.close();
        receiver?.cancel();
        if (epoch != _epoch || host == hosts.last) rethrow;
        _relay = null;
        _remote = null;
        _usb = null;
      }
    }
    throw const SocketException('offline');
  }

  Future<void> save() => _book.update(target!['pin'], target!);

  Future<void> connect(Data info) async {
    final pairing = info.containsKey('token');
    if (pairing) {
      _reset();
    } else {
      _disconnect();
    }
    final epoch = _epoch;
    target = info;
    var retry = !pairing;
    var stage = LinkStage.network;
    var retryScan = false;
    try {
      final bytes = await _dial(info, epoch);
      if (epoch != _epoch) return;
      stage = LinkStage.handshake;
      String? expected;
      final stream = bytes
          .transform(utf8.decoder)
          .transform(const LineSplitter());
      await for (final line in stream.timeout(
        Duration(seconds: pairing ? 130 : 65),
      )) {
        if (epoch != _epoch) return;
        final data = jsonDecode(line) as Data;
        switch (data['type']) {
          case 'challenge':
            stage = LinkStage.identity;
            final algo = Ed25519();
            final pair = pairing
                ? await algo.newKeyPair()
                : await algo.newKeyPairFromSeed(base64Decode(info['seed']));
            final key = hex((await pair.extractPublicKey()).bytes);
            final proof = utf8.encode(
              "kkbot/1|${data['challenge']}|$key|${info['token'] ?? ''}",
            );
            expected =
                (int.parse(
                          sha256.convert(proof).toString().substring(0, 8),
                          radix: 16,
                        ) %
                        1000000)
                    .toString()
                    .padLeft(6, "0");
            final sig = await algo.sign(proof, keyPair: pair);
            info['seed'] = base64Encode(await pair.extractPrivateKeyBytes());
            if (epoch != _epoch) return;
            _send({
              'id': key,
              'signature': base64Encode(sig.bytes),
              'token': info['token'] ?? '',
              'name': Platform.isIOS ? 'iPhone' : 'Android',
            });
          case 'confirm':
            if (expected == null || data['code'] != expected) {
              throw const HandshakeException();
            }
            stage = LinkStage.confirmation;
            code = data['code'];
            _status('请核对电脑上的数字并确认');
          case 'denied':
            retry = false;
            _status('配对已失效或设备已撤销，请重新扫码');
            return;
          case 'ready':
            if (expected == null) throw const HandshakeException();
            stage = LinkStage.storage;
            final trusted = Data.of(info)
              ..['routes'] = data['routes']
              ..remove('token')
              ..remove('expires');
            final previous = _book._entries[info['pin']];
            final alias = previous?['alias'];
            if (previous?['biometricApproval'] == true) {
              trusted['biometricApproval'] = true;
            }
            if (alias != null) trusted['alias'] = alias;
            changing = true;
            try {
              await _book.update(info['pin'], trusted);
            } finally {
              changing = false;
            }
            if (epoch != _epoch) return;
            target = trusted;
            stage = LinkStage.session;
            retry = true;
            ready = true;
            push.connect(data['push']);
            canStop = data['stop'] == true;
            canApprove = data['approval'] == true;
            canAutoRun = data['auto_run'] == true;
            if (!allowsMode(nextMode)) nextMode = ExecutionMode.safe;
            code = '';
            _ping = Timer.periodic(
              const Duration(seconds: 20),
              (_) => _send({'type': 'ping'}),
            );
            catalog.configure(data);
            files.allowed = data['files'] == true;
            history.supported = data['history'] == true;
            _status('已连接 · $path');
            if (busy) _resume();
            if (turns.length == 1 && history.anchor != null) {
              history.open(history.anchor!, restoring: true);
            }
          case 'threads':
          case 'history':
          case 'history_error':
            if (ready) history.receive(data);
          case 'catalog':
            if (ready) catalog.receive(data);
          case 'file':
            if (ready) files.receive(data);
          case 'pong':
            _probe?.cancel();
            break;
          default:
            if (ready) _event(data);
        }
      }
      if (epoch == _epoch) {
        _status(pairing && !ready ? '配对超时，请重新扫码' : '电脑连接已断开');
      }
    } catch (error) {
      if (error is HandshakeException && path != 'WebRTC' ||
          stage == LinkStage.storage) {
        retry = false;
      }
      retryScan =
          pairing &&
          stage == LinkStage.network &&
          (error is SocketException || error is TimeoutException);
      if (epoch == _epoch) {
        _status(
          (path == 'WebRTC' || path == '加密中继') && stage == LinkStage.network
              ? '远程连接失败，正在重试。请确认电脑在线且互联已开启'
              : connectionMessage(error, stage, info['host']),
        );
      }
    } finally {
      if (epoch == _epoch) {
        _disconnect();
        _canRetry = retryScan;
        if (retry) {
          _retry = Timer(const Duration(seconds: 4), () => connect(target!));
        }
        if (!disposed) notifyListeners();
      }
    }
  }

  void _event(Data data) {
    final t = latest;
    if (t == null ||
        t.done ||
        data['message'] != null && data['message'] != t.id) {
      return;
    }
    if (data['type'] == 'unknown') {
      if (!t._checking || data['message'] != t.id) return;
      final retry = t._retryPacket;
      // Consume before writing. A second disconnect cannot replenish the budget.
      t._retryPacket = null;
      if (retry != null &&
          target?['pin'] == retry.pin &&
          target?['seed'] == retry.seed &&
          history.supported &&
          !t._stopped &&
          t.run == null &&
          t.cursor == 0 &&
          DateTime.now().isBefore(retry.until)) {
        t.phase = '电脑未收到，正在补发一次';
        _deliver(t, retry.packet);
        _changed();
        return;
      }
    }
    if (data['type'] == 'accepted') {
      if (data['message'] != t.id || data['run'] is! String) return;
      _receipt?.cancel();
      t._checking = false;
      t._retryPacket = null;
      t.run = data['run'];
      history.anchor = t.id;
      target!['thread'] = t.id;
    }
    if (data['run'] != null && t.run != data['run']) return;
    final int seq = data['seq'] ?? 0;
    if (seq > 0 && seq <= t.cursor) return;
    if (seq > 0) t.cursor = seq;
    switch (data['type']) {
      case 'accepted':
      case 'attached':
        if (t.cursor == 0) t.phase = '执行中';
      case 'started':
        t.phase = '执行中';
      case 'queued':
        t.phase = '排队中';
      case 'user_question':
      case 'approval_request':
        if (data['request_id'] is String) {
          t.pending[data['request_id']] = data;
        } else {
          t.phase = '请在电脑端处理请求';
        }
      case 'user_question_resolved':
      case 'approval_resolved':
        final id = data['request_id'];
        t.pending.remove(id);
        t.sending.remove(id);
        t.errors.remove(id);
        t.phase = '执行中';
      case 'user_answer_error':
      case 'approval_error':
        final id = data['request_id'];
        if (t.pending.containsKey(id)) {
          t.sending.remove(id);
          t.errors.add(id);
        }
      case 'progress':
        t.phase = data['label'] as String;
      case 'tool_start':
      case 'tool_result':
        t.phase = '执行中';
      case 'model_delta':
        t.phase = '执行中';
        t.text += data['text'] as String;
      case 'response':
      case 'failed':
      case 'error':
      case 'unknown':
      case 'cancelled':
      case 'interrupted':
        _receipt?.cancel();
        t._retryPacket = null;
        t.pending.clear();
        t.outcome = data['type'] == 'response' ? 'completed' : data['type'];
        t.done = true;
        t.phase = '';
        t.text =
            data['text'] ??
            switch (data['type']) {
              'cancelled' => '任务已停止',
              'unknown' when t.run == null => '电脑未找到这条消息，已停止自动发送',
              'interrupted' || 'unknown' => '电脑已接收，但无法恢复任务。请核对历史记录，未自动重发',
              _ => '任务失败，请在电脑端查看详情',
            };
    }
    notifyListeners();
  }

  Future<void> submit(
    String prompt, {
    String? attachment,
    String? name,
    String? model,
    String? taskMode,
    List<String>? workspace,
  }) async {
    if (!ready || busy || history.loading || prompt.trim().isEmpty) return;
    final mode = nextMode;
    if (!allowsMode(mode)) throw StateError('当前设备无权使用所选执行模式');
    final t = Turn(
      randomId(),
      name == null ? prompt : '$prompt\n📎 $name',
      input: prompt,
    );
    final pushToken = push.token;
    turns.add(t);
    final thread = history.anchor ?? 'new';
    target!['thread'] = history.anchor;
    target!
      ..remove('unreadTask')
      ..remove('unreadLabel')
      ..remove('notifiedRequest')
      ..['remoteTask'] = pushToken == null ? null : t.id
      ..['watchTask'] = t.id;
    target!['last'] = t.id;
    target!['prompt'] = t.prompt;
    target!['input'] = t.input;
    final packet = <String, dynamic>{
      'type': 'run',
      'message': t.id,
      'prompt': prompt,
      if (history.supported) 'thread': thread,
      'attachment': ?attachment,
      'push_token': ?pushToken,
      'model_id': ?model,
      'task_mode': ?taskMode,
      if (workspace != null) 'workspace': List<String>.of(workspace),
      if (mode != ExecutionMode.safe) 'execution_mode': mode.name,
    };
    final epoch = _epoch;
    final deadline = DateTime.now().add(const Duration(minutes: 1));
    final original = target!;
    final saved = save();
    notifyListeners();
    try {
      await saved;
    } catch (_) {
      t.done = true;
      t.text = '无法保存发送状态，请检查设备存储';
      if (!disposed) notifyListeners();
      return;
    }
    if (disposed || latest != t || t.done || t._stopped) return;
    if (mode == ExecutionMode.safe &&
        attachment == null &&
        packet.containsKey('thread')) {
      t._retryPacket = (
        packet: packet,
        pin: original['pin'],
        seed: original['seed'],
        until: deadline,
      );
    }
    if (epoch == _epoch) _deliver(t, packet);
  }

  Future<String?> respond(Data request, Object value) async {
    final t = latest;
    final String id = request['request_id'];
    final approval = request['type'] == 'approval_request';
    if (!ready ||
        t == null ||
        t.done ||
        t.pending[id] != request ||
        (approval && (!canApprove || value is! bool)) ||
        t.sending.contains(id)) {
      return null;
    }
    if (approval && value == true) {
      if (auth.busy) return '请先完成当前验证';
      if (auth.enabled) {
        final error = await auth.verify('approve');
        if (error != null) return error;
        if (disposed ||
            !ready ||
            !canApprove ||
            latest != t ||
            t.done ||
            t.pending[id] != request ||
            t.sending.contains(id)) {
          return '请求已变化，请重新确认';
        }
      }
    }
    t.sending.add(id);
    t.errors.remove(id);
    _send({
      'type': approval ? 'approval_decision' : 'user_answer',
      'message': t.id,
      'request_id': id,
      if (approval) 'approved': value else 'answer': value,
    });
    notifyListeners();
    return null;
  }

  void stop() {
    if (ready && busy && canStop) {
      latest!._stopped = true;
      latest!._retryPacket = null;
      if (latest!.run == null &&
          _receipt?.isActive != true &&
          !latest!._checking) {
        _event({'type': 'cancelled', 'message': latest!.id});
        return;
      }
      _send({'type': 'cancel', 'message': latest!.id});
      notifyListeners();
    }
  }

  void foreground() {
    if (target == null || target!.containsKey('token')) return;
    if (!ready) {
      unawaited(connect(target!));
      return;
    }
    if (_probe?.isActive == true) return;
    _probe = Timer(
      const Duration(seconds: 5),
      () => unawaited(connect(target!)),
    );
    try {
      _send({'type': 'ping'});
    } catch (_) {
      unawaited(connect(target!));
    }
  }

  Future<void> forget() async {
    if (changing || target == null) return;
    final row = target!;
    _reset();
    changing = true;
    _status('尚未连接');
    try {
      if (!row.containsKey('token')) await _book.update(row['pin'], null);
      if (!disposed && previous != null) _activate(previous!);
    } catch (_) {
      if (!disposed) _status('无法删除电脑，请重试');
    } finally {
      changing = false;
      _changed();
    }
  }

  @override
  void dispose() {
    disposed = true;
    _disconnect();
    super.dispose();
  }
}
