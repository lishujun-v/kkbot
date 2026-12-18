import 'dart:async';
import 'dart:io';

const usbPort = 49179;

/// usbmuxd dials the iPhone. TLS still authenticates the Mac as the server.
class UsbReceiver {
  ServerSocket? _listener;
  Socket? _pending;
  bool _cancelled = false;

  void cancel() {
    _cancelled = true;
    _listener?.close();
    _pending?.destroy();
  }

  Future<SecureSocket> accept(
    SecurityContext context,
    bool Function(X509Certificate) matches, {
    bool fallback = false,
  }) async {
    if (!Platform.isIOS) throw UnsupportedError('USB 仅支持 iPhone');
    final listener = await ServerSocket.bind(
      InternetAddress.loopbackIPv4,
      usbPort,
    );
    _listener = listener;
    try {
      if (_cancelled) throw const SocketException('USB cancelled');
      final raw = await listener.first.timeout(
        Duration(seconds: fallback ? 3 : 12),
      );
      _pending = raw;
      if (_cancelled) throw const SocketException('USB cancelled');
      final socket = await SecureSocket.secure(
        raw,
        host: 'localhost',
        context: context,
        onBadCertificate: matches,
      ).timeout(const Duration(seconds: 8));
      _pending = null;
      return socket;
    } finally {
      _pending?.destroy();
      await listener.close();
      _listener = null;
    }
  }
}
