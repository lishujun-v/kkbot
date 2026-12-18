# kkbot 插件架构

服务端 Cordis Runtime 装载消息队列、消息处理、事件路由和交互请求插件。各任务拥有独立的 Cordis Runtime，负责上下文和 Agent 执行。有会话的任务独立于 WebSocket 连接，断开时移除事件订阅。有会话的任务将事件和序号写入 SQLite，重连后可按序号补发，再接收实时事件。WebUI 在同一连接内按任务 ID 路由事件，并按会话保存当前任务和待发送队列。`GET /api/sessions` 的 `live` 字段来自消息处理插件的活动任务，供侧栏显示。Cordis 通过 `inject` / `provides` 管理服务依赖与生命周期，实际执行顺序由消费插件和任务插件控制。

```text
WebSocket → run-access → message-processor → inbox → agent 任务
                                      ├─ 加载 Prompt / Memory / Skills / Tools
                                      ├─ 组装上下文
                                      └─ 创建 AgentLoop
                                           ├─ round-orchestrator：模型调用、结果判断
                                           └─ tool-executor → 已注册工具（如 Bash）
                                               └─ 工具结果写回上下文，开始下一轮

任务事件 → SQLite（带会话 ID 的任务）
        └─ outbox → WebSocket 订阅 → WebUI
```

服务级插件 [run-access](kkbot/plugins/messaging/run_access/main.py) 提供 `message.run_access`。传输适配器通过 `connect(publish)` 获取每个客户端独立的连接对象，依次 `await connection.dispatch(data)`，断开时调用 `connection.close()`。publish 负责同步入队，网络发送由适配器异步处理。插件负责参数准备、订阅、事件补发和任务控制。适配器负责身份、权限、消息大小和错误响应。仅桌面同源连接可启用页面背景，预览代理由桌面端单独提供。安全模式 HTTP 流接口仅复用参数准备，保留原有请求生命周期。

`inbox` 按会话顺序消费消息。`message-processor` 负责提交、取消、事件持久化及调用 Agent。`outbox` 按任务 ID 将事件投递给已订阅的连接。任务队列保存在服务端内存，刷新时继续执行。服务进程重启后，未完成的任务标记为中断。未指定会话 ID 的临时任务随连接关闭。

服务端子运行时装载 `session-commands` 插件，通过 `POST /api/session-commands/{command}` 提供 `clear`、`new` 和 `compact`。清空和压缩须在会话队列空闲时开始，压缩期间新提交的任务等待摘要落库。手动压缩按输入预算分批生成摘要，写入独立的 SQLite 检查点并记录覆盖至哪一轮。会话还原模型上下文时读取检查点，再回放之后的任务。界面仍从原始任务记录渲染历史。

WebUI 在上传附件或创建任务前分发会话命令，普通聊天接口也会拒绝保留命令。调用 `compact` 时可通过 `Accept: application/x-ndjson` 订阅准备、批次进度和保存事件，以 `result` 或 `error` 结束。普通 JSON 调用仍返回最终结果。

## 官网、个人版与插件装配

`site/` 只含只读示例。官网构建器按白名单复制资源，安装包须逐个显式传入。官网没有模型、会话、工具或通知连接。个人版的浏览器清单在 `kkbot/webui/composition.js`，按界面外壳、设置、对话、工作空间和延迟加载页面组织，入口只负责启动与销毁流程。

应用插件 `desktop` 依赖 `server`，提供 `desktop.launch`。Electron 主进程管理单实例、托盘和子进程。它使用内置解释器调用 `kkbot desktop`，由插件注入 HTTP 中间件和服务就绪回调，借助标准流管道交换连接信息与传递退出信号。渲染进程沿用 WebUI 的 HTTP 和 WebSocket 接口。旧版注册表若启用了 server 且未声明 desktop，加载器在内存中补齐默认值。启动方式和访问边界见 [个人版与官网](docs/personal-distribution.md)。

