# WebUI 动效现状侦察（improve-animations · Phase 1）

侦察时间：2026-12-10 · 分支 `dev` · HEAD `8191efe` 上游技能已归档于 `docs/emilkowalski-skills/`

方法：按 `docs/emilkowalski-skills/improve-animations/SKILL.md` 的 Phase 1 与
`docs/emilkowalski-skills/AUDIT.md` 的 "How to audit" 扫描清单执行，全部结论均落到 `file:line`。
本轮**只读**，未改动任何前端代码。

扫描范围：`kkbot/webui/` 下 12 个 CSS（4205 行）、53 个 JS（8389 行）、`index.html`；`kkbot/webui/vendor/` 仅 xterm，排除。

---

## 1. 技术栈

| 项 | 结论 | 依据 |
|---|---|---|
| UI 框架 | **无**。原生 ES Module + 自研插件运行时 | `kkbot/webui/index.html:30` `<script type="module" src="/main.js">`；`kkbot/webui/core/runtime.js`（49 行，provide/inject） |
| 动效库 | **无**。无 Motion / Framer Motion / GSAP / anime.js | 全量 grep `react`、`motion@`、`gsap`、`anime.js` 零命中 |
| 组件库 | **无**。无 Tailwind / Radix / Base UI / shadcn | 同上 |
| 动效实现方式 | 手写 CSS `transition` / `@keyframes`；JS 只做状态切换（`hidden`、`classList`） | 见 §2 |
| 构建 | 无构建步骤，CSS/JS 直接由后端静态托管 | `kkbot/webui/` 无打包配置 |
| 唯一第三方前端资源 | `kkbot/webui/vendor/xterm`（终端） | `ls kkbot/webui/vendor` |

**对动效工作的直接影响**

1. **没有 `var(--transform-origin)` 可用。** Radix / Base UI 会把触发器位置注入到弹层，这里必须自己写 `transform-origin`，或自己用 CSS 变量传。
2. **没有 `transitionend` 之外的编排层。** 任何"进入动画只放一次"的判断都要自己记账（`WeakSet` / `dataset`），因为 DOM 会被重建（见 §5）。
3. **没有 `prefersReducedMotion()` hook。** 目前靠纯媒体查询兜底，够用；只有 JS 驱动的动画才需要补。
4. **无构建 = 无 autoprefixer。** 新特性（`@starting-style`、`interpolate-size`、`::details-content`）能否用取决于用户浏览器，不能用 `@supports` 之外的降级手段以外的假设。

---

## 2. 动效资产分布

### 2.1 总量

| 指标 | 数量 | 说明 |
|---|---|---|
| `transition:` 声明 | 28 | 其中 5 条是 `transition: none`（reduced-motion / 拖拽期关闭） |
| `animation:` 声明 | 15 | 其中 7 条是 `animation: none`（reduced-motion 兜底） |
| `@keyframes` | 7 | |
| `@media (prefers-reduced-motion…)` 块 | 12 | 覆盖度意外地好，见 §4 |
| `:hover` 规则 | 100 个选择器 / 115 处 | |
| `:active` 规则 | **1** | `materials/style.css:137` 仅 `cursor: grabbing`，**全站零按压反馈** |

> 计数口径：`transition:` / `animation:` / `@keyframes` / `:hover` / `:active` 均按 CSS 文本中出现的次数统计（`grep -o`），不区分是否位于 `@media` 内。
> hover 与 transition 的**重叠关系**（哪些 hover 的目标元素带过渡）无法用行级 grep 可靠判定，见 §8 第 1 条的区间估计。

### 2.2 按文件分布 —— 动效高度集中在 4 个文件

