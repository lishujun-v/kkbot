# kkbot Python 插件规范（v1 草案）

本文定义后续插件系统的目标契约；**目前只有部分接口已在 `kkbot.cordis` 中实现**，不能据此认为现有 Runtime 已支持自动加载或完整校验。

## 设计边界

插件是 Python 代码，负责向应用注册能力和管理资源；Cordis 管理插件、服务依赖、事件和生命周期；编排插件负责单次任务的服务调用顺序，loop 插件负责模型与工具循环。插件初始化依赖与任务执行顺序是不同的概念。

```text
插件配置 + Python 入口点
          │
          ▼
发现 → 校验清单与配置 → 创建插件实例 → 注册到 Cordis
                                          │
                            依赖就绪 → setup(ctx) → active
                                          │
                            注册服务 / 监听事件 / 登记清理
                                          │
                            编排插件在任务中调用相应服务
```

## 插件格式

目标方案要求每个插件类继承 `kkbot.plugins.base.Plugin` 基类，并实现以下契约。清单字段定义在插件类上。TOML 注册表加载器强制检查基类；旧版编程接口仍允许结构兼容的插件，以保持现有用法。

| 字段 / 方法 | 必需 | 格式与含义 |
| --- | --- | --- |
| `name` | 是 | 全局唯一插件 ID，小写字母、数字及内部连字符；正则 `^[a-z0-9]+(?:-[a-z0-9]+)*$`。 |
| `version` | 是 | 插件版本，采用 PEP 440，例如 `1.0.0`。 |
| `api_version` | 是 | 本契约版本，当前为字符串 `"1"`；与插件自身版本分开。 |
| `inject` | 是 | 必需服务名的 tuple，例如 `("tool.registry",)`；无依赖为 `()`。依赖的是服务，不是插件名。 |
| `provides` | 是 | 本插件承诺提供的服务名 tuple；无服务为 `()`。服务名在一个 Runtime 中全局唯一。 |
| `config_schema` | 是 | 插件配置的 JSON Schema 对象，使用 JSON Schema 2020-12；无配置使用 `{"type": "object", "additionalProperties": false}`。 |
| `setup(ctx)` | 是 | 同步或异步方法；通过 `ctx` 获取已声明服务、提供服务、注册事件与清理；成功返回 `None`。 |

服务名和事件名建议使用小写点分名称，如 `tool.registry`、`agent.run.started`；服务的接口由相应服务的 Python `Protocol` 或类型定义约定。事件通知不是服务依赖：需要服务时仍须显式声明 `inject`，不可依赖监听器注册顺序来表达插件依赖。

### 发现与配置格式

以全局配置文件显式列出插件 ID、是否启用、Python 入口和配置覆盖值；入口使用 `模块路径:类名`，也可以指向已安装的外部包。内置插件的入口统一放在 `main.py`，入口路径优先使用 `插件包.main:类名`。每个插件目录有自己的 `config.yaml`，存放该插件默认配置；无配置的插件使用空映射。`config_schema` 定义和校验合法结构。加载时先读取默认配置，再用全局配置覆盖同名项（嵌套表递归合并，其他值整体替换），最后校验合并结果；JSON Schema 的 `default` 不自动填充值。配置文件路径和缺失文件的错误处理由加载器实现，内置插件默认配置随包发布。全局配置位于 `~/.kkbot/plugins.yaml`。

类构造函数接受经校验的 `dict`，构造时不启动资源或产生外部副作用；资源在 `setup` 中创建。每个启用的插件 ID 对应一个实例，v1 不支持同一 ID 的多个实例。导入入口时 Python 会执行模块顶层代码，因此模块和各级 `__init__.py` 也应避免启动资源。

```yaml
# 插件目录的 config.yaml，无配置项时使用空映射
{}
```

```yaml
# 应用级插件注册表示例
plugins:
  inspection:
    enabled: true
    entry: kkbot.plugins.observability.inspection.main:InspectionPlugin
```

配置键 `inspection` 必须等于插件类和实例的 `name`；`entry` 是 Python 导入路径，与插件 ID 是不同概念。注册表加载器跳过禁用条目。缺少入口或默认配置、ID 不匹配、配置不合法都应在启动时给出插件 ID 和具体原因。敏感配置不写入日志；密钥来源及引用语法留待配置系统定义。Python 包 entry point 自动发现可作为后续扩展，不是本方案的前置条件。

### 目录与导入

内置插件统一位于 `kkbot/plugins/`，按功能分组；一个插件目录内可以包含其他独立插件目录。目录父子关系只表示归属，不隐含启用、依赖或级联卸载。每个插件有独立 ID、配置和生命周期。应用插件由全局配置声明，服务端及任务插件由各自的 `composition.py` 声明。

每个插件包含 `main.py`（插件类和生命周期）、`config.yaml`（默认配置）和 `__init__.py`（选择性导出公共类型、服务名和入口类）；根包 `kkbot.plugins` 可延迟导出常用入口供外部使用。插件内部优先从具体插件的公共接口导入类型和服务名，而不是从根包互相导入，以降低循环导入风险；也不直接导入其他插件的私有实现或可变服务实例。导入子包会先执行父包 `__init__.py`，因此各级入口应保持轻量。旧的包级入口 `插件包:类名` 仍支持，方便已有用户配置继续运行。

`import` 仅引用代码契约，不表示插件已挂载或服务已就绪。消费者必须在 `inject` 声明服务，并通过 `ctx.get` 获取运行时实例。服务和消费方由同一个 Runtime 装载。稳定的跨插件契约可独立放在公共接口模块，避免接口反向依赖具体实现。