服务端装配按模型、项目、自动化、工作空间和消息分组。提供 HTTP 功能的内置插件可以通过类属性 `web_routes` 声明四元组列表，每项依次填写方法、路径、自己提供的服务名和异步方法名。路由注册时检查 `provides`，请求到达时由服务端 Runtime 解析实例。GET 默认包含 HEAD，工作空间用 `allow_head = False` 保持原行为。插件间依赖继续通过 Cordis 声明和获取。任务装配分为上下文、工具、工作流和推理执行，沿用既有加载顺序和自定义插件入口。

自我进化页面、专属工具、后台队列、预览部署、入口技能、插件图和插件管理页面已移除。历史内部任务仍按保留前缀从聊天和通知排除。原队列数据库和 Git 工作区不会被自动修改。插件管理服务、依赖观测和命令行安装仍可由本地代码使用，Web 层不再公开管理接口。


Web Server Runtime 的 `model/auxiliary` 插件通过 `web.auxiliary-models` 提供其他模型配置和 HTTP JSON 样例测试。数据存储和 API 与聊天模型配置独立，测试结果按该服务保存的输出 JSON Schema 校验。

| 目录（相对于 `kkbot/plugins/`） | 职责 |
| --- | --- |
| `agent/` | 任务入口、运行环境、编排、ReAct、Plan 和子 Agent |
| `agent/context/` | 上下文预算、压缩和裁剪；包含 Prompt、Memory、Skills 插件 |
| `agent/tools/` | 注册和分发工具调用；包含 Bash、文件、搜索和交互工具 |
| `kkapps/` | 应用清单与资源服务；`authoring` 负责发布工具和开发指南 |
| `messaging/` | Inbox、消息处理和 Outbox |
| `sessions/` | 会话持久化、历史恢复和会话命令 |
| `observability/` | 任务轨迹、插件依赖观测和 loguru 日志输出 |
| `model/`、`settings/`、`server/` 等 | 共享模型服务、配置、Web 接口及独立产品功能 |

`agent/orchestrator` 编排任务级的上下文、Loop 和收尾；`agent/round_orchestrator` 提供循环内的模型决策；`agent/tools/executor` 分发工具调用。`agent/flow` 提供上下文组装、循环门控、模型结果判断和收尾服务。`agent/context` 提供 `context.prepare`，处理模型输入预算和 Auto Compact。

`agent/context/memory/` 是任务级插件，提供 `node.memory` 加载用户画像、客观知识和兼容记忆，并通过 `tool.registry` 注册 `memory` 工具。分类文件保存在 Agent 数据目录下的 `memories/`。每次任务固定一份快照，工具操作读取实时文件，使用目录锁和原子替换序列化并发修改。子任务继承记忆读取能力，维护工具由主任务使用。

应用插件由 `~/.kkbot/plugins.yaml` 装配。Web Server 和每次任务各有独立 Runtime，分别由 `server/composition.py` 和 `agent/composition.py` 声明内置插件。内部观测服务读取这两份声明与 Cordis 快照。可通过 `run_agent(..., plugins=..., plugin_configs=...)` 替换任务能力集合。旧版包路径和配置入口通过兼容映射解析到迁移后的 Python 模块，现有配置无需迁移。插件规范见 [PLUGIN_SCHEMA.md](PLUGIN_SCHEMA.md)。

旧的 `node.bash` 服务仍保留供已有集成使用。旧版 `~/.kkbot/graph.yaml` 和 `graph.toml` 不再读取。

任务级 `SkillsPlugin` 负责加载技能。旧版 `SkillsServicePlugin` 的导入仍可用，静态图隐藏该占位入口。

KKApps 通过 `publish_app` 暂存和校验工作区的构建产物，再发布到当前服务扫描的应用目录。任务插件 `agent/tools/browser` 通过任务环境中的回调调用服务端 `kkapps/preview` broker。broker 用运行 ID、请求 ID 和 WebSocket 连接绑定一次验收，将操作发给当前订阅该任务的 WebUI。前端在右侧任务侧栏打开新的 App 标签页，通过消息端口驱动 iframe 内的结构化 DOM 操作并回传结果。App 仍使用原有的 iframe 沙箱和资源策略，只有显式的预览入口注入测试桥接脚本。

