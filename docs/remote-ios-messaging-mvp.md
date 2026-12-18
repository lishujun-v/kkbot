# kkbot iOS 远程消息联通方案

> 历史方案。后续开发以 [KKBot Mobile 与设备互联设计](mobile-connect.md) 为准。下文的 SwiftUI 客户端、云端消息存储与断线行为描述仅反映早期设想。

## 首版目标

在 iPhone 上发送一条文本消息，经公网中转服务交给 Mac 上的 kkbot 执行，并在手机上实时看到回复。首版支持单用户、纯文本、会话历史和断线恢复。账号注册、附件、离线推送和其他平台留到后续阶段。

## 三端职责

| 组件 | 首版职责 |
| --- | --- |
| iOS kkbot Client | 用 SwiftUI 提供连接设置和聊天页。通过 HTTPS 提交消息和读取历史，通过 WSS 接收正文和状态。重新连接时从上次收到的游标补齐事件。 |
| 云端中转服务 | 单实例 Python 服务，使用 SQLite 保存消息、任务状态和可回放事件。手机与 Agent 使用独立凭证。Mac 离线时保留待投递消息，到期后标记为已过期。 |
| 本地 `kkbot_client` 渠道 | 作为外部 Cordis 插件安装到现有 kkbot。主动通过 WSS 连接云端，管理远程会话映射、任务去重和结果回传。复用本地 Agent，使用预设模型、专用工作目录和受限工具集合。 |

## 消息如何流转

```mermaid
sequenceDiagram
    participant iOS as iOS kkbot Client
    participant Relay as 云端中转服务
    participant Channel as Mac 上的 kkbot_client 插件
    participant Agent as 本地 kkbot Agent
    Channel->>Relay: 主动建立 WSS 连接
    iOS->>Relay: 通过 HTTPS 提交文本和 message_id
    Relay->>Relay: 保存消息并入队
    Relay-->>iOS: 确认收到，返回 run_id
    Relay->>Channel: 投递待执行任务
    Channel->>Channel: 持久化记录 run_id
    Channel->>Agent: 按本地会话上下文执行
    Agent-->>Channel: 正文片段和最终结果
    Channel-->>Relay: 回传正文和任务状态
    Relay-->>iOS: 通过 WSS 推送事件
```

手机提交时生成 `message_id`。云端落盘后确认收到并返回 `run_id`。提交超时后，手机用原 `message_id` 重试，云端返回同一个 `run_id`，保留原任务。

插件在调用 Agent 前将 `run_id` 写入本地记录。收到重复投递时，插件根据该记录确认或补传已有状态。同一任务只启动一次。

客户端展示 **已接收 → 执行中 → 已完成 / 失败 / 已中断 / 已过期**。正文片段用于实时显示，完成事件携带完整答复，并以该答复作为历史和恢复后的最终版本。云端保存聊天内容与投递状态，模型配置、工作区和完整 Agent 上下文保留在 Mac。

## 断线与恢复

| 场景 | 行为 |
| --- | --- |
| iPhone 断网或切到后台 | Mac 上的任务继续执行。iOS 重连后按游标补齐事件。 |
| Mac 离线，任务还未投递 | 云端保留待投递任务。Mac 在有效期内重连后补投。 |
| 插件和云端短暂断线 | 任务由插件继续管理。插件暂存待回传结果，重连后补传。 |
| kkbot 进程重启 | 未完成任务标记为已中断，由用户决定是否重发，避免重复执行可能已发生的工具操作。 |

现有 kkbot 的本地 WebSocket 在断开时会取消关联任务。远程渠道需要管理自己的任务生命周期，让手机连接与 Agent 执行独立。公网仅开放中转服务的 HTTPS/WSS 入口，Mac 主动出站连接。

## 开发顺序与验收

计划在 `kkbots` 项目内用 `relay/`、`channel/`、`ios/` 和 `docs/` 分别存放中转服务、外部插件、iOS 工程和项目文档。先用命令行客户端验证中转服务到真实 kkbot 的消息流，再让最小 iOS 聊天页使用同一套协议。部署时，公网服务器运行中转服务并持久化 SQLite 数据，Mac 安装渠道插件，分别为手机和插件配置对应凭证。

用 iPhone 蜂窝网络验收以下四项：

1. 发送文本后能看到云端确认、本地 Agent 执行、逐步显示的正文和最终回复。
2. 回复期间断开手机网络，恢复后能补齐事件和最终回复。
3. Mac 离线时提交消息，Mac 在有效期内上线后能接收并执行。
4. 模拟提交超时并用原 `message_id` 重试，两次取得同一个 `run_id`，且本地只执行一次。
