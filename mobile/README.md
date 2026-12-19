# KKBot 手机端

**iPhone 安装要求为 iOS 26 或更高版本。** 首次使用语音输入可能需要联网下载普通话模型。

手机负责发起任务和接收结果。模型与工具在电脑上运行，使用时请保持电脑在线。

## 配对

1. 电脑打开「设置 → 设备互联」，选择可信 Wi-Fi 的网卡地址，或用数据线连接 Mac 和 iPhone，选择「USB · iPhone」。
2. 点击「开启 → 添加设备」。手机扫描二维码，核对两端六位数字后在电脑批准。
3. 在「已配对设备 → 管理权限」按需授权。预览和保存工作目录文件需同时开启「浏览工作目录」「传输附件和交付物」「读取工作目录文件」。

跨网络使用前先[配置 Connect](../connect/README.md)，再通过本地连接同步一次。手机优先走加密中继，失败后尝试 USB、局域网和 WebRTC。掉线后先恢复连接并核对任务，手动重发会创建新任务。

[操作与排错](../docs/mobile-guide.md) · [协议与验收](../docs/mobile-connect.md)

## iPhone 开发与验证

安装 Flutter、Xcode 26 或更高版本、uv，在仓库根目录运行以下命令。

```sh
uv sync --extra remote
cd mobile
flutter pub get
flutter analyze
flutter test --dart-define=KKBOT_PYTHON="$PWD/../.venv/bin/python"
open ios/Runner.xcworkspace
```

在 Xcode 为 Runner 和扩展选择自己的签名团队，按需更换应用标识。解锁手机、信任 Mac 并开启开发者模式。用 `flutter devices` 查看设备，再执行 `flutter run --release -d <设备ID>`。无签名编译检查使用 `flutter build ios --release --no-codesign`。

Android 工程尚未完成正式签名和真机验收。