KKApps 插件通过 Cordis 暴露 `web.kkapps.storage`。隔离源中的文档启动时注入本应用的存储快照和写入凭证，保留 `localStorage` 的同步读写接口，后台通过专用路由异步保存。凭证绑定应用 ID，普通资源请求只能读取静态内容。数据库位于 `~/.kkbot/app-data/storage.sqlite3`，每个应用 ID 独立计入 5 MiB 配额，应用广场与侧栏预览共享该应用的数据。

旧版 KKApps 应用清单中的 `agent` 字段会被忽略，旧包仍可作为独立应用打开。主界面的创作中心由独立 `creation` Cordis 插件管理。插件使用 SQLite 持久化项目、分节笔记和画板笔迹，以项目修订号防止覆盖其他标签页的编辑。WebUI 确认保存后，调用主聊天 WebSocket 并附上项目 ID、修订号和可选 PNG 附件。服务端从项目数据库重读背景，为当前会话的这一轮绑定项目产物目录，沿用正式的模型、会话、审批和工具装配。草图复用主聊天的多模态附件，项目资料只注入本轮，按普通运行规则记录轨迹。

## 功能页与对话同屏

Web Server 的 `notifications` 插件通过 Cordis 依赖 `message.outbox` 和 `task.scheduler`，提供 `web.notifications`。Outbox 的 `observe(callback)` 订阅实时事件，调度器的 `on_result(callback)` 订阅派发失败及执行终态，可选的讨论路由安装器返回同类订阅函数。订阅均返回清理函数。定时任务的 `schedule_results` 按任务覆盖保存最后一次结果，`/api/schedules` 增加 `last_result` 和 `finished_at`。新业务只需通过服务记录页面、事件种类和可选的会话 ID，避免保留消息正文。

只读同源 WebSocket `/api/notifications` 在连接和变化时发送当前服务实例的 `epoch`、最多 100 条合并后的 `latest` 和未决的 `pending`。前端 `notifications.ui` 按版本在 localStorage 同步已读，页面插件可用 `subscribe(page, callback)` 刷新可见内容。普通更新按页面合并，首页细分到会话。待处理请求只在解决或执行结束时移除。徽标统一由 `navigation.ui.badge` 渲染，独立于懒加载页面的样式。

导航插件管理共享的右侧面板和分隔线。Agent 工具栏只占左列，功能页从右列顶部开始。收起对话时展开按钮移入功能页的顶层 header。使用自定义工具栏的页面通过 `chatHost()` 返回按钮挂载点，挂载点应在内容刷新时保留。各功能页通过 `navigation.ui.register` 的 `context(workdir)` 返回当前选择的可序列化快照，也可返回 Promise。提交消息时固定页面与快照，限制为 12000 个 UTF-16 单元，队列执行时不再读取当前页面。创作项目沿用首页会话，通过 page_context.resource 提交项目 ID、修订号和草图路径，由创作插件校验并加载资料。排队和启动事件的 page_resource 只记录页面和项目 ID，回放时用于匹配操作，避免把项目目录恢复为首页工作目录。原 creation 字段仍要求匹配独立会话。页面通过 chat.replies.attach 为对应回复提供加入笔记和修改建议操作，退出项目时解除绑定。

同源 WebSocket 的 `page_context`、`workspace_context` 和 `creation` 互斥。Cordis 服务 `web.workbench` 校验页面标识及快照上限，资料空间文件另按工作空间规则读取。页面数据仅作为本轮不可信背景，不改变任务目录或权限。KKApps 的宿主使用一次性 MessageChannel 请求沙箱内的界面标签，脚本验证父窗口和来源，排除隐藏、可编辑和 `data-private` 区域。200 毫秒未应答则仅传应用清单信息。应用没有调用 Agent 的接口。

## 工作空间（Workbench）