## 插件示例

以下是目标接口示意；示例中的工具注册接口尚未实现。

```python
from kkbot.cordis import Context
from kkbot.plugins.base import Plugin
from kkbot.plugins.agent.tools import TOOL_REGISTRY, ToolRegistry

class BashToolPlugin(Plugin):
    name = "bash"
    version = "1.0.0"
    api_version = "1"
    inject = (TOOL_REGISTRY,)
    provides = ()
    config_schema = {
        "type": "object",
        "properties": {"timeout_seconds": {"type": "integer", "minimum": 1}},
        "required": ["timeout_seconds"],
        "additionalProperties": False,
    }

    def __init__(self, config: dict):
        self.timeout = config["timeout_seconds"]

    async def setup(self, ctx: Context) -> None:
        registry: ToolRegistry = ctx.get(TOOL_REGISTRY)
        # registry.register 返回可重复调用的注销函数。
        unregister = registry.register("bash", "Run a shell command.", {
            "type": "object", "properties": {"command": {"type": "string"}},
            "required": ["command"], "additionalProperties": False,
        }, self.execute)
        ctx.effect(unregister)

    async def execute(self, command: str):
        # 实际实现应使用项目定义的工具输入 / 输出协议。
        raise NotImplementedError

```

插件提供服务时，在 `setup` 中调用 `ctx.provide("服务名", service)`；注册到其他服务产生的资源，应立即用 `ctx.effect(cleanup)` 登记清理。

任务工具注册接口为 `registry.register(name, description, parameters, handler, *, parallel_safe=False)`。可安全重叠的只读 handler 可以显式声明 `parallel_safe=True`。其余工具在同一任务内独占执行。模型仍应把依赖前一调用结果的操作放到下一轮。

## 合格与可运行的判定

1. **发现和静态校验**：入口存在且为 `Plugin` 子类；所需字段齐全、类型正确；ID 唯一、版本合法且 API 兼容；服务名非空、无重复；配置符合 schema；`inject` 与 `provides` 不得交叉。
2. **依赖校验**：所有启用插件的 `provides` 中，每个必需服务恰有一个提供者；缺失、多提供者和循环依赖应报告涉及的插件与服务。独立插件的启动顺序不作为业务语义。
3. **激活校验**：依赖服务就绪后调用 `setup`；成功后实际提供的服务集合必须与 `provides` 完全一致，才标记为 `active` 并允许下游激活。未声明的服务、缺少承诺的服务或启动异常都应失败并回滚本插件已登记资源。
4. **运行与退出**：只能通过 `ctx.get` 读取已声明的依赖或自身服务；服务与监听器属于注册它们的插件。卸载时先停止任务并等待在途调用，再按依赖逆序清理；清理失败应报告，其他清理仍继续。

符合格式不等于行为一定正确或安全：插件是运行在当前进程中的 Python 代码，加载和执行均具备该进程的权限。具体能力还须遵守对应服务接口并通过测试。

## 状态与数据边界

`Context` 是插件生命周期内的能力入口，不是任务共享状态。插件级服务可以持有共享资源；每次 Agent 任务使用独立的运行状态，由任务入口创建并传给服务，避免并发任务互相覆盖。服务之间通过 Result 契约交换状态更新；插件之间不直接修改彼此内部变量。

## 当前实现与后续工作

内置 Agent 插件已通过 `kkbot.plugins.loader` 和 Cordis 接入，每次运行创建独立 Runtime。加载器检查元数据、JSON Schema、配置、服务提供者、缺失依赖和循环；Cordis 在激活时检查实际提供的服务，并在失败时回滚。编程接口通过 `run_agent(..., plugins=..., plugin_configs=...)` 注入插件类和配置。

`~/.kkbot/plugins.yaml` 由 `kkbot start` 加载：检查启用插件的基类、ID、配置及服务依赖。settings、model、agent、server 使用应用级 Runtime；每次任务仍由独立 Runtime 加载编排、循环和能力插件。未完成的目标服务插件保持禁用，启用后会明确报错；编排条目属于任务级插件，不应加入应用级 Runtime。尚无 entry point 自动发现。插件包通过 import 引用服务契约、通过 `inject` 声明运行时依赖；import 不会自动挂载依赖。`environment` 是宿主注入模型和运行配置的内部特殊插件，其构造方式不同于面向外部插件的约定。任务结束后才关闭 Runtime；通用热卸载和跨任务在途调用协调尚未实现。任务服务的具体接口和现有拆分见 [ARCHITECTURE.md](ARCHITECTURE.md)。

兼容性：`requires` 是旧版 `inject` 的别名；新插件统一声明 `name`、`inject` 和 `provides`。跨插件共享的 `Result` 和 `apply_result` 定义在 `kkbot.contracts`；原有 `kkbot.plugins.agent.orchestrator.Result` 导入仍可使用。

### 用户澄清工具

`agent/tools/ask_user` 是任务级工具插件，通过 `tool.registry` 注册工具；服务端 `QuestionBrokerPlugin` 管理等待中的问题。任务通过 `Config.ask_user` 接收交互能力，非交互运行时返回明确错误。WebSocket 推送 `user_question`（包含 `request_id`、`question_type`、问题和选项），客户端以 `user_answer` 返回关联的 `run_id`、`request_id` 和 `answer`；服务端验证回答并以 `user_question_resolved` 确认。问题和回答会记录在会话事件中。请求受任务总超时约束，任务结束或取消时清理。有会话的任务断线时保留待回答的问题，重连后可继续回答。