| 文件 | transition | animation | @keyframes | :hover | 备注 |
|---|---|---|---|---|---|
| `sidebar.css` | **11** | 2 | 0 | 14 | 侧栏折叠 / 拖拽 / 移动端抽屉，唯一有"设计过"的动效 |
| `theme.css` | 6 | 0 | 0 | **42** | 视觉主题层，42 个 hover 只有 6 条 transition |
| `conversation.css` | 1 | **8** | **4** | 18 | 主要靠 keyframes |
| `plugins/kkapps/style.css` | 6 | 2 | 1 | 3 | 唯一自带完整 reduced-motion 的插件 |
| `ui.css` | 4 | 0 | 0 | 14 | 全是 details 箭头旋转 |
| `discussion.css` | 0 | 3 | 2 | 8 | 只有环境动画 |
| `appearance.css` | 0 | 0 | 0 | 0 | |
| `workbench.css` | 0 | 0 | 0 | 3 | 有 hover 无过渡 |
| `plugins/creation/style.css` | 0 | 0 | 0 | 3 | 有 hover 无过渡 |
| `plugins/evolution/style.css` | 0 | 0 | 0 | 3 | 有 hover 无过渡 |
| `plugins/materials/style.css` | 0 | 0 | 0 | 6 | 有 hover 无过渡 |
| `plugins/settings/models/style.css` | 0 | 0 | 0 | 1 | 有 hover 无过渡 |

**结论：6 个文件（含 16 条 hover 规则）完全没有动效声明。** 动效不是"全站统一规范"，而是逐个文件各自长出来的。

### 2.3 全部 23 条有效 transition（去掉 5 条 `none`）

| # | 位置 | 声明 | 属性类别 |
|---|---|---|---|
| 1 | `theme.css:6` | `.new-chat` `background .2s` | paint |
| 2–3 | `theme.css:10` | `#composer` `border-color .2s, box-shadow .2s` | paint |
| 4 | `theme.css:10` | `#send` `background .2s` | paint |
| 5 | `theme.css:44` | `.model-picker-group>summary::before` `transform .15s` | composite |
| 6 | `theme.css:181` | `.trace-row summary:after` `transform .16s` | composite |
| 7 | `ui.css:20` | `.tool-message .tool summary:before` `transform .15s` | composite |
| 8 | `ui.css:77` | `.run-process>summary::before` `transform .15s` | composite |
| 9 | `ui.css:77` | `.process-tool .tool summary::before` `transform .15s` | composite |
| 10 | `ui.css:79` | `.process-thinking>summary::before` `transform .15s` | composite |
| 11 | `sidebar.css:57` | `.rail-link/.rail-control` `color 130ms ease, background-color 130ms ease` | paint |
| 12 | `sidebar.css:94` | `.sidebar-shell` **`width 360ms`** | **layout** |
| 13 | `sidebar.css:104` | `.sidebar` `opacity 180ms ease-out` | composite |
| 14 | `sidebar.css:109` | `.sidebar` **`opacity 150ms ease-in`**, `transform 245ms` | composite |
| 15 | `sidebar.css:129` | `.sidebar-resize::before` `opacity 140ms ease` | composite |
| 16 | `sidebar.css:141` | `.sidebar-resize > span` `opacity 140ms ease, transform 240ms` | composite |
| 17 | `sidebar.css:215` | `.sidebar-scrim` `opacity 220ms ease`（≤860px） | composite |
| 18 | `sidebar.css:225` | `.sidebar-shell` `transform 340ms, visibility 340ms`（≤860px） | composite |
| 19 | `sidebar.css:231` | `.sidebar` `transform 340ms`（≤860px） | composite |
| 20 | `conversation.css:402` | `.context-usage::before` `inline-size 180ms ease-out`（no-preference 内） | **layout** |
| 21 | `plugins/kkapps/style.css:32` | `.kkapps-app-tile` `background-color .16s ease` | paint |
| 22 | `plugins/kkapps/style.css:44` | `.kkapps-app-mark` `transform .16s ease` | composite |
| 23 | `plugins/kkapps/style.css:98` | `.kkapps-preview-card` `transform 220ms cubic-bezier(.16,1,.3,1)` | composite |
| 24 | `plugins/kkapps/style.css:111` | `.kkapps-preview-pointer` `transform 70ms ease-out` | composite |

**属性类别统计**：composite 16 条、paint 6 条、**layout 2 条**（`width`、`inline-size`）。
无一条 `transition: all`。无 `top/left/margin/padding/height` 过渡。
→ **性能纪律整体良好**，这是好消息。

