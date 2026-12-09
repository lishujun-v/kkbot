# kkbot 插件清单

插件协议见 [PLUGIN_SCHEMA.md](PLUGIN_SCHEMA.md)，当前运行方式见 [ARCHITECTURE.md](ARCHITECTURE.md)。

| 插件 | 职责 |
| --- | --- |
| settings | 模型等配置持久化 |
| model | 模型配置与协议适配，任务中调用模型 |
| agent | 创建任务运行环境 |
| agent/tools/executor | 分发模型工具调用并回传结果 |
| agent/orchestrator | 按顺序编排任务服务 |
| agent/round_orchestrator | 单轮模型调用和工具决策 |
| agent/loop | 模型和工具的循环、轮次控制 |
| agent/context | 管理输入预算和上下文压缩；下属插件加载 Prompt、Memory、Skills |
| agent/flow | 上下文组装、循环判断、结果路由与收尾 |
| agent/tools | 工具注册和内置工具 |
| observability/trace | 保存执行轨迹 |
| observability/inspection | 展示插件状态和服务依赖 |
| server | Web 接口及事件传输 |
| messaging/inbox | 接收任务并按会话调度 |
| messaging/message_processor | 消费消息、管理任务和持久化事件 |
| messaging/outbox | 缓存并按顺序输出事件 |
| sessions/session | 保存会话、历史与进度 |
| sessions/commands | 分发会话命令 |

默认任务工具集合见 `kkbot/plugins/agent/composition.py`。应用级插件在 `~/.kkbot/plugins.yaml` 注册，Web Server 和每次任务分别在自己的 Runtime 加载插件。目录嵌套表示功能归属；跨插件通过 Cordis 服务声明依赖。
