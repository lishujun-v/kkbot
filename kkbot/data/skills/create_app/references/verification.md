# KKApps 验收与发布

## 验证开发产物

1. 执行应用已有的构建和测试命令。以用户操作写出主要验收场景，按适用情况覆盖空状态、无效输入、边界值和窄屏。
2. 对最终包运行 `kkbot app validate <包目录>`。从 kkbot 源码目录也可用 `uv run kkbot app validate <包目录>`。清单校验负责检查 ID、路径和入口。页面交互需要单独验收。

## 发布到广场

- 源码和测试留在当前工作区。调用 `publish_app(path="local.my-app")` 发布产物，工具会验证完整包后移入 `~/.kkbot/apps/<id>/`。更新用户指定的同一应用时使用 `replace: true`，旧版本会留在隐藏备份目录。出现同 ID 冲突时先核对应用身份。
- 模式为「授权」时，通过输入框上方的授权卡片确认。安全模式下，请用户切换到授权模式再继续发布。用户明确要求只交源码时可跳过。
- 安装后进入 `/#kkapps/<id>`。应用打开失败时检查 `GET /api/kkapps` 的 `apps` 和 `issues`，然后修复包或安装位置。

## 实测 KKApps iframe

调用 `browser_use`（`mode=kkapps`）。同一个 App 的多个场景在发起任务的 WebUI 右侧侧栏复用一个标签页。每个场景都会重新加载应用，再按顺序在沙箱 iframe 中运行。预览中的虚拟光标在首次点击后会留在最后的位置，后续场景继续从那里移动。授权模式下先等待用户批准。使用能唯一定位的 CSS 选择器，例如 `#start` 或 `[data-testid="result"]`。

```json
{
  "mode": "kkapps",
  "app_id": "local.my-app",
  "steps": [
    {"action": "fill", "selector": "#amount", "value": "24"},
    {"action": "click", "selector": "#calculate"},
    {"action": "expect_text", "selector": "#result", "value": "48"}
  ]
}
```

- `inspect` 读取当前可见文本，`expect_visible` 验证可见状态。也可用 `select` 选择原生下拉框值，用 `press` 派发按键事件。窄屏场景设置 `viewport: "mobile"`，最大宽度为 390px。检查工具返回的实际宽高。点击和按键使用 DOM 事件，涉及浏览器原生弹窗、可信用户手势或复杂拖拽时需要手工验证。
- 每个主要按钮都验证其业务结果，例如出现确认文字、列表增加一行或状态切换。点击成功本身只证明浏览器完成了点击。交互步骤必须使用发布包的真实脚本和样式。
- 检查返回的 `steps` 和 `app_errors`。若有失败，修复后重建并通过 `publish_app(replace=true)` 更新自己刚发布的应用，再重跑相关场景。仍失败时说明具体步骤。隔离的 iframe 可能只报告外部脚本的 `Script error.`，可结合应用已有测试定位。页面关闭、切换或断线时，回到发起任务的对话再试。