### 2.4 全部 7 个 @keyframes

| 名称 | 位置 | 用途 | 时长 | 类型 |
|---|---|---|---|---|
| `conversation-status-spin` | `conversation.css:116` / 用于 `:114`、`sidebar.css:399` | 运行中 spinner | `.85s linear infinite` | 环境循环 |
| `confirmation-enter` | `conversation.css:241` / 用于 `:222` | 审批卡进入 | `150ms ease-out` | 进入 |
| `model-effort-drift` | `conversation.css:739` / 用于 `:715` | 思考强度条漂移 | `var(--effort-speed,14s) linear infinite` | 环境循环 |
| `artifact-enter` | `conversation.css:909` / 用于 `:905` | **右侧面板进入**（挂在 `.right-panel` 容器上，非产物卡片） | `180ms ease-out` | 进入 |
| `discussion-voice` | `discussion.css:359` / 用于 `:356` | 发言声波 | `950ms ease-in-out infinite alternate` | 环境循环 |
| `discussion-adjudicate` | `discussion.css:375` / 用于 `:374` | 裁判席呼吸 | `1.7s ease-in-out infinite alternate` | 环境循环 |
| `kkapps-preview-click` | `plugins/kkapps/style.css:125` / 用于 `:123` | 预览指针点击 | `180ms ease-out both` | 状态反馈 |

**只有 2 个"进入动画"**（`confirmation-enter`、`artifact-enter`），都是 keyframes。
`kkapps-preview-click` 是 `both` 填充的一次性反馈，可重复触发 → keyframes 在这里是**正确**选择（重放语义正是想要的）。

### 2.5 死规则 —— ⚠️ 本节原判已被 Phase 2 推翻

本节原判定 `conversation.css:1052-1054` 是「没有作用对象的死兜底规则」，理由是 grep 未找到 `.right-panel` 的
`animation` 声明。**该结论错误**：`.right-panel`（`conversation.css:895`）在 `:905` 声明了
`animation: artifact-enter 180ms ease-out;`，原 grep 漏掉了跨行书写。

因此 `conversation.css:1053` 的 `.right-panel { animation: none; }` 是**正确生效**的 reduced-motion 兜底，
**不是死代码，不需要清理**。详见 `docs/webui-motion-audit.md` §3.1 R-01 / R-02。

教训：对 `theme.css` / `ui.css` 这类「一行多规则」的紧凑写法，以及跨行声明，
单行 `grep "selector.*animation"` 会漏报；必须按规则块解析后再判定。

---

## 3. 现有 token / 约定

### 3.1 动效 token 只有一个

```css
/* kkbot/webui/sidebar.css:15-18 */
.app {
  --rail-width: 68px;
  --sidebar-motion: cubic-bezier(.19, 1, .22, 1);
}
```

被 `sidebar.css:94, 109, 141, 225, 231` 共 5 处引用。定义在 `.app` 上（不是 `:root`），且命名带 `sidebar-` 前缀 —— 其他模块即使想复用也不会去引用一个带侧栏语义的变量。

第二处曲线是手打的：

```css
/* kkbot/webui/plugins/kkapps/style.css:98 */
transition: transform 220ms cubic-bezier(.16, 1, .3, 1);
```

`cubic-bezier(.19,1,.22,1)` 与 `cubic-bezier(.16,1,.3,1)` —— 两条**几乎一样但不同**的强 ease-out。这正是 `AUDIT.md` §7 的"两个几乎一样的自定义缓动"。

### 3.2 easing 关键字用量

| 关键字 | 次数 |
|---|---|
| `ease` | 7 |
| `ease-out` | 6 |
| `linear` | 5 |
| `ease-in-out` | 2 |
| **`ease-in`** | **1** ← `sidebar.css:109`，`AUDIT.md` §2 的"always a bug" |

### 3.3 时长：12 个手打值，无刻度

去掉无限循环的环境动画（850ms / 950ms / 1.7s / 14s），UI 交互时长共 **12 个不同取值、21 处声明**：

