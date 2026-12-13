# WebUI 动效审计（improve-animations · Phase 2）

审计时间：2026-12-10 · 分支 `dev` · 上游技能 `docs/emilkowalski-skills/` @ `8191efe`

依据：`docs/emilkowalski-skills/skills/improve-animations/AUDIT.md` 的八个类别，
配合 `review-animations/STANDARDS.md` 的目标值（**所有引用值均从 STANDARDS 原文复制，未做近似**）。
本轮**只读**，未改动任何前端代码。

---

## 0. 方法与口径

1. **每条 finding 都回到代码核对 `file:line`**。grep 命中、脚本统计、上一阶段（recon）的结论都先当作待验证的线索，
   核对后不成立的进 §3「被否决的候选」，不进主表。
2. **CSS 解析口径**：`theme.css` / `ui.css` 是「一行多规则」的紧凑写法（`theme.css:44` 一行含 20+ 条规则），
   因此这两个文件的 `file:line` 定位到**行**而非单条规则；其余 CSS 文件一行一规则，定位精确。
3. **hover 覆盖统计**用一次性 Python 脚本解析全部 12 个 CSS（2322 条拆分后规则），
   处理了 `:is()` / `:where()` 展开、括号内逗号、伪元素、`:not()`、亮/暗主题变体归一。
   过程中修掉了两个会让统计失真的解析缺陷（`:is(:hover, :focus-visible)` 被逗号误切、伪元素过渡未计入子代关系），
   最终数字见 §1 F-02，并给出实例数与逻辑交互数两个口径。
4. **频率分级**沿用 `docs/webui-motion-recon.md` §7 的 Tier 0–4 表。

---

## 1. Findings（按杠杆排序）

Severity 定义取自 `improve-animations/SKILL.md:86`：
**HIGH** = 破坏手感（错误 easing、高频/键盘动作上有动画、掉帧、`scale(0)`）；
**MEDIUM** = 明显不对（origin 错、动态 UI 不可中断、缺 reduced-motion）；
**LOW** = 打磨（stagger、token 统一、模糊遮罩交叉淡入）。

