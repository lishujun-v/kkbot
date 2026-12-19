# KKBot Connect 单机部署

部署此目录即可。云主机不运行 Agent，不需要模型密钥，也无需复制桌面数据。信令房间保存在单进程内存中，不要启动多副本。每台电脑都需要私有部署凭据，本模板适用于个人部署，不能把凭据分发到公开安装包中。

## 与官网共用 443

已有 Caddy 时，使用[单机部署](../docs/connect-operations.md)，无需再启动 Docker 代理。仅将 `/signal` 转发到 `127.0.0.1:18765`，官网使用独立静态目录。公网仅开放 TCP 443 时，已有有效证书即可使用主中继和信令。下述 TURN 端口仅用于 WebRTC 中转。

## 独立服务器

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

## 检查连接

在仓库根目录执行 `.venv/bin/python connect/check.py`，使用本机配置文件和临时房间，不调用模型。

- `Binary relay OK` 表示 443 主中继可以双向转发数据。
- `WSS OK` 表示 WebRTC 信令可用。TURN 的 UDP、TCP 分配结果单独显示，超时时检查 coturn 和 3478 端口。
- 手机首次配对需本地扫码和电脑批准。拔线并关闭 Wi-Fi，在前台确认显示「加密中继」。主通道失败后依次尝试可用的 USB、局域网和 WebRTC。

已有 Caddy、systemd 部署、回滚和真机测试见[运维与验收](../docs/connect-operations.md)。