```
70   130  140  150  160  180  200  220  240  245  340  360   (ms)
```

其中 `240` 与 `245`、`150` 与 `160` 属于肉眼无法区分的重复值。

**单位风格也不统一**：`theme.css` / `ui.css` / `ui.css` 用 `.2s` `.15s` `.16s`（秒、前导零省略），
`sidebar.css` / `conversation.css` / `kkapps` 用 `130ms` `360ms`（毫秒）。两套风格来自不同时期的书写习惯。

### 3.4 已有的良好约定（应保留）

- ✅ 无 `transition: all`
- ✅ 无 `transition` 驱动 `top/left/height/margin/padding`（仅 `width` 与 `inline-size` 两处，且都是有意的布局推动）
- ✅ 12 处 `prefers-reduced-motion` 兜底，覆盖每一个 keyframes 和关键 transition
- ✅ 拖拽期间显式关闭过渡：`sidebar.css:111` `.sidebar-resizing … { transition: none }`
- ✅ `conversation.css:401` 用 `@media (prefers-reduced-motion: no-preference)` **正向**包裹新增动效，而不是事后取消 —— 这是全仓库最规范的一处
- ✅ 标题字距已按 `ui-cheatsheet` 收紧：`theme.css:5,8,11` 与 `discussion.css:52,485` 均为 `letter-spacing:-.025em` / `-.02em`

---

## 4. 无障碍现状

| 检查项 | 结论 |
|---|---|
| `prefers-reduced-motion` | **12 处**，含全局兜底 `theme.css:12`：`*` 的 `transition-duration`/`animation-duration` 设为 `.01ms !important` |
| 兜底方式的问题 | 全局 `.01ms` 把**所有**反馈一起抹掉，包括 `opacity`/`color` 这类 `AUDIT.md` §6 明确要求保留的。属于"nuke all feedback"型实现 |
| `transitionend` 可靠性 | `.01ms` 下事件仍会触发，但**时序不可靠**；任何依赖 `transitionend` 的 JS 编排需要定时器兜底 |
| `@media (hover: hover) and (pointer: fine)` | **0 处**。100 条 hover 选择器全部裸奔 → 触屏上首次点按即粘住 hover 态 |
| `backdrop-filter` 无 `prefers-reduced-transparency` | **0 处**门控。非前缀声明共 **12 条**，其中 **11 条是 `blur()`**（`theme.css` 4、`conversation.css` 3、`evolution` 2、`appearance.css` 1、`materials` 1），1 条是 `sidebar.css:325` 的 `backdrop-filter:none` 重置；另有 7 条 `-webkit-` 前缀重复。blur 半径（不含前缀重复）：20px ×8、12px ×2、22px ×1 |
| `prefers-contrast: more` | **0 处** |
| `:focus-visible` | 有，`theme.css:12` 全局 `outline:2px solid #727272`；`#prompt:focus-visible{outline:0}` 单独去掉（textarea 合理） |

---

## 5. 关键渲染约束（决定哪些动效根本不能做）

这三条是本次侦察**最重要的发现**，任何进入动画方案都必须先绕开它们。

### 5.1 消息列表每帧全量重建

```js
// kkbot/webui/plugins/chat/main.js:478-479
if(messages.parentNode!==conversation)conversation.replaceChildren(messages);
messages.replaceChildren();
```

`render()` 每次都清空 `messages` 再按 `current.runs` 重新 `createElement` 全部消息。
`model_delta` 走 `requestAnimationFrame` 节流（`chat/main.js:995-1003`，`renderPending` 标志位合并同一帧内的多次增量），即**流式输出期间每帧重建整棵消息树**。

后果：
- 挂在 `.message` 上的 CSS `animation` **每帧从 0 重播** → 消息会持续抖动
- 挂在 `.message` 上的 CSS `transition` **不生效**（元素是新建的，没有起始态）
- 这正是 `emilkowalski-skills/animation-performance` 与 `review-animations` 的"keyframes 不可中断"红线

### 5.2 自动跟随滚动是硬跳

```js
// kkbot/webui/plugins/chat/main.js:115
element.scrollTop = position.follow ? element.scrollHeight : position.top;
```