| # | Severity | Category | Location | Finding | Fix summary |
|---|---|---|---|---|---|
| F-01 | **HIGH** | §2 Easing | `sidebar.css:109` | `transition: opacity 150ms ease-in, transform 245ms var(--sidebar-motion)` —— 侧栏**收起**用 `ease-in`。AUDIT §2：「**`ease-in` on UI is always a finding**」，它起步最慢，恰好拖慢用户正在盯的那一下 | 改 `var(--ease-out)`（`cubic-bezier(0.23, 1, 0.32, 1)`）。退出可略快于进入 |
| F-02 | **HIGH** | §7 一致性 | 99 处 / 71 个逻辑交互（分布见下） | **hover 反馈一半有过渡一半没有**：115 个 `:hover` 实例中仅 16 个被过渡覆盖，99 个是瞬时跳变。同一屏内直接打架：`.new-chat` 有 `background .2s`（`theme.css:6`），紧挨其下的 `.history-row:hover` 无过渡（`theme.css:7`） | 给交互面统一加**快而弱**的颜色过渡（≤120ms，`ease`）。**不要加位移**——§1 把 hover 归为「数十次/天 → 删除或大幅缩减」 |
| F-03 | **HIGH** | §3 物理性 | 全站仅 `plugins/materials/style.css:137` | **全站零按压反馈**。唯一的 `:active` 是 `.materials-canvas:active{cursor:grabbing}`，只改光标。100+/天的发送按钮（`#send`）、新建会话（`.new-chat`）按下去毫无变化。AUDIT §3 明确 hunt「pressable elements with no press feedback」 | `:active { transform: scale(0.97) }` + `transition: transform 160ms var(--ease-out)`。目标值来自 §3 与 §2 表「Button press feedback 100–160ms」 |
| F-04 | **MEDIUM** | §8 错失机会 | `ui.css:2` `dialog::backdrop`；**7 个** `showModal()` 调用点 | **7 个对话框全部零进入动效**，`::backdrop` 也只有静态背景色。对话框是模态、有遮罩、从页面中央出现，「teleport」感最强的一块。属 Tier 3（偶发）→ 标准动效预算，且 dialog 内容不被 JS 重建，**最安全** | `@starting-style` + `transition-behavior: allow-discrete` 做进出；遮罩同步淡入。时长取 §2 表「Modals, drawers 200–500ms」下沿 |
| F-05 | **MEDIUM** | §3 原点 | `theme.css:42` `.model-picker-menu`；`chat/main.js:384,428` `.history-actions` | **触发器锚定的弹层没有 `transform-origin`**。全站 `transform-origin` 仅 2 处（`theme.css:235` 插件图、`kkapps/style.css:110` 指针），都不是弹层。模型菜单 `position:absolute; right:0; bottom:calc(100% + 8px)` 从 composer 向上长出来，却从自身中心缩放 | 模型菜单 `transform-origin: bottom right`；历史项菜单按锚定方向设。无 Radix，拿不到 `var(--transform-origin)`，必须手写 |
| F-06 | **MEDIUM** | §5 性能 | `core/right-panel.js:20` + `:33` | **右侧面板拖拽每个 pointermove 事件都往 `workspace` 写自定义属性**，且**未做 rAF 节流**。`--{name}-preferred-width` 定义在 `workspace`（整个会话区的祖先）上，每次写入触发整棵子树样式重算——子树里是完整消息列表。对照 `resizer.js:95-97` 侧栏拖拽**是** rAF 节流的，同一仓库两种做法 | 照 `resizer.js` 加 rAF 合并；宽度变量尽量下到 `.right-panel` 自身 |
| F-07 | **MEDIUM** | §6 无障碍 | `theme.css:12` | **reduced-motion 是「抹掉一切」而非「更柔和」**：`*` 的 `transition-duration`/`animation-duration` 一律 `.01ms !important`。AUDIT §6：「Reduced motion means fewer and gentler animations, **not zero** — keep transitions that aid comprehension, remove position changes」 | 改为保留 `opacity`/`color` 过渡、只去掉位移类。注意：`.01ms` 下 `transitionend` 时序不可靠，任何 JS 编排需定时器兜底（当前全站 0 处 `transitionend`，暂无存量影响） |
| F-08 | **MEDIUM** | §5 性能 | `theme.css:10` `#composer:focus-within` | 过渡 `box-shadow`（`0 8px 28px` → `0 10px 32px`，`.2s`）。`animation-performance/SKILL.md:91`：`box-shadow` → `filter: drop-shadow(…)`（Chrome 合成 `filter`，其他引擎仍重绘，需实测）。这是全应用被注视最久的元素 | 换 `filter: drop-shadow()` 过渡，或把阴影做成常量子元素只过渡 `opacity` |
| F-09 | **MEDIUM** | §5 性能 | `conversation.css:402` | `.context-usage::before { transition: inline-size 180ms ease-out }` —— 过渡**布局属性**。AUDIT §5：优先 `transform`/`opacity`，例外只有 `clip-path` 与 accordion 的实测高度。上下文占用条是纯进度条 | `transform: scaleX(var(--context-used))` + `transform-origin: left`。已有的 `@media (prefers-reduced-motion: no-preference)` 正向包裹写法保留 |
| F-10 | **MEDIUM** | §5 性能 | `sidebar.css:94` | `transition: width 360ms var(--sidebar-motion)` —— 布局属性 + **超预算**。§2 表里 300ms 以上的例外只有模态/抽屉/吐司，侧栏折叠不属例外 | 压到 240–280ms。侧栏折叠推动主区是**有意的布局动画**，属性本身可保留（理由记录在 §3 R-06），只治时长 |
| F-11 | **LOW** | §7 Token | `sidebar.css:15-18` vs `plugins/kkapps/style.css:98` | **两条几乎一样但不同的强 ease-out**：`cubic-bezier(.19,1,.22,1)` 与 `cubic-bezier(.16,1,.3,1)`。且唯一 token `--sidebar-motion` 定义在 `.app` 上、带 `sidebar-` 语义前缀，别的模块不会去引用它。UI 时长 **12 个手打值**（70/130/140/150/160/180/200/220/240/245/340/360ms），其中 240≈245、150≈160；单位风格 `.2s` 与 `130ms` 两套并存 | 按 AUDIT §7 给的三条曲线建 token（`--ease-out` / `--ease-in-out` / `--ease-drawer`），**扩展现有约定**而非另起一套；时长收成 3–4 档刻度 |
| F-12 | **LOW** | §8 错失机会 | `chat/main.js:318` `showError` | 错误提示是 `status.textContent = ...` 纯文本替换，**无出现/消失动效、无自动消失**。全站无任何 toast/snackbar 机制（grep `toast`、`snackbar`、`notification` 零命中）。错误是「系统状态变了」最需要被看见的时刻 | 轻量 toast：`translateY(100%)` + `opacity`，§2 表「Sonner-style toasts use 400ms `ease`」 |
| F-13 | **LOW** | §8 错失机会 | `chat/main.js:386` `prompt()`；`chat/main.js:388,430,714`、`settings/models/main.js:466,502`、`settings/models/auxiliary.js:143` `confirm()` | 7 处原生 `confirm()`/`prompt()`，其中 6 处是**破坏性删除**（会话、项目、服务商、模型）。原生弹窗无样式、无主题、无动效，且与 F-04 的 dialog 体系割裂 | 换成应用内 dialog。按 §4 **非对称时序**：确认阶段慢、系统响应快——破坏性按钮可用按住 + `clip-path: inset()` 填充，松手即取消 |
| F-14 | **LOW** | §8 错失机会 | `ui.css:82` `.setting-help:hover::after` | 设置项提示气泡用 `content:attr(data-tip)` 实现，**瞬时出现、瞬时消失、无延迟**——鼠标扫过就闪一下。§2 hunt 项「tooltip delay + animation on every tooltip」的反向问题：这里连延迟都没有 | 加出现延迟；`STANDARDS.md:49`：「Instant tooltips after the first (skip delay + animation) make a toolbar feel faster」→ 首个之后应即时。时长档「Tooltips, small popovers 125–200ms」 |
| F-15 | **LOW** | §6 无障碍 | 全站 0 处门控 | ①**无 `@media (hover: hover) and (pointer: fine)` 门控**，但实际带位移的 hover 只有 1 处（`kkapps/style.css:46` `translateY(-2px)`），其余 71 个瞬时 hover 全是颜色——粘滞 hover 是外观问题不是动效问题，**优先级低于 recon 的估计**。②**11 条 `backdrop-filter: blur()` 声明（20px ×8、12px ×2、22px ×1）无 `prefers-reduced-transparency` 门控**，`prefers-contrast` 也 0 处 | 位移型 hover 加 pointer 门控；`backdrop-filter` 加 `prefers-reduced-transparency` 降级为不透明底 |
| F-16 | **LOW** | §7 编排 | `sidebar.css:76-80` `.rail-link[aria-current=page]::before` | 左侧 rail 的选中指示条**无过渡**，切换页面时瞬移。属「屏内移动」（§2 → `ease-in-out`），能解释「我在哪」。**但**频率与 §1 冲突：rail 导航约数十次/天 → 该档要求「删除或大幅缩减」，故只作 LOW，且时长压到 ≤150ms | 指示条用 `transform` 位移而非重画；若实测频率接近 100+/天则直接不做 |

