# kkbot 插件内核

`kkbot.cordis` 是参考 dsh / Cordis 设计的 Python 异步插件内核，已通过任务级 Runtime 接入 Agent。它不是 Cordis 的源码移植，不能加载 TypeScript 插件，也不声称与 Cordis 完全兼容。

```python
import asyncio
from kkbot.cordis import Runtime

class Tools:
    name = 'tools'
    inject = ()

    async def setup(self, ctx):
        ctx.provide('tools', {'bash': 'example'})

class BashConsumer:
    name = 'consumer'
    inject = ('tools',)

    async def setup(self, ctx):
        tools = ctx.get('tools')
        ctx.on('tool.executed', lambda name: print(name, tools))

async def main():
    runtime = Runtime()
    try:
        # 消费者可以先注册；依赖不存在时会保持 pending。
        await runtime.mount(BashConsumer())
        await runtime.mount(Tools())
        runtime.ensure_ready()
        await runtime.serial('tool.executed', 'bash')
    finally:
        await runtime.close()

asyncio.run(main())
```

- `Runtime.mount(plugin)` 返回插件的 `Fiber`，状态为 `pending` 或 `active`；依赖服务出现后等待中的插件会自动激活。`pending()` 查看缺失服务，`ensure_ready()` 在启动检查时报告未就绪的插件。启动失败的插件处于 `failed`，移除后可重新挂载。
- `ctx.provide(name, value)` 注册服务；`ctx.get(name)` 只允许读取声明在 `inject` 中的服务，或者本插件自己提供的服务。服务名在运行时全局唯一。
- `ctx.on(event, callback)` 注册监听器并返回可重复调用的注销函数。`ctx.effect(cleanup)` 登记已创建资源的同步或异步清理函数；服务与监听器自动登记清理。启动失败回滚已登记资源，卸载时按逆注册顺序清理，多个清理错误会汇总。
- `serial(event, *args)` 顺序等待监听器并返回结果列表；`parallel(event, *args)` 等待所有监听器并在失败时汇总错误；`waterfall(event, final, *args)` 依次调用监听器 `(*args, next_)`，调用 `await next_()` 才会继续，最终调用 `final()`，`next_` 最多调用一次。这些是本实现的约定，不与 Cordis 所有同名事件语义等同。
- `unmount(name)` 先按依赖逆序停用并清理所有传递依赖者，再卸载提供者；依赖者保留为 PENDING。重新挂载兼容服务提供者后，Cordis 按依赖顺序重新激活它们。`close()` 同样先清理消费者，再清理服务提供者。

## 当前边界

支持通过显式卸载和挂载替换服务，但不提供原子替换、代码热重载或子作用域。插件启动与清理过程中不能递归调用同一 Runtime 的生命周期方法；运行时由同一个 asyncio 事件循环管理。事件派发与插件卸载并不互相等待，调用方需要先停止并等待在途事件，再卸载其监听插件。异步资源应在获取后立即通过 `ctx.effect` 登记清理；没有登记的外部资源不能自动回滚。

Agent 通过任务级 Runtime 加载内置插件，编排和循环步骤的事件通过现有 observe 回调输出，尚未接入事件总线。