Server Runtime 装载 `workbench` 插件，提供 `web.workbench` 服务。文件系统复用服务端的工作目录选择规则，在对应目录下按需枚举和预览文件。交互式终端使用单独的同源 WebSocket，每条连接拥有一个 PTY，连接结束时释放 PTY 和 shell。终端由用户从 WebUI 启动，生命周期独立于 Agent 的消息总线及工具执行。

Workbench 和任务文件侧栏共用选区交互。WebSocket `run` 消息可携带 `file_references`，每个引用包含来源路径、原文、附近片段和可选源码行号。服务端验证数量和长度，消息处理插件在进入 Agent 前将引用作为资料附到用户消息。会话插件将原始问题与引用快照分别保存，供历史展示、重试和后续对话使用。来源路径是引用元数据，提交引用本身不触发文件读取。

工作空间通过导航插件的 `panel` 接入通用分栏，`withChat` 保留重复点击工作空间入口时打开工具首页的行为。工作空间使用专用上下文，未声明 `context` 的页面不生成 `page_context`。任务侧栏插件管理文件改动和预览，临时覆盖工作空间时保留已打开的视图。工作空间首页根据 `kkbot/webui/plugins/workbench/projects.js` 的项目定义展示入口。点击后动态导入项目模块，按首次打开顺序创建标签并复用视图。工作空间内的同源 WebSocket `run` 携带 `workspace_context`，其中 `tool` 为 `home`、`files`、`terminal` 或 `board`。首页仅提供工作目录和目录概览。文件视图提供工作目录内的相对路径 `file` 和已展开的 `directories`，看板提供当前日期的 `board` 快照字符串。服务端通过 `web.workbench.context` 在已解析的工作目录下构造有界背景信息，消息处理插件将其加入本轮模型输入，保留原始问题。工作空间对话通过 `capture_changes` 启用本轮文件差异快照，复用 `workspace_files` 事件。

WebUI 由 `workbench` 插件管理文件树、终端和面板状态。任务侧栏和工作空间共用后端 `artifacts.preview.read_preview` 和前端 `workbench/preview.js`，各自负责文件访问控制。任务侧栏的 `preview=1&assets=1` 通过会话服务 `workspace_files(session_id, run_id)` 一次获取本轮文件索引，主文件和引用资源均通过 `open_file` 核对记录版本。HTML 以纯文本或 JSON 返回，页面预览在禁用脚本的 iframe 中渲染。可选的 `assets=1` 在同一 JSON 响应中返回源码及嵌入工作目录内少量相对路径样式表和图片的预览版本，复用常规文件的访问限制。Workbench 与任务文件侧栏分别保存视图和宽度，共用分隔线行为，右侧同一时间显示一个面板。

资料空间由 Server Runtime 的 `materials` 插件提供只读 Web 接口。界面复用 Memory 插件的 SQLite 查询读取客观知识、来源和有向关系，图谱概览最多返回 60 个近期节点和 240 条边。列表和节点详情独立分页，搜索结果可聚焦到概览范围之外的节点。接口沿用本机同源限制。文件标签继续复用 Workbench 的目录和预览接口。

WebUI 的 `floating-panel` 插件提供工作区内的非模态浮窗服务，负责拖动、调整大小、边界限制和生命周期；`plan-view` 插件消费该服务及会话中的计划事件，独立渲染执行计划。计划任务执行时自动打开，关闭后可通过对话顶部的“执行计划”重新打开；重新进入会话时可查看最近一次计划，窗口本身不占用消息布局空间。

### Agent 执行策略

输入框附近的任务模式由用户手动选择。WebSocket `run` 和 HTTP 流式接口接受 `task_mode`，取值为 `general`（默认）、`research`、`code`。消息入队时固定该值，会话按任务保存，重试沿用原选择。任务级 `task-modes` 插件通过 `agent.task_mode_guidance` 提供 Markdown 指令，由 Flow 插件加入系统上下文。任务模式独立于执行策略和权限，运行期间调整选择只影响后续提交的任务。