### F-02 的 99 处瞬时 hover 分布

| 文件 | 逻辑交互数 | 文件 | 逻辑交互数 |
|---|---|---|---|
| `theme.css` | 18 | `ui.css` | 6 |
| `conversation.css` | 16 | `plugins/materials/style.css` | 6 |
| `discussion.css` | 8 | `workbench.css` | 3 |
| `sidebar.css` | 8 | `plugins/evolution/style.css` | 3 |
| | | `plugins/creation/style.css` / `settings/models` | 2 / 1 |

改动属性分布（去重后）：`background` 72、`color` 16、`opacity` 5、`border-color` 2、`filter` 1、`transform` 1。
→ **几乎全是颜色类**，所以 F-02 的修复是「统一加一个快而弱的颜色过渡」，不是给 71 处各写一条动画。
唯一带滤镜的是 `discussion.css:45` `.discussion-primary:hover{filter:brightness(.91)}`，瞬时切换有明显「啪」的一下。

### F-04 的 7 个对话框（本轮重新清点，修正原记的「6 个」）

`showModal()` 共 **7 个调用点**，对应 7 个 `<dialog>`；逐个 grep 其类/ID 在全部 CSS 中的 `animation|transition` 声明，**命中 0 条**。

| # | dialog | 元素来源 | `showModal()` | CSS 动效声明 |
|---|---|---|---|---|
| 1 | `#settings-dialog` | `index.html:30` | `settings/main.js:35` | 0 |
| 2 | `#provider-dialog` | `settings/models/main.js:65` | `:284` | 0 |
| 3 | `.trajectory-dialog` | `trajectory/main.js:47`（`createElement`） | `:101` | 0 |
| 4 | `.evolution-dialog` | `evolution/main.js:119`（`element()`） | `:576` | 0 |
| 5 | `.creation-dialog` | `creation/main.js:159`（`element()`） | `:200` | 0 |
| 6 | `.discussion-dialog` | `discussion/form.js:7`（`createElement`） | `:212` | 0 |
| 7 | `.project-picker` | `chat/project-picker.js:4`（`createElement`） | `:77` | 0 |