配合 `ui.css:8` `.conversation{scroll-behavior:auto}`。流式输出时视口逐 token 硬跳，无平滑。
（注意：`scroll-behavior: smooth` 在逐 token 场景下是**反模式**，会让滚动永远追不上；这里需要的是节流后的平滑，不是 CSS smooth。）

### 5.3 输入框自增高直接赋值 height

```js
// kkbot/webui/plugins/chat/main.js:655
const resizePrompt=()=>{promptInput.style.height='auto';promptInput.style.height=Math.min(promptInput.scrollHeight, 200)+'px';};
```

`height:auto` 读 `scrollHeight` 会强制同步布局（layout thrash），且 height 是 layout 属性，不能简单加 transition。

### 5.4 其他全量重建点（同类风险，频率低）

`replaceChildren(` 共 **63 处调用**（22 个文件），其中**清空式 `replaceChildren()`（无参，即全量重建）28 处，分布在 16 个文件**。
高频的只有 `chat/main.js:479`（消息）与 `chat/main.js:371`（历史列表）。其余（设置、素材、讨论、进化、工作台）都是页面级切换时重建，**可以安全做进入动画**。

---

## 6. 产品气质

从 `theme.css:1-11` 与整体视觉读取：

| 维度 | 现状 |
|---|---|
| 色板 | **纯灰阶**。`--accent:#727272`、`--ink:#282828`、`--muted:#727272`、`--line:#e5e5e5`、`--surface:#fcfcfc`、`--panel:#f1f1f1`。**无彩色强调色** |
| 字体 | 系统栈 `-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei"`，无自定义字体 |
| 字距 | 标题 `letter-spacing:-.025em`（已收紧） |
| 圆角 | 6–18px，输入框 16px、弹窗 18px、按钮 8–9px |
| 阴影 | 极轻：`0 8px 28px #3131310a`（4% 不透明度） |
| 主题 | 亮/暗双主题（`[data-theme=dark]`）+ 可自定义背景图（`#workspace-background`）+ `--surface-opacity` 透明度滑杆 |
| 密度 | 会话优先，正文 14px / 行高 1.85，最大宽 736–800px |

**按 `AUDIT.md` §7 的映射**：这是 **crisp professional dashboard** 一档，且比典型 dashboard 更克制（连强调色都没有）。

→ 动效人格应当是：**短、快、无弹性、无弹跳、无装饰性 stagger**。
→ 任何 spring 的 bounce 必须为 0 或接近 0；不要引入 overshoot。
→ "delight budget" 应该几乎不花：本应用**没有** onboarding、空状态引导、成功庆祝这类低频时刻（唯一勉强算的是欢迎页 `chat/main.js:480`「Hey，你来啦！」，但它每次新建会话都出现，属"数十次/天"档，不配 delight）。

---

## 7. 使用频率分级表

按 `AUDIT.md` §1 的四档。**Continuous** 是我加的第 0 档：程序驱动、非用户触发、每秒可多次。

### Tier 0 — Continuous（程序驱动，非用户触发）

| 界面 | 位置 | 现状动效 | 判定 |
|---|---|---|---|
| 流式消息渲染 | `chat/main.js:478-479` | 无（但每帧重建 DOM） | **禁止加动画** |
| 自动跟随滚动 | `chat/main.js:115` | 无（硬跳） | 需节流平滑，非装饰动画 |
| 运行中 spinner | `conversation.css:114`、`sidebar.css:399` | `.85s linear infinite` | ✅ 正确（linear + 循环） |
| 思考强度条漂移 | `conversation.css:715` | `14s linear infinite` | ✅ 正确 |
| 讨论声波 / 裁判呼吸 | `discussion.css:356,374` | `950ms` / `1.7s` infinite | ✅ 正确（低频页面 + 环境动画） |

### Tier 1 — 100+ 次/天 → **永不加动画**

