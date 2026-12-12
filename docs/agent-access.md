# KKBot Agent 对外接入设计 v1

## 插件和生命周期

Python 宿主通过 `agent.sdk` 启动单轮任务。跨进程宿主通过 `agent.server` 使用相同的请求和执行规则。两个 Cordis 插件位于 `kkbot/plugins/agent_access/`，可以只装 SDK；启用 Server 时必须同时提供 SDK。依赖方向如下。

```text
Python 宿主 ──────────────────► agent.sdk ─► agent ─► 每次调用独立的任务 Runtime
HTTP / WebSocket ─► agent.server ──┘          ▲
                                  默认模型由 settings、model 提供
```

SDK 复用内核的模型节点、上下文预算、工具注册表和 ReAct 循环，并在任务开始前选择工具插件。任务结束或取消时内核释放任务 Runtime，卸载 SDK 时取消仍在执行的任务。Server 插件只提供 aiohttp 应用工厂。显式启动服务才会监听端口。独立命令使用随包提供的五插件注册表，可以用 `--registry` 指定部署自己的注册表。

创作中心通过 KKBot 主聊天入口运行完整 Agent，随当前项目对话附带笔记与草图。KKApps 承载独立应用。这里描述的 SDK 和独立 Server 供外部系统接入。外部 v1 请求为单轮，调用方按需选择相关历史或业务资料放入 context。

## 请求与权限

| 字段 | 默认值 | 行为 |
| --- | --- | --- |
| `prompt` | 必填 | 当前问题，最多 32,000 字符 |
| `context` | 空 | 本轮业务资料，最多 32,000 字符，以用户消息中的独立字段提供 |
| `capabilities` | `[]` | 可选 `read_file` 和 `write_file`，分别读取工作目录中的 UTF-8 文件、独占创建新文件 |
| `approval_mode` | `preauthorized_only` | 白名单内的操作可以直接执行。`interactive` 要求宿主逐项确认文件操作 |
| `allow_questions` | `false` | 开启后，模型可以通过 `ask_user` 向宿主追问 |

调用 SDK 的 Python 程序是受信任的宿主，负责从业务请求推导允许的能力和工作目录。在 HTTP 服务中，部署配置确定工作目录和能力上限。一个服务实例的调用方共享这套策略和令牌；需要隔离工作区或租户时分别部署。文件路径为工作目录内的相对路径，现有文件写入会被拒绝。外部请求不能指定工作目录、模型凭据、shell、子 Agent、全局记忆或任意插件类。扩展工具时须先实现对应工具及其资源边界，再加入 SDK 的能力列表。SDK 的公开事件只投递正文增量和重试重置。

任务创建前校验参数和交互通道。模型发起工具调用时，执行器先核对本批次每一项权限。未开放的操作或被拒绝的审批会结束本轮，并返回 `status: stopped`、`reason: permission_denied` 及工具名。模型尝试调用未启用的提问工具时返回 `input_required`；模型用自然语言说明缺少资料时，文本作为正常回答返回。一次运行限时 180 秒，最多 16 轮。取消会停止后续执行，已完成的文件操作不会回滚。

## Python 接入

安装本项目后，可直接使用异步上下文管理器。默认从 KKBot 设置中选择主模型；测试或嵌入宿主也可以通过仅 SDK 可用的 `model=` 提供模型实例。

```python
from kkbot.plugins.agent_access.sdk import open_sdk

async def draft(selection):
    async with open_sdk() as sdk:
        return await sdk.run({
            "prompt": "润色选中的段落，保留技术事实。",
            "context": selection,
        })
```

长驻宿主可在启动时进入一次 `open_sdk()`，在关闭时退出。已经运行 Cordis 的插件可以声明 `requires = ('agent.sdk',)`，通过 `ctx.get('agent.sdk')` 取得同一服务。

无人值守示例：`await sdk.run({"prompt": "把本次运行摘要写入新文件 summary.txt", "capabilities": ["write_file"]}, workspace=output_dir)`。对于交互任务，宿主传入异步 `approve(tool, arguments) -> bool` 和／或 `ask(question) -> answer`。只有布尔值 true 表示批准。可选的同步 `observe(event)` 接收 delta 和 reset。取消调用方的 asyncio Task 会传递到执行内核。

## 独立服务

在部署环境中设置 `KKBOT_AGENT_TOKEN` 为随机 Bearer 令牌，并给运行服务的账户配置 KKBot 主模型。默认仅监听本机。跨机器使用时由部署侧提供 TLS。

```sh
kkbot agent-serve --host 127.0.0.1 --port 8766
curl -sS http://127.0.0.1:8766/v1/runs \
  -H "Authorization: Bearer ${KKBOT_AGENT_TOKEN}" \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"概括当前章节","context":"这里是章节正文"}'
```

默认服务仅支持文本任务。需要文件操作时，复制 `kkbot/plugins/agent_access/server/plugins.yaml`，在其 `plugins.agent-server` 条目中加入以下配置，创建专用工作目录，然后通过 `--registry /path/to/plugins.yaml` 启动。

```yaml
config:
  workspace: /srv/kkbot/reports
  capabilities: [read_file, write_file]
```

| 入口 | 交互契约 |
| --- | --- |
| `POST /v1/runs` | 接受无人值守请求，返回最终 JSON，例如 `{"status":"completed","answer":"…","reason":null}`。需要人工交互的请求返回 400。 |
| `GET /v1/runs/ws` | 带同样的 Authorization 头建立 WebSocket。每条连接对应一次运行，第一帧直接发送请求 JSON。服务可发送 `delta`、`reset`、`approval`、`question`；终态为 `result` 或 `error`，然后关闭。 |

交互帧包含 `id`。收到 `{"type":"approval","id":"…","tool":"write_file","arguments":{…}}` 后，宿主回复 `{"type":"reply","id":"…","value":true}` 或 false。提问帧携带 `question` 对象，回复的 value 依题型为文本或选项数组。发送 `{"type":"cancel"}` 或断开连接可取消任务。流式正文用于展示，最终结果以 result 为准；reset 表示应清空重试前的临时正文。

HTTP 请求体及 WebSocket 单帧上限均为 256 KiB。服务同时接纳最多 8 个请求或连接。缺少有效令牌返回 401，HTTP 请求超出服务能力上限返回 403，超过并发上限返回 429。WebSocket 建连后的业务请求错误通过 error 事件返回。v1 不保存服务端会话或任务轨迹；客户端重试会发起一次新任务。
