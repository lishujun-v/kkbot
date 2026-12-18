# KKBot Connect 单机部署

仅部署本目录。云主机不运行 Agent，不需要模型密钥，也无需复制桌面数据。信令房间保存在单进程内存中，不要启动多副本。每台电脑都需要私有部署凭据，本模板适用于个人部署，不能把凭据分发到公开安装包中。

## 服务器

准备 Linux、Docker Compose v2、直指服务器公网 IPv4 的子域名（不经过 CDN）以及可用的 TCP 80/443、UDP 和 TCP 3478、UDP 55000–55099。Caddy 模板会占用 80/443。若已有反向代理，仅将 signal 的 8080 映射到回环地址，使用现有站点管理工具为新子域名配置 WebSocket 反代到 /signal，保留原站点。不要映射桌面 8765 或 49179。

在本目录新建权限 0600 的 .env。以下地址仅为示例。CONNECT_TOKEN、TURN_SECRET 分别用 openssl rand -hex 32 独立生成。TURN_LOCAL_IP 是服务器网卡 IPv4，直绑公网时 TURN_EXTERNAL_IP 填同一地址，云厂商使用一对一 NAT 时填 公网IP/网卡IP。

```dotenv
CONNECT_DOMAIN=connect.example.com
CONNECT_TOKEN=
TURN_SECRET=
TURN_LOCAL_IP=10.0.0.5
TURN_EXTERNAL_IP=203.0.113.7/10.0.0.5
```

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

不要公开完整 compose config、容器参数或 .env。TURN 通过短期凭据授权，限制分配数量和带宽。保持云端流量告警。若需停服，在此目录执行 docker compose down，不删除证书卷。既有 WebRTC 连接可以在信令停服后继续运行，需在电脑上关闭互联或撤销设备才能中止。

## 电脑

在项目根目录执行 `uv sync --extra remote`，使用同一虚拟环境的 `.venv/bin/kkbot start`。也可执行 `uv run --extra remote kkbot start`。启动前在 `~/.kkbot/data/connectivity/remote.json` 写入以下配置并设权限 0600。不要把 TURN_SECRET 发给桌面端或手机。

```json
{"url":"wss://connect.example.com/signal","token":"替换为本次部署的 CONNECT_TOKEN"}
```

环境变量 KKBOT_CONNECT_URL 与 KKBOT_CONNECT_TOKEN 成对设置时优先。关闭设备互联时不连接云端。已有配对在新版手机和电脑上通过 USB 或局域网重连一次，同步远程路径。修改域名或更换电脑身份后也要先本地连接。撤销后重新配对生成新密钥。

## 验收

1. 设置中开启设备互联，确认信令已连接、手机已在线。首次绑定须本地扫码和电脑批准。
2. 手机拔线、关闭 Wi-Fi，保持 App 在前台。确认显示「加密中继」，发一条消息，在两端核对内容。
3. 用 `flutter build ios --release --dart-define=KKBOT_RELAY_ONLY=true` 构建中继测试包，在无 USB 和局域网路径时重复测试。此测试包跳过 443 加密中继，WebRTC 只使用 TURN。测试时应确认界面为 WebRTC。完成后装回普通版本。
4. 执行中切换网络，确认仅执行一次并能补发结果。撤销手机后验证不能再次发起任务。开启互联后重启电脑服务，确认中继自动就绪。手动关闭后重启，确认互联保持关闭。

## 已有网站的 systemd 部署

本次云端使用已有 Caddy 和独立 systemd 服务，未启动 Compose。部署目录为 /home/ubuntu/servers/kkbot-connect，Python venv 位于该目录内，turn/ 是 Ubuntu x86_64 的 coturn 和依赖包解包目录。更新时需同步检查这些库的安全更新。两个服务通过 systemd 的 ProtectHome=tmpfs 和 BindReadOnlyPaths 只读访问部署目录，无需开放 ubuntu 家目录权限。服务定义见 systemd/，配置由 provision.py 在首次部署时读取标准输入中的随机连接令牌并独立生成中继密钥。生产凭据只在 /etc/kkbot-connect/ 下的 signal.env 和 turn.conf 中，限 root 读取。配置程序拒绝覆盖已有文件。

Caddy 仅将指定主机名下的 /signal 精确代理到 127.0.0.1:18765，不传 Authorization 或 Cookie。其他路径保留原认证和代理。Caddyfile.before 保存在 /etc/kkbot-connect 下。回滚时先比较后续站点修改，仅撤销本次 handle 规则，校验后 reload caddy，再停用 kkbot-connect 和 kkbot-turn。旧版 kkbot-relay 和旧云端 Agent 已停用归档。当前主站保留登录保护，原静态页面由 Caddy 直接提供。不要直接恢复指向旧版 8765 的代理。

从配置好的电脑运行 `.venv/bin/python connect/check.py`，使用临时独立房间验证 WSS 双向转发及 TURN UDP/TCP 分配，不提交模型请求。分配通过后仍需用中继测试包验证实际数据转发。模拟器可在项目根目录运行 `PYTHONPATH=. .venv/bin/python mobile/test/rtc_fixture.py --cloud` 后启动已构建的 test/rtc_smoke.dart，默认验证 443 加密中继。省略 --cloud 时使用临时回环信令。验证 TURN 时为 fixture 加 --webrtc，并用 --dart-define=KKBOT_RELAY_ONLY=true 构建测试入口。仅在 iOS 模拟器使用测试入口。


## 443 加密中继

已同步远程路径的手机优先通过 /signal 的二进制 WebSocket 连接 443 加密中继。连接失败时依次尝试可用的 USB、局域网和 WebRTC。开启设备互联的桌面端同时维护信令和加密中继两个出站连接。云端按设备隔离，转发的是内层 TLS 数据，不允许指定转发目的主机或端口。流量计入服务器带宽，每方向突发上限 2 MiB，持续速率 256000 字节/秒，超过限额断开。即使 TCP/UDP 3478 不通也可单独验证此通道。

模拟器用默认构建的 test/rtc_smoke.dart 配合 rtc_fixture.py --cloud 验证公网中继。成功结果为“加密中继 你好，手机”。正式发布使用 lib/main.dart。
