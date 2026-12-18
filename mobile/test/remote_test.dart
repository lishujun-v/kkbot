import 'package:flutter_test/flutter_test.dart';
import 'package:kkbot_mobile/remote.dart';

void main() {
  test('authenticated SDP is compatible with the Python gateway', () async {
    final cipher = SignalCipher(List.generate(32, (i) => i));
    const sample =
        'ydv9S4KP3GDn8rJqhX0EhelTRIEmKDgYn7taSRC/tMnXXrlNX715afTorGB0vW8GZq5Eh9IJaUUprDErFHrq';
    expect((await cipher.open('answer', sample))['sdp'], '模拟应答');
    await expectLater(cipher.open('offer', sample), throwsA(anything));
    final raw = await cipher.seal('offer', {'sdp': 'test'});
    expect((await cipher.open('offer', raw))['sdp'], 'test');
  });
}