| 界面 | 位置 | 现状动效 | 判定 |
|---|---|---|---|
| 输入框自增高 | `chat/main.js:655` | 无 | **保持无动画**；只做性能优化 |
| 发送按钮 | `theme.css:10` | hover `background .2s`；**无 `:active`** | 只补 100–160ms 按压反馈 |
| 输入框聚焦 | `theme.css:10` | `border-color/box-shadow .2s` | 压到 ≤150ms |
| 左侧 rail 导航切换 | `sidebar.css:57,71,72,77` | color/bg `130ms ease`；**选中指示条 `::before` 无过渡** | 指示条可加位移过渡（是"屏内移动"，不是页面转场） |
| 会话列表项 hover | `theme.css:5`、`sidebar.css` | **无过渡，瞬时** | 补 ≤120ms 颜色过渡 |
| 页面切换（rail → 各插件页） | `navigation/main.js:20-35` `panel.hidden` | 无 | **禁止加页面转场**（此前设计稿的 P1 应删） |
| 执行过程 details 展开 | `ui.css:77,79`、`theme.css:44,181` | 箭头 `transform .15s`；内容无过渡 | 箭头已合规；内容展开见 §8 |
| 斜杠命令面板 | `slash-commands.js:56` | 无 | 高频，最多 125–150ms 淡入 |
| 附件预览增删 | `chat/main.js:657` | 无 | 高频，克制 |
| 待处理队列显隐 | `chat/main.js:611` | 无 | 高频，克制 |

### Tier 2 — 数十次/天 → **考虑删除或大幅缩减**

| 界面 | 位置 | 现状动效 | 判定 |
|---|---|---|---|
| 侧栏折叠/展开 | `sidebar.css:94,104,109` | `width 360ms` + `opacity 150ms ease-in` + `transform 245ms` | 超预算 + ease-in 违规 |
| 侧栏拖拽手柄 | `sidebar.css:129,141` | `opacity 140ms` + `transform 240ms` | 基本合规 |
| 历史搜索面板 | `sidebar.css` 附近 | `opacity 140ms` | 合规 |
| 新建会话按钮 | `theme.css:6` | hover `background .2s`；无 `:active` | 补按压 |
| 模型选择器弹层 | `theme.css:42` `.model-picker-menu` | **无（瞬时显隐）** | 缺进入；需 `transform-origin` |
| 执行模式 / 任务模式下拉 | 原生 `<select>` | 原生 | 不动 |
| 移动端抽屉侧栏 | `sidebar.css:215,225,231` | `opacity 220ms` + `transform 340ms` + scrim | 超预算（drawer 例外可放宽，但 340ms 偏慢） |
| 审批卡进入 | `conversation.css:222` | `confirmation-enter 150ms ease-out`（keyframes） | 时长对，但 keyframes 不可中断 |
| 历史项操作菜单 | `sidebar.css` `.history-actions` | 无 | 需 `transform-origin` |

### Tier 3 — 偶发 → **标准动效预算**

| 界面 | 位置 | 现状动效 |
|---|---|---|
| 设置弹窗 | `index.html:30` `<dialog id="settings-dialog">`、`theme.css:11` | **无**（原生瞬时弹出，backdrop 无过渡） |
| 服务商/模型编辑弹窗 | `settings/models/main.js:65,284` `#provider-dialog` | **无** |
| 项目选择器 | `chat/project-picker.js:4,77` | **无**（仅 `::backdrop` 有背景色 `theme.css:166`） |
| 轨迹弹窗 | `trajectory/main.js:47,101` | **无** |
| 进化弹窗 | `evolution/main.js:576` `.evolution-dialog` | **无** |
| 讨论表单弹窗 | `discussion/form.js:7,212` | **无** |
| 创作中心新建弹窗 | `creation/main.js:200` `.creation-dialog` | **无** |
| 右侧面板（产物/计划） | `core/right-panel.js`、`conversation.css:895,905` | `artifact-enter 180ms ease-out` ✅（面板从右滑入；原记「无」是 §2.5 的误判，已更正） |
| 浮层面板 | `conversation.css:1059` `.floating-panel` | **无** |
| kkapps 预览卡 | `plugins/kkapps/style.css:98,111,123` | `220ms` 强 ease-out + `70ms` 指针 + `180ms` 点击 keyframes ✅ |
| 各插件页进入（创作/讨论/进化/素材/工作台/kkapps/日程/图谱） | `navigation/main.js:30` `panel.hidden` | **无**（且**不应加**：rail 导航属高频档，见 audit R-13） |

