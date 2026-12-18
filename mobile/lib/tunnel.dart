import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';

/// Only TLS ciphertext crosses this bridge. The desktop certificate is pinned
/// by the same client as LAN connections, independently of the WSS server.
class TlsRelay {
  WebSocket? _ws;
  Socket? _bridge;
  bool _closed = false;

  void close() {
    _closed = true;
    _bridge?.destroy();
    _ws?.close();
  }

  Future<int> open(Map<String, dynamic> route) async {
    final uri = Uri.parse(route['url']);
    if (uri.scheme != 'wss' || uri.userInfo.isNotEmpty) {
      throw const FormatException();
    }
    final room = sha256.convert([
      ...utf8.encode('kkbot/tls/1/'),
      ...base64Decode(route['secret']),
    ]).toString();
    final ws = await WebSocket.connect(
      uri.toString(),
      compression: CompressionOptions.compressionOff,
    );
    if (_closed) {
      await ws.close();
      throw const SocketException('cancelled');
    }
    _ws = ws;
    ws.pingInterval = const Duration(seconds: 25);
    final listener = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final ready = Completer<void>();
    final accepted = listener.first.timeout(const Duration(seconds: 10));
    Future<void> transfer() async {
      try {
        final socket = await accepted;
        if (_closed) {
          socket.destroy();
          return;
        }
        _bridge = socket;
        await ws.addStream(socket.expandChunks());
      } catch (_) {
        // Closing either stream must release the other end too.
      } finally {
        close();
        await listener.close();
      }
    }

    unawaited(transfer());
    ws.listen(
      (frame) {
        if (!ready.isCompleted &&
            frame is String &&
            jsonDecode(frame)['tls'] == 1) {
          ready.complete();
        } else if (frame is List<int> && _bridge != null) {
          _bridge!.add(frame);
        } else {
          close();
        }
      },
      onError: (_) => close(),
      onDone: () {
        if (!ready.isCompleted) {
          ready.completeError(const SocketException('relay unavailable'));
        }
        close();
      },
    );
    ws.add(jsonEncode({'role': 'phone', 'mode': 'tls', 'room': room}));
    await ready.future;
    return listener.port;
  }
}

extension on Socket {
  Stream<List<int>> expandChunks() async* {
    await for (final bytes in this) {
      for (var start = 0; start < bytes.length; start += 16384) {
        yield bytes.sublist(start, (start + 16384).clamp(0, bytes.length));
      }
    }
  }
}