> 只有 1、2 写在 HTML/模板字符串里，其余 5 个由 JS 动态创建 —— 这是原计数漏掉一个的原因。
> `::backdrop` 三处声明（`ui.css:2`、`theme.css:166`、`appearance.css:95`、`creation/style.css:199`、`evolution/style.css:290`）**全部只有 `background`，无 `transition`**，遮罩也是瞬间变暗。

---

## 2. 修复对照表（Before | After | Why）

| Before | After | Why |
|---|---|---|
| `sidebar.css:109` `opacity 150ms ease-in` | `opacity 150ms var(--ease-out)` | AUDIT §2：`ease-in` on UI is always a finding；退出方向起步要快 |
| 无 `:active` | `:active{transform:scale(.97)}` + `transition: transform 160ms var(--ease-out)` | §3 目标值原文：`transform: scale(0.97)` on `:active` with `transition: transform 160ms var(--ease-out)`；§2 表 Button press 100–160ms |
| 99 处瞬时 hover | 交互面统一 `transition: background-color 120ms ease, color 120ms ease` | §2 决策树：Hover / color change → `ease`；§1：hover 属数十次/天，只做颜色、不加位移 |
| `theme.css:10` `transition: border-color .2s, box-shadow .2s` | `filter: drop-shadow()` 过渡，或阴影常量化只过渡 `opacity` | `animation-performance/SKILL.md:91`：`box-shadow` → `filter: drop-shadow(…)` |
| `conversation.css:402` `transition: inline-size 180ms ease-out` | `transform: scaleX(var(--context-used))` + `transform-origin:left` | §5：优先 `transform`/`opacity`；`inline-size` 触发布局+绘制 |
| `sidebar.css:94` `width 360ms` | `width 240ms`（或 280ms 上限） | §2：UI 动画 <300ms，>300ms 例外只有模态/抽屉/吐司 |
| `sidebar.css:225,231` `transform 340ms` | `transform 240ms var(--ease-drawer)` | §2 表 Modals/drawers 200–500ms 取中低；§2 抽屉专用曲线 `cubic-bezier(0.32, 0.72, 0, 1)` |
| `theme.css:42` `.model-picker-menu` 无 origin | `transform-origin: bottom right` | §3：popovers/dropdowns/tooltips scale from their trigger, not center（模态豁免，此处不豁免） |
| 7 个 `<dialog>` 无进入 | `@starting-style` + `transition-behavior: allow-discrete`，`scale(.96)→1` + `opacity` | §4 无 JS 进入用 `@starting-style`；§3 禁 `scale(0)`，目标 `scale(0.9–0.97)` |
| `theme.css:12` `*{transition-duration:.01ms!important}` | 保留 `opacity`/`color` 过渡，仅归零位移类 | §6：reduced motion 是「更少更柔和」，不是「归零」 |
| `right-panel.js:33` 裸 `pointermove` 写 var | rAF 合并（照 `resizer.js:95-97`） | §5：不要在父级用 CSS 变量驱动子元素，会对全部子节点重算样式 |
| `sidebar.css:15-18` + `kkapps:98` 两条近似曲线 | `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)` / `--ease-in-out: cubic-bezier(0.77, 0, 0.175, 1)` / `--ease-drawer: cubic-bezier(0.32, 0.72, 0, 1)` | §7 原文曲线，禁止近似取值 |

