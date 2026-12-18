import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/connection_error.dart';

void main() {
  test(
    'timeout is distinct from refusal, permission and identity failures',
    () {
      String message(int code) => connectionMessage(
        SocketException('connect', osError: OSError('', code)),
        LinkStage.network,
        '10.1.2.3',
      );
      for (final code in [60, 110]) {
        expect(message(code), contains('超时'));
        expect(message(code), isNot(contains('权限')));
      }
      expect(message(61), contains('拒绝'));
      expect(message(65), contains('本地网络'));
      expect(
        connectionMessage(
          const HandshakeException(),
          LinkStage.network,
          'host',
        ),
        contains('身份'),
      );
      expect(
        connectionMessage(Exception('private data'), LinkStage.storage, 'host'),
        isNot(contains('private data')),
      );
    },
  );
}
