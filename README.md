# KKBot

KKBot 是运行在个人电脑上的 AI 助手。你可以让它整理文件、编写代码、生成文档或执行定时任务，也可以用手机查看进度、审批操作和取回交付物。

## 安装测试版

- **macOS · Apple Silicon** 打开 DMG，将 KKBot 拖到「应用程序」。测试版尚未公证。
- **Ubuntu · x64** 在下载目录运行 `sudo apt install ./kkbot-*-linux-amd64.deb`。
- **Windows 11 · x64** 需要 WSL 2。管理员终端运行 `wsl --install -d Ubuntu`，重启并创建 Ubuntu 用户，解压 ZIP 后打开 KKBot.exe。文件和工具在 Ubuntu 内，C 盘对应 `/mnt/c`。
- **[KKApp](mobile/README.md)** 需要 iPhone 和 iOS 26+，开发版仅限签名授权的设备。

## 第一次使用

1. 打开桌面客户端，在「设置 → 模型配置」添加服务商、地址、API Key 和模型。支持 OpenAI Chat Completions 和 Anthropic Messages 兼容接口。
2. 选择工作目录，用安全模式开始第一轮对话。需要执行命令时，先核对目录和操作范围。
3. 如需连接手机，在「设置 → 设备互联」开启连接，扫码后核对两端数字并批准。跨网络连接需要[单独配置中继](connect/README.md)。

模型请求会发给你选择的服务商，费用由你的模型账号承担。配置、会话和工作区保存在 `~/.kkbot/`。密钥以明文保存在本机配置中，请勿上传。升级前退出旧服务并备份该目录。

## 从源码运行

仅使用本机网页时，安装 [uv](https://docs.astral.sh/uv/) 后在仓库根目录运行以下命令。

```sh
uv run --extra remote kkbot start
# 浏览器打开 http://127.0.0.1:8765
uv run --extra remote kkbot status
uv run --extra remote kkbot stop
```

开发服务只供本机访问，请勿转发到公网。使用 Electron 窗口前先停止同一数据目录上的其他服务。桌面开发还需要 Git、Node.js 22.12+ 和 npm。

```sh
uv python install 3.11
npm --prefix desktop ci
npm --prefix desktop start
```

关闭窗口会保留后台任务，从托盘选择「退出 KKBot」可停止服务。

## 文档

| 入口 | 内容 |
| --- | --- |
| [桌面指南](docs/desktop-guide.md) | 模型、工作空间、技能、会话与排错 |
| [手机端](mobile/README.md) | iPhone 需 iOS 26+。配对、权限、Flutter 构建 |
| [Connect](connect/README.md) | 个人中继部署与检查 |
| [桌面与官网发布](docs/personal-distribution.md) | 支持平台、打包、验证和静态托管 |
| [架构](ARCHITECTURE.md) · [插件规范](PLUGIN_SCHEMA.md) · [Agent 接入](docs/agent-access.md) | Cordis 插件和外部应用集成 |