> 7 个 `<dialog>` 全部零动效，是"偶发档"最大的一块空白 —— 也是**最安全**的一块，因为 dialog 内容不会被 JS 重建。

### Tier 4 — 罕见 → delight budget

| 界面 | 位置 | 现状 |
|---|---|---|
| 欢迎空状态 | `chat/main.js:480`「Hey，你来啦！」 | 无动画。**但每次新建会话都出现 → 实际是 Tier 2，不配 delight** |
| 执行图谱节点流转 | `index.html:30` `#flow` + `flow/main.js` | 无动画（节点状态切换） |
| 讨论圆桌 SVG 图谱 | `discussion/roundtable.js:241` | 无进入动画 |
| 素材知识图谱 | `materials/graph.js` | 无进入动画 |

**结论：本应用几乎没有真正的 Tier 4 时刻。** 这进一步确认动效人格应压到"克制"以下 —— 不是"中等强度"，而是"几乎只做反馈与连续性，不做装饰"。

---

## 8. 侦察阶段就暴露的结构性问题（留给 Phase 2 逐条验证）

按杠杆排序，**尚未逐条复核，不作为结论**：

1. **100 条 hover 选择器中，绝大多数是瞬时颜色跳变。** → Phase 2 已用规则块解析定论：115 个 `:hover` 实例中 **16 个被过渡覆盖、99 个瞬时**，去亮/暗主题变体与伪元素后为 **71 个逻辑交互**；改动属性几乎全是颜色（`background` 72、`color` 16、`opacity` 5），带位移的仅 1 处。见 `docs/webui-motion-audit.md` F-02。
2. **全站零 `:active`。** 100+/天的发送按钮按下去没有任何反馈（`ui-cheatsheet` 的 button press 是最高频交互）。
3. **`sidebar.css:109` 的 `ease-in`** 是 `AUDIT.md` §2 标注"always a bug"的唯一命中。
4. **12 个手打时长 + 2 条近似重复的 cubic-bezier + 0 个可复用 token** → 无统一刻度（`AUDIT.md` §7）。
5. **`width 360ms`（layout 属性 + 超预算）** 与 `inline-size 180ms`。侧栏推动内容是有意的，但 360ms 偏慢。
6. **7 个 dialog 零进入动效**，且 `::backdrop` 无过渡（`ui.css:2` 只给了背景色）。
7. **弹层无 `transform-origin`**：`.model-picker-menu`（`theme.css:42`）、`.history-actions`、`.composer-picker` 等。
8. **11 条 `backdrop-filter: blur()` 无 `prefers-reduced-transparency` 兜底**；100 条 hover 选择器无 pointer 门控。
9. **reduced-motion 全局 `.01ms` 抹掉一切**，未按 `AUDIT.md` §6 保留 opacity/color。
10. ~~**`conversation.css:1053` 死规则**~~ → **已推翻**，见 §2.5。该兜底正确生效，无需清理。
11. **`chat/main.js:479` 每帧全量重建** —— 决定了消息进入动画**不能做**，除非先改成增量渲染。

---

## 9. 下一步（Phase 2 输入）

Phase 2 审计将按 `AUDIT.md` 的 8 个类别逐条验证 §8，并显式产出**被否决的候选项**（`find-animation-opportunities` 的 rejected-candidates 机制），避免"给所有东西加动画"。

已可预判会被否决的候选：

- 页面/路由转场（Tier 1，100+/天）
- 消息进入动画（Tier 0，每帧重建）
- 消息列表 stagger（同上 + 违反"一个容器一次进入"）
- 输入框高度过渡（Tier 1 + layout 属性）
- 自动滚动 `scroll-behavior: smooth`（逐 token 场景下追不上）
- 欢迎页 delight 动画（实际是 Tier 2）
