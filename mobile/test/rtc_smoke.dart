// Simulator entry point only. Uses the disposable fixture's pinned WSS certificate.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:kkbot_mobile/link.dart';

class FixtureTrust extends HttpOverrides {
  FixtureTrust(this.pin);
  final String pin;
  @override
  HttpClient createHttpClient(SecurityContext? context) {
    return super.createHttpClient(context)
      ..badCertificateCallback = (cert, host, port) =>
          host == '127.0.0.1' && sha256.convert(cert.der).toString() == pin;
  }
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  FlutterSecureStorage.setMockInitialValues({});
  final client = HttpClient();
  final url = Uri.parse('http://127.0.0.1:49283/test');
  final response = await (await client.getUrl(url)).close();
  final info = jsonDecode(await utf8.decodeStream(response)) as Data;
  HttpOverrides.global = FixtureTrust(info['pin']);
  final computer = Computer();
  String result = 'timeout';
  try {
    unawaited(computer.connect(info));
    for (var i = 0; i < 600; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 100));
      if (computer.ready && computer.latest == null) {
        await computer.submit('rtc-smoke');
      }
      if (computer.latest?.done == true) {
        result = '${computer.path} ${computer.latest!.text}';
        break;
      }
      result = computer.status;
    }
  } finally {
    final out = await client.postUrl(url);
    out.add(utf8.encode(result));
    await out.close();
    computer.dispose();
  }
}