---

## 3. 被否决的候选（含对 recon 的更正）

`improve-animations/SKILL.md:79` 要求显式剔除 by-design / 误判 / 重复 / 豁免项。

### 3.1 更正 recon 的两处误判 ⚠️

| 编号 | recon 的说法 | 核验结果 |
|---|---|---|
| **R-01** | `conversation.css:1053` `.right-panel{animation:none}` 是**死规则**，「`.right-panel` 在全部 CSS 中没有任何 animation 或 transition 声明（已 grep 验证）」 | **误判**。`.right-panel`（`conversation.css:895`）在 `:905` 有 `animation: artifact-enter 180ms ease-out`。`:1053` 是**正确生效**的 reduced-motion 兜底，不是死代码。recon 的 grep 漏掉了跨行声明 |
| **R-02** | `artifact-enter` 是「**产物卡**进入」 | **误标**。它挂在 `.right-panel`（右侧面板容器）上，不是产物卡片。`@keyframes artifact-enter` 用 `translate: 12px` + `opacity:.7`，是面板从右侧滑入 |

> 连带影响：recon §2.1「15 条 animation 中 7 条是 `animation: none`」的计数口径没错，但 recon §8 第 10 条「死规则」应删除。
> 本审计以 §3.1 为准，`docs/webui-motion-recon.md` 相应段落已在本轮末尾标注更正。

### 3.2 按设计/豁免，不进主表