代码模式的工程工作流由独立的任务级 `code-workflows` 插件提供，使用 Cordis 生命周期监听器接入现有内核。插件仅在代码模式注册 `load_playbook` 和短索引。内置工程 Skill 由 Skills 插件按 `label` 独立发现。ReAct 由当前模型选择工作流，读取正文和 `recommended_skills`，再按需要用 `read_skill` 读取单项正文。手动 Plan 缺少初始工具轮次，因此首次规划前会有一次短分类请求，规划使用选中流程的简要验收标准。分类失败时使用普通规划。

| Cordis 事件 | 用途 |
| --- | --- |
| `context.guidance` | 贡献任务级系统上下文片段 |
| `skills.sources` | 扩展插件贡献名称到 Markdown 资源的映射，纳入 `list_skills` 和 `read_skill`；项目内置 Skill 直接从 `kkbot/data/skills/` 发现 |
| `context.project` | 在预算计算前投影模型请求。监听器按原位置替换消息，保持顺序、数量、角色和工具调用 ID |
| `agent.before_plan` | 在正式规划前准备任务级指导 |
| `tool.finished` | 接收原始工具调用、结果与计划步骤 ID |

工作流和专项技能首次读取返回正文，后续模型请求对较早的读取结果使用摘要并保留工具消息配对，原始工具事件继续写入轨迹。工作流选择和 Bash 命令证据分别写入 `code_workflow_selected` 和 `code_command_evidence`。证据保留调用 ID、命令摘要、真实退出码和可选的计划步骤。没有退出码时保留空值。同一会话、同一工作目录的中断代码任务可通过「继续」恢复工作流和最近五条命令证据。

扩展时在 [工作流目录](kkbot/plugins/agent/code_workflows/catalog.yaml) 添加 ID、标题、触发场景、摘要和推荐的 Skill 名称，在同插件的 `playbooks/<id>.md` 写步骤。专项经验放在 `kkbot/data/skills/code-<name>/SKILL.md`，头部声明 `name: code:<name>` 和 `label: 代码`。描述用于发现，正文按需读取。修改工作流目录内容时更新目录版本。开发经验按 kkbot 现有工具和权限规则改写，来源和映射见 [pstack 移植记录](docs/pstack-development.md)。

WebSocket 的 `update_run_settings` 允许已订阅客户端更新对应任务的 `model_id`、`reasoning_effort`、`execution_mode`。消息处理插件验证参数并原子替换任务环境中的运行选项，通过 `run_settings_changed` 确认并记录当前选择，更新失败时返回非终止的 `run_settings_error`。模型请求及上下文治理在请求开始时读取当前模型，工具注册表在参数校验后读取当前工具执行模式，并统一通过授权插件处理逐次调用。工具执行超时从授权完成后开始计时。切换到安全模式会撤回未决的调用，切换到自动模式会撤回卡片并继续执行未决调用。只有安全模式启用 Bash 工作区沙箱。

任务默认进入 ReAct，WebUI 由模型按任务需要切换到计划执行。WebSocket 客户端仍可通过 `run` 的 `agent_mode: plan` 参数指定先规划，该参数与工具权限 `execution_mode` 独立。ReAct 中，任务级 `create-plan-tool` 通过工具注册表暴露 `create_plan`，校验模型提交的步骤后将计划交给循环。循环保存完整工具轮次并退出，由策略插件将同一任务交接给计划执行器。已有 ReAct 工具记录继续作为计划上下文。`create_plan` 仅在交接前可用，步骤执行和续跑不再提供此工具。

Plan 模式由 `agent.planner` 校验最多 12 个步骤的依赖图，`agent.plan_executor` 按依赖顺序为每步运行 ReAct。各步共享任务权限、截止时间和总迭代预算。每步输入包含原始请求、会话背景、已完成步骤的交接摘要和当前目标。当前步骤产生的原始工具记录保存在轨迹中。输入接近预算时尝试摘要旧会话，超限时按完整对话或工具轮次裁剪模型输入，保留当前请求和最近工具调用组。

子任务通过内部状态和摘要交接。主对话展示思考、工具进度及最终答复，计划面板展示步骤名称和状态。普通实现细节由执行器自主推进，必要澄清通过 `ask_user` 完成。规划格式错误重试一次，非结构化步骤回复另行判定，步骤失败最多重新规划两次。

