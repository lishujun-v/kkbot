import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:cryptography/cryptography.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart';

typedef Json = Map<String, dynamic>;

class SignalCipher {
  SignalCipher(this.secret);
  final List<int> secret;
  final algorithm = AesGcm.with256bits();
  String get room => sha256.convert(secret).toString();

  Future<String> seal(String kind, Json data) async {
    final box = await algorithm.encrypt(
      utf8.encode(jsonEncode(data)),
      secretKey: SecretKey(secret),
      aad: utf8.encode(kind),
    );
    return base64Encode(box.concatenation());
  }

  Future<Json> open(String kind, String raw) async {
    final box = SecretBox.fromConcatenation(
      base64Decode(raw),
      nonceLength: 12,
      macLength: 16,
    );
    final bytes = await algorithm.decrypt(
      box,
      secretKey: SecretKey(secret),
      aad: utf8.encode(kind),
    );
    return jsonDecode(utf8.decode(bytes)) as Json;
  }
}

class RemoteLink {
  final input = StreamController<List<int>>();
  RTCPeerConnection? _pc;
  RTCDataChannel? _channel;
  WebSocket? _ws;
  bool closed = false;
  final _closed = Completer<void>();
  Future<void> _pending = Future.value();

  Future<void> dial(Json route, String id) async {
    final uri = Uri.parse(route['url']);
    if (uri.scheme != 'wss' || uri.userInfo.isNotEmpty) {
      throw const FormatException();
    }
    final cipher = SignalCipher(base64Decode(route['secret']));
    final ws = await WebSocket.connect(
      uri.toString(),
      compression: CompressionOptions.compressionOff,
    );
    if (closed) {
      await ws.close();
      return;
    }
    _ws = ws;
    final messages = StreamIterator(ws);
    Future<String> next() async {
      if (!await messages.moveNext()) throw const SocketException('信令已断开');
      final raw = messages.current as String;
      if (raw.length > 49152) throw const FormatException();
      return raw;
    }

    try {
      ws.add(jsonEncode({'role': 'phone', 'room': cipher.room}));
      final ice = jsonDecode(await next())['ice'] as List;
      if (closed) return;
      final pc = await createPeerConnection({
        'iceServers': ice,
        'iceTransportPolicy': const bool.fromEnvironment('KKBOT_RELAY_ONLY')
            ? 'relay'
            : 'all',
      });
      if (closed) {
        await pc.dispose();
        return;
      }
      _pc = pc;
      final gathered = Completer<void>();
      pc.onIceGatheringState = (state) {
        if (state == RTCIceGatheringState.RTCIceGatheringStateComplete &&
            !gathered.isCompleted) {
          gathered.complete();
        }
      };
      pc.onConnectionState = (state) {
        if (state == RTCPeerConnectionState.RTCPeerConnectionStateFailed ||
            state == RTCPeerConnectionState.RTCPeerConnectionStateClosed) {
          close();
        }
      };
      final channel = await pc.createDataChannel(
        'kkbot/1',
        RTCDataChannelInit()..binaryType = 'binary',
      );
      if (closed) {
        await channel.close();
        return;
      }
      _channel = channel;
      final opened = Completer<void>();
      channel.onMessage = (message) {
        if (!closed && message.isBinary) input.add(message.binary);
      };
      channel.onDataChannelState = (state) {
        if (state == RTCDataChannelState.RTCDataChannelOpen &&
            !opened.isCompleted) {
          opened.complete();
        }
        if (state == RTCDataChannelState.RTCDataChannelClosed) close();
      };
      await pc.setLocalDescription(
        await pc.createOffer({
          'mandatory': {
            'OfferToReceiveAudio': false,
            'OfferToReceiveVideo': false,
          },
          'optional': <dynamic>[],
        }),
      );
      await gathered.future.timeout(
        const Duration(seconds: 7),
        onTimeout: () {},
      );
      final offer = await pc.getLocalDescription();
      if (closed) return;
      ws.add(
        await cipher.seal('offer', {
          'id': id,
          'time': DateTime.now().millisecondsSinceEpoch ~/ 1000,
          'sdp': offer!.sdp,
        }),
      );
      final answer = await cipher.open(
        'answer',
        await next().timeout(const Duration(seconds: 20)),
      );
      if (answer['id'] != id) throw const FormatException();
      if (closed) return;
      final sdp = answer['sdp'] as String;
      await pc.setRemoteDescription(RTCSessionDescription(sdp, 'answer'));
      // With only host candidates, allow a short local connectivity check.
      final routed = RegExp(r' typ (srflx|relay)\b');
      final localOnly = !routed.hasMatch(offer.sdp!) && !routed.hasMatch(sdp);
      await Future.any([
        opened.future,
        _closed.future,
      ]).timeout(Duration(seconds: localOnly ? 3 : 15));
    } finally {
      await messages.cancel();
      await ws.close();
      _ws = null;
    }
  }

  void add(Uint8List bytes) {
    _pending = _pending
        .then((_) async {
          for (int start = 0; !closed && start < bytes.length; start += 16384) {
            final end = (start + 16384).clamp(0, bytes.length);
            await _channel!.send(
              RTCDataChannelMessage.fromBinary(
                Uint8List.sublistView(bytes, start, end),
              ),
            );
          }
        })
        .catchError((_) => close());
  }

  void close() {
    if (closed) return;
    closed = true;
    _closed.complete();
    input.close();
    _ws?.close();
    _channel?.close();
    _pc?.dispose();
  }
}