| 编号 | 候选 | 否决理由 |
|---|---|---|
| R-03 | 删除 `conversation-status-spin`（`.85s linear infinite`）以省持续绘制 | 它挂在 12px 的 `.conversation-status-icon` 上（`conversation.css:110-114`），不是消息容器；`linear infinite` 正是 §2 对「constant motion」的正确选择。`sidebar.css:399` 是另一处（侧栏运行标记），属不同界面而非冗余。**收益 < 代价** |
| R-04 | `model-effort-drift`（`14s linear infinite`）是常驻后台动画，应删 | **设计得很好**：`animation-play-state: paused`（`conversation.css:716`），只在 `.model-picker[open]` 时 `running`（`:738`）。不打开就不跑 |
| R-05 | `transition: all` 滥用 | 全站 **0 处**。23 条有效 transition 中 **16 条 composite-only、5 条含 paint、2 条含 layout**（逐条按属性分类复核：paint 为 `theme.css:6`、`theme.css:10` ×2、`sidebar.css:57`、`kkapps/style.css:32`；layout 为 `sidebar.css:94` `width`、`conversation.css:402` `inline-size`）。**性能纪律整体良好** |
| R-06 | `sidebar.css:94` 的 `width` 过渡应改成 `transform` | 侧栏折叠**有意推动主区内容**，用 `transform` 会脱节。属性保留，只治时长（→ F-10） |
| R-07 | `conversation.css:1014-1016` 面板打开时 `transition-property: none` 导致主区硬跳 | **有意的布局抖动防护**：面板打开会重排整个会话区，过渡会连续掉帧。接受此权衡 |
| R-08 | `confirmation-enter` / `artifact-enter` 用 keyframes，不可中断，应改 transition | 审批卡出现后停留到被回答，不在运动中反转；右侧面板每次打开重放进入动画**正是想要的**。§4 的「不可中断」红线针对 toast 堆叠、开关、拖拽这类快速可逆 UI，此处不适用 |
| R-09 | `scale(0)` 归零入场 | 全站 **0 处**（含 `scaleX(0)`/`scale3d(0`）。干净 |
| R-10 | rAF 循环做了 CSS 能做的事 | 3 处 rAF（`chat/main.js:998`、`resizer.js:95`、`materials/graph.js:76`）**全是节流合并**，没有一处该交给 CSS |
| R-11 | 7 个 `@keyframes` 缺 reduced-motion 兜底 | **全部有兜底**：`:118`、`:246`、`:742`、`:1053`、`discussion.css:379-380`、`kkapps/style.css:76-78,129-131`。12 处 `prefers-reduced-motion` 覆盖完整 |
| R-12 | 给消息列表加入场动画 / stagger | **禁止**。`chat/main.js:478-479` 每次 `render()` 全量 `replaceChildren()`，`model_delta` 走 rAF（`:995-1003`）→ 流式期间每帧重建整棵消息树。CSS animation 每帧从 0 重播、transition 无起始态。且属 Tier 0 |
| R-13 | 页面/路由切换转场 | **禁止**。`navigation/main.js:30` `entry.panel.hidden = !current`。rail 导航 100+/天 → §1「No animation. Ever.」。注意该文件 `:23` / `:33` 已有 `leave?.()` / `enter?.()` 生命周期钩子，**技术上很便宜，但正确答案是不用** |
| R-14 | 输入框自增高加高度过渡 | **禁止**。`chat/main.js:655` 先 `height='auto'` 再读 `scrollHeight`（强制同步布局），且 `height` 是布局属性，Enter 逐字符触发属 Tier 1 |
| R-15 | 自动跟随滚动改 `scroll-behavior: smooth` | **反模式**。`chat/main.js:115` 逐 token 设 `scrollTop`，CSS smooth 永远追不上。需要的是节流后的平滑，不是 CSS smooth |
| R-16 | 欢迎页「Hey，你来啦！」加 delight 入场 | 它**每次新建会话都出现** → 实际 Tier 2，不配 delight 预算 |
| R-17 | 给发送按钮加键盘触发的动画 | `chat/main.js:1007-1008` Enter 发送。§1 明确「animations on keyboard-initiated actions」是 disqualified。F-03 的 `:active` 只覆盖指针点击（CSS `:active` 不因 Enter 触发），**不冲突** |
| R-18 | 100 条 hover 全部需要 pointer 门控 | 高估。带位移的 hover 仅 1 处（`kkapps/style.css:46`），其余是颜色。降级进 F-15 |

---

## 4. 八类逐项结论

