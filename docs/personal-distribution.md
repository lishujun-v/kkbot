# kkbot 个人版与静态官网

## 首发检查

- [ ] 保持 `pyproject.toml`、`desktop/package.json` 和 `mobile/pubspec.yaml` 的产品版本一致。核对 iOS 主应用与扩展的构建号。
- [ ] 从同一份源码重建需要发布的包。旧包即使版本号相同也可能缺少新功能。逐个平台安装、启动、升级和退出，使用独立测试账号完成一轮真实模型任务。
- [ ] macOS 发布构建需覆盖 `desktop/builder.json` 中的临时签名配置，使用 Developer ID，完成公证并验证下载后的安装体验。iOS 需归档并验证分发签名。未验收的平台不提供下载。
- [ ] 用新装客户端完成扫码、重启重连、切换蜂窝网络、文件预览、撤销授权和断线恢复，确认同一消息只执行一次。参考[手机验收](mobile-connect.md#集中验收)。
- [ ] 跨网连接需要用户自己的 [Connect 配置](../connect/README.md)。不在客户端中分发运营者的令牌。若要提供公共中继，需先支持独立凭据的发放、撤销和配额管理。
- [ ] 仅发布已验收的静态文件和明确选中的包。用无登录浏览器检查首页、演示、下载和 SHA256，确认管理界面仍受保护。

## 发布边界

个人版由用户在自己的电脑上运行，沿用单人目录 `~/.kkbot/`。首次使用在设置中添加自己的模型。使用云端模型时，所选服务商会收到本轮请求内容，费用由该模型账号承担。官网的演示只读取虚构项目「山野手记」，可以浏览七个功能、展开步骤和查看示例交付。访客无法输入消息、启动任务或读取私人数据。

```text
公网域名 → 静态托管 → 示例回放、安装包和校验文件

个人电脑 → Electron 主进程 → 独立窗口 ↔ 本机 WebUI 服务
                                      ├─ Cordis 与个人工作区
                                      └─ 用户选择的模型端点
```

官网使用 [独立入口](../site/index.html)。部署时只发布 `dist/site/` 内的文件，也可将 `dist/kkbot-site.zip` 解压到静态站点根目录。启用 HTTPS，关闭目录索引，未匹配的路径返回 404。官网不代理 Agent，不包含模型密钥。同域名共用 443 时，仅精确匹配的 /signal 转发给 Connect，详见[运维说明](connect-operations.md)。不要发布仓库根目录、用户目录或整个 dist。官网访问和下载仍有流量费用。

## 桌面客户端

macOS Apple Silicon 测试包为 DMG。打开镜像后将 KKBot 拖入「应用程序」。默认构建只使用本机临时签名，公开发布前需使用 Developer ID 签名、公证并验证安装。Intel 版需在对应架构构建。

Linux x64 可选 Debian / Ubuntu 的 DEB 或 AppImage。后者需授予执行权限。两种格式均需在目标桌面验收。Windows 11 x64 ZIP 内含 Windows Electron 窗口和 Linux 后端。需要 WSL 2、名为 Ubuntu 的发行版、普通用户及 localhost 转发。后端按包摘要解压到 Ubuntu 的 ~/.cache/kkbot-desktop，工作数据在 ~/.kkbot。手机本地配对需要 WSL 网络可达。见[安装说明](../desktop/windows.txt)。该包未签名，需 Windows 实机验收。

切换版本前退出旧服务并备份 `~/.kkbot/`。用户模型、历史和工作区沿用原目录。桌面应用只启动一个实例，再次打开会唤起已有窗口。关闭主窗口会隐藏到托盘，后台任务继续执行。「退出 KKBot」会停止本地服务。不要同时启动使用相同数据目录的开发服务，以免重复调度。浏览器扩展、ripgrep、Git、LibreOffice 等工具按需另行安装。当前没有自动更新。

## 进程与鉴权

- `desktop/main` 使用 TypeScript。Electron 创建沙箱窗口，禁用渲染进程的 Node 集成，开启上下文隔离。主进程管理托盘和服务生命周期。
- `kkbot desktop` 是子进程内部入口，使用内置 CPython 启动 Cordis。桌面插件依赖 server，监听 127.0.0.1 的随机端口。就绪后通过 stdout 的 KKBOT_READY 行向宿主提供地址和进程级随机会话凭证。不要将原始管道输出重定向到日志。
- 主进程仅为该地址和端口的 /api/ HTTP、WebSocket 请求附加凭证。地址栏不携带密钥。服务端同时校验 Host、Origin 和会话。退出或宿主崩溃时 stdin 关闭，后端清理服务。正常退出有 10 秒宽限期。
- `kkbot start` 保留源码开发模式。`kkbot agent-serve` 独立按需启动。两者均不部署至官网。

## 构建

仓库根目录执行，需要 Git、uv、Node.js 22.12+、npm。使用目标 CPU 对应的 Node 和 Python。macOS 构建需要系统开发工具。

```sh
uv python install 3.11
npm --prefix desktop ci
npm --prefix desktop run dist
# 从 macOS 交叉构建 Linux x64
npm --prefix desktop run dist:linux
# 同样在 macOS 上交叉构建 Windows x64，和 Linux 构建串行执行
npm --prefix desktop run dist:win
```

electron-builder 将主进程编译产物打入 app.asar，独立 Python 运行环境放到 resources/runtime。打包脚本包含 remote 依赖（WebRTC 和 APNs），用 uv.lock 校验依赖，使用干净目录构建 wheel，内置技能只选择版本控制下的文件，不读取开发者个人配置。输出位于 dist/electron/。发版时保持 desktop/package.json 和 pyproject.toml 的版本一致。

## 验证与官网

```sh
npm --prefix desktop run smoke -- ../dist/electron/mac-arm64/KKBot.app/Contents/MacOS/KKBot
node --test tests/frontend/*.mjs
KKBOT_TEST_BROWSER=1 KKBOT_BROWSER_CHANNEL=chrome uv run --extra remote --group browser-test --with pytest python -m pytest -q tests
# 官网演示版，不含下载
python3 packaging/build_site.py
# 或者明确选择本次构建的测试包，按版本和架构修改文件名
python3 packaging/build_site.py --preview dist/electron/kkbot-0.1.0-macOS-arm64.dmg
```

桌面冒烟测试使用临时 HOME 和独立 Chromium 配置，覆盖鉴权、对话输入框、功能页、窗口隐藏、重复启动与退出。不访问真实模型。Python 浏览器测试需安装 Playwright 和 Chrome。公开发布前还需逐平台验证安装升级、卸载、外部工具和真实模型。

官网构建不传包时只显示演示。传包时生成对应下载与 SHA256。测试版保留 --preview。仅发布 dist/site/ 或解压后的 dist/kkbot-site.zip，不能将整个 dist/electron/ 对外开放。