`plan_created` 保存计划版本及已完成步骤的交接摘要，模型主动创建的计划标记为 `source: agent`。`plan_step` 即时保存步骤状态和结果摘要。步骤内的 `round_checkpoint` 保存完整工具轮次，`plan_step_report` 保存待判定的模型输出。中断后，同一会话在原工作目录发送「继续」，Session 插件从计划事件重建进度。执行器跳过已完成步骤，将已提交的工具轮次接回当前步骤；只有部分工具返回时，使用最近的工具事件提示模型核对已有产物。

任务级 `context.prepare` 在估算输入（含工具定义）达到可用输入预算的 70% 时触发 Auto Compact。它优先摘要旧会话与当前任务较早工具轮次中体积较大的一组，保留当前用户请求和最近完整工具轮次。摘要写回当前运行的消息列表供后续调用复用。摘要无效或调用失败时继续执行输入预算裁剪。

## 讨论空间

`discussion` 通过 Cordis 依赖 `settings` 和 `model`，向 Web Server 提供 `web.discussions` 路由安装能力。浏览器插件管理新建表单、历史列表和圆桌视图轮询。后端任务由服务进程持有，独立于浏览器连接。讨论的最新快照保存在 `~/.kkbot/data/discussions.sqlite3`，包含物料快照、当前发言者、各角色最新结论及同行回应、最近一次法官裁决和逐轮分歧评级。API 只返回物料元数据。

```mermaid
flowchart LR
  Form["讨论表单"] --> Snapshot["固定议题、角色与物料"]
  Snapshot --> Batch["按并发上限发起一批独立模型调用"]
  Batch --> Save["替换各角色最新结论并保存"]
  Save --> More{"本轮还有待发言者？"}
  More -- 有 --> Batch
  More -- 无 --> Judge["独立法官读取最新结论并裁决"]
  Judge --> Decision{"达成共识或达到轮次上限？"}
  Decision -- 是 --> Result["保存讨论结果与未解决分歧"]
  Decision -- 否 --> Batch
```

参与者只读同批开始时其他角色的最新结论，可结合自己的旧结论修订。发言状态按请求更新，结论按批次提交。同行回应只用于界面展示，每次随最新结论一起替换。法官只读每个角色的最新结论与固定背景。逐轮只记录分歧等级（共识、较低、中等、较高），历史讨论缺少评级时显示「暂无评级」。失败前已提交的批次可复用，未提交的批次在继续时重新调用模型。

Claude marketplace 的 Skill 插件由 plugin-manager 安装。运行 `kkbot plugin add owner/repo`（也接受本地 marketplace 目录），多插件仓库可加 `--plugin 名称`。每个插件的 skills 目录和随附脚本保存在 `~/.kkbot/plugins/名称@市场/skills/`，下一次任务加载上下文时生效。read_skill 返回技能目录供解析相对脚本路径，脚本仍通过原有工具权限执行。当前适配标准 skills 目录，不加载 Claude hooks、MCP 或自定义命令。

### Agent 对外接口

`agent_access/sdk` 发布 Cordis 服务 `agent.sdk`，按本轮请求选择工具、审批和提问能力。`agent_access/server` 依赖该服务，发布独立的 HTTP / WebSocket 应用工厂 `agent.server`，由 `kkbot agent-serve` 启动。装配、权限和协议见 [Agent 对外接入设计](docs/agent-access.md)。

任务级 Cordis 插件 `agent/tools/browser` 注册 `browser_use`，并管理本地 Playwright 会话。参数 `mode` 选择 `local` 或 `kkapps`，省略时兼容旧的应用预览调用。首次调用本地模式时启动本机 Playwright MCP 扩展模式子进程，通过 stdio 复用任务内的浏览器会话。连接随任务释放，网页文本作为不可信工具结果返回。历史工具白名单中的 `browser_use` 授予预览权限，`local_browser` 授予本地操作权限。
