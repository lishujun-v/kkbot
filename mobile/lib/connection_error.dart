import 'dart:async';
import 'dart:io';

enum LinkStage { network, handshake, identity, confirmation, storage, session }

String connectionMessage(Object error, LinkStage stage, String host) {
  if (error is HandshakeException) {
    return '无法验证电脑身份，请在电脑端重新生成二维码';
  }
  if (stage == LinkStage.storage) {
    return '无法保存设备凭据，请解锁手机并重新配对';
  }
  if (error is TimeoutException && stage == LinkStage.confirmation) {
    return '等待电脑确认超时，请重新扫码';
  }
  if (host == 'usb' &&
      (stage == LinkStage.network ||
          error is SocketException ||
          error is TimeoutException)) {
    if (error is UnsupportedError) return 'USB 连接仅支持 iPhone 和 Mac';
    return 'USB 未连接，请检查数据线并确认 Mac 已开启 USB 互联，解锁 iPhone 后重试';
  }
  if (error is SocketException) {
    final code = error.osError?.errorCode;
    if (code == 61 || code == 111) {
      return '电脑拒绝了连接，请确认 $host 已开启设备互联';
    }
    if ([1, 13, 50, 51, 65, 101, 113].contains(code)) {
      return '无法访问 $host（系统错误 $code）。请检查 KKBot 的本地网络权限、Wi-Fi 地址和 VPN 路由';
    }
    if (code != 60 && code != 110 && error is! TimeoutException) {
      return '与 $host 的连接中断（系统错误 ${code ?? "未知"}），请重试';
    }
  }
  if (error is TimeoutException || error is SocketException) {
    return '连接 $host 超时。请检查电脑网卡、VPN 或 Wi-Fi 设备隔离，尝试个人热点';
  }
  final reason = switch (stage) {
    LinkStage.network => '无法建立加密连接',
    LinkStage.handshake => '电脑未返回有效的握手信息',
    LinkStage.identity => '设备身份验证失败，请重新扫码',
    LinkStage.confirmation => '配对确认失败，请重新扫码',
    LinkStage.session => '会话同步失败，请重新连接',
    LinkStage.storage => '无法保存设备凭据',
  };
  return '$reason（${error.runtimeType}）';
}
