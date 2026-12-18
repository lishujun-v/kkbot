# Nanobot 内核迁移记录

参考源码为上游项目的 `nanobot/` 包。只迁移内核能力；渠道、桌面、升级、配对等不在本次范围。以下状态描述 kkbot 当前实现，并不代表与 nanobot 功能等价。

| 能力 | 参考位置 | kkbot 当前状态 |
| --- | --- | --- |
| 消息总线 | `bus/queue.py`、`bus/events.py` | 有连接级 inbox/outbox 和消息处理插件；尚未迁移完整总线协议与多消费者投递 |
| 上下文构建 | `agent/context.py` | 可组合 system prompt、memory、skills、历史和用户消息；每轮请求按字节预算保留当前任务与完整工具调用组，并限制工具输出；尚无模型 token 计数和摘要压缩 |
| Agent Loop | `agent/loop.py` | 已有任务级 ReAct 循环、工具调用、轮数与超时限制；尚未逐项迁移 nanobot 的异常与恢复能力 |
| 模型 | `providers/` | 支持 OpenAI 和 Anthropic 协议及用户配置；尚未覆盖 nanobot 全部 provider |
| 工具 | `agent/tools/` | 有工具注册、参数校验、执行和事件；默认 Bash 与技能读取，未迁移全部工具 |
| Skills | `agent/skills.py` | 支持工作区和用户目录发现、按需读取、`always` 及常用 bins/env 依赖检查；缺少内置技能和完整元数据 |
| MCP | `agent/tools/mcp.py` | 未实现；需要连接管理、工具发现、调用和生命周期清理 |
| 会话、历史、记忆 | `session/`、`agent/memory.py` | 会话任务出队时从服务端记录读取此前完成的对话，最多 12 轮；已有执行轨迹存储和记忆文件加载，缺少自动记忆整理和完整历史治理 |
| 子 agent、持续任务 | `agent/subagent.py`、`cron/` | 支持任务内同步子 Agent；持久化一次性和间隔任务支持创建、查看及删除，结果保存在独立会话。后台子 Agent、cron 表达式和定时结果实时推送尚未实现 |
| 内核 WebSocket | `kkbot/webui/` | 已有 WebSocket 任务、取消和实时事件；协议与 nanobot 不同，须维持当前 WebUI 兼容 |

技能优先从当前工作目录下 `skills/<name>/SKILL.md` 加载，同名时覆盖 `~/.kkbot/data/skills/<name>/SKILL.md`。上下文只包含简介，模型可调用 `read_skill` 获取完整内容。插件跟随任务加载和销毁。

轨迹事件 `trace_context` 的 `system` 是基础系统提示词，`context` 是实际拼入该提示词的上下文文本（当前包括 memory 和 skills）。工具定义通过模型协议的独立字段发送，不计入这段文本。旧事件仅保存组合后的 system，不能可靠地拆分；替换上下文插件改变组合方式时同样只记录完整 system。事件会保存在会话记录中，供轨迹视图回放。

WebSocket 消息携带 `session_id` 时，历史以服务端该会话中此前已完成的问答为准，在任务出队后读取；无 `session_id` 时继续使用请求附带的历史。失败、取消及尚未完成的任务不进入后续上下文。

上下文插件默认限制请求的消息和工具定义合计约 120,000 UTF-8 字节，单条工具结果约 16,000 字节。超限时先移除最旧的完整历史轮次，再移除当前任务中的旧工具轮次；系统消息、当前用户消息和最近工具轮次不会被丢弃。若保留内容仍超限则返回明确错误。裁剪只影响发送给模型的副本，原始执行轨迹不变，并产生 `context_trimmed` 事件。字节预算不是模型实际 token 上限，当前通过 Python `Config.context_max_bytes`、`Config.context_tool_max_bytes` 调整，尚未接入用户配置。

定时任务可通过 `schedule_task` 工具或 `/api/schedules` 创建。时间使用 Unix 秒，重复间隔至少 60 秒。服务停机期间错过的重复时间点会合并为一次执行；同一任务尚在执行时会跳过重叠的触发。调度器在派发前记录时间点，故进程恰在派发窗口崩溃时可能漏掉一次，不会自动重放；已启动任务在重启时按现有会话规则标记为 interrupted。删除调度只阻止未来触发，不取消已派发的任务。定时任务结果可在对应会话查看。

后续迁移应按服务契约分步进行：总线及会话生命周期、上下文及记忆治理、MCP、子 agent、持久任务。每项先定义插件依赖和资源生命周期，再补齐协议和端到端测试；不得将任务级插件塞入应用入口，也不得覆盖现有用户配置。