| 类别 | 结论 | 命中 |
|---|---|---|
| §1 目的与频率 | 无「高频动作上有动画」的硬违规（R-12/13/14 都是「还没做」，不是「做错了」）。真正的问题是**该有反馈的地方没有**（F-03） | 1（并入 F-03） |
| §2 缓动与时长 | `ease-in` 1 处（F-01）；UI 时长超 300ms 的 3 处（F-10 + `sidebar.css:225,231`）；无裸 `ease`/`linear` 用在入场（入场只有 2 个，都是 `ease-out`） | 2 |
| §3 物理性与原点 | 无 `scale(0)`（R-09）；弹层无 `transform-origin`（F-05）；全站零按压（F-03）。模态居中豁免，未误报 | 2 |
| §4 可中断性 | 无 `@starting-style`、无 `transitionend`/`animationend`（0 处）→ 目前所有显隐都是离散瞬切，谈不上可中断。keyframes 用法经核验均合规（R-08）。**非对称时序完全缺失**（F-13） | 1 |
| §5 性能 | 无 `transition: all`（R-05）；布局属性 2 处（F-09、F-10）；`box-shadow` 过渡 1 处（F-08）；其余 4 条 paint 过渡是 `background`/`color`，成本可接受，不列为 finding；父级 CSS 变量驱动子元素 2 处，其中右侧面板拖拽未节流（F-06），侧栏拖拽已节流（豁免） | 3 |
| §6 无障碍 | reduced-motion 覆盖完整（R-11）但方式是「抹掉一切」（F-07）；pointer 门控与 `prefers-reduced-transparency` 缺失（F-15） | 2 |
| §7 一致性与 token | 2 条近似曲线 + 12 个手打时长 + 0 个可复用 token（F-11）；hover 反馈一半有一半没有（F-02）；无 group stagger —— 但本产品气质是「比 crisp dashboard 更克制」，**stagger 不该补**，故不列为 finding | 2 |
| §8 错失机会 | 只报 4 条，全部有实测接缝支撑：对话框（F-04）、错误提示（F-12）、破坏性确认（F-13）、工具提示（F-14）。rail 指示条（F-16）作 LOW 附列 | 4 |

**总计 16 条 finding：HIGH 3、MEDIUM 7、LOW 6。**

---

## 5. 与 `docs/webui-motion-design.md` 的冲突（✅ 已在本轮修正，见设计稿 §十二 修订记录）

| 设计稿原建议 | 审计结论 |
|---|---|
| P1「页面切换过渡」 | **删除**（R-13） |
| P0「全量统一 hover 过渡」 | **收窄**为颜色、≤120ms、不加位移（F-02） |
| P1「消息入场动画（WeakSet 标记首次挂载）」 | **删除**（R-12） |
| `--dur-slow: 360ms` | 只允许给模态/抽屉；UI 上限 300ms（F-10） |
| `--ease-standard: cubic-bezier(.2,.8,.2,1)` | 换成 §7 标准曲线 `cubic-bezier(0.23, 1, 0.32, 1)`（F-11） |
| 未提及 | 需补：pointer 门控、`prefers-reduced-transparency`、非对称时序、reduced-motion 从「归零」改「更柔和」 |
| 「一容器一次入场」 | 需补约束：welcome 入场与历史列表若同时入场会撞车（但两者都已各自被 R-16 / R-12 否决，实际不冲突） |

---

## 6. 建议的修复顺序（Phase 3 输入）

按 `improve-animations` 的优先级层级（**删 → 削弱 → easing → origin → 可中断 → GPU → 非对称 → 打磨 → a11y/一致性**）：

1. **纯 CSS、零风险、当天可完成**：F-01（ease-in）、F-10（360ms）、F-11（token）、F-03（按压反馈）、F-02（hover 过渡统一）
2. **纯 CSS、需浏览器支持验证**：F-04（dialog 进出）、F-05（transform-origin）、F-09（scaleX）
3. **需小范围 JS**：F-06（rAF 节流）、F-08（drop-shadow）、F-12（toast）
4. **需产品决策**：F-13（替换原生 confirm/prompt，涉及交互形态变更）、F-16（rail 指示条，取决于实测频率）
5. **a11y 收尾**：F-07（reduced-motion 语义）、F-15（pointer / reduced-transparency 门控）

> 未验证项：F-08 的 `filter: drop-shadow()` 在非 Chrome 引擎是否真能合成，上游文档本身标注「measure elsewhere」，
> 需在用户日常浏览器实测后才能定论；F-04 依赖 `@starting-style` 与 `transition-behavior: allow-discrete` 的浏览器支持，
> 用户实际使用的浏览器尚未确认。
