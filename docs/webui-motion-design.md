# kkbot WebUI 动效分析与设计方案

**v2 —— 已按 `docs/webui-motion-audit.md` 的审计结论修订。**

| 文档 | 角色 |
| --- | --- |
| `docs/webui-motion-recon.md` | Phase 1 现状侦察（动效资产、token、频率分级） |
| `docs/webui-motion-audit.md` | Phase 2 八类审计：16 条 finding + 18 条被否决候选 |
| **本文档** | 设计方案：在审计结论之上给出可执行的分层实施计划 |
| `docs/emilkowalski-skills/` | 依据的上游标准（commit `8191efe`，MIT） |

状态：**设计稿，未改动任何代码。** 所有「现状」条目定位到文件与行号，可逐条核对。
v1 → v2 的 10 项修订见 **§十二**；与审计的对应关系用 `F-xx`（finding）/ `R-xx`（被否决候选）标注。

---

## 一、结论

**能做到，而且不需要重写前端 —— 但 v1 的清单里有 5 项按标准不该做，已删。**

「死板」的根因不是没写动画，而是**该有反馈的地方没有**：

- 全站 28 条 `transition`（23 条有效）、7 个 `@keyframes`，但 **115 个 `:hover` 实例中 99 个是瞬时跳变**（去主题变体后 71 个逻辑交互）—— 鼠标一动就硬切颜色，而同一屏里紧挨着的元素却有过渡，观感上直接打架（`F-02`）。
- **全站零按压反馈**：唯一的 `:active` 是 `materials/style.css:137` 的 `cursor:grabbing`。100+/天的发送按钮、新建会话按钮按下去毫无变化（`F-03`）。
- **7 个对话框全部零进入动效**，遮罩也只有静态背景色（`F-04`）。
- 一处渲染架构限制：消息列表每次渲染 `messages.replaceChildren()` 全量重建（`chat/main.js:478-479`），流式期间每帧重建整棵消息树 —— 这**不是要绕过的障碍，而是「消息动画一律不做」的理由**（`R-12`）。

按投入产出比分三层，**总量比 v1 小**（删了 5 项、收窄 2 项、新增 6 项纯 CSS 修正）：

| 层级 | 内容 | 改动面 | 风险 |
| --- | --- | --- | --- |
| **P0** | 纯 CSS：修错误 easing、建 token、补按压与 hover 过渡、补 origin、修 reduced-motion 语义 | 新增 1 个 CSS 文件 + 改约 8 个 CSS 文件的既有声明 | 极低 |
| **P1** | 少量 JS：dialog 进出、toast、拖拽 rAF 节流、替换原生 `confirm`/`prompt`、滚动平滑 | 新增 2 个小模块 + 约 40 行接入 | 低–中 |
| **P2** | 消息列表 keyed 增量渲染 | `chat/main.js` 渲染段重构 | 中高，**单独立项，且排在 P0/P1 之后** |

> **一句话**：v1 的思路是「加动画让它活起来」，v2 的思路是**「先把错的改对、把缺的反馈补上，再谈装饰」**。
> 按 `improve-animations` 的优先级层级，「删」永远排在「加」前面。

---

## 二、现状盘点（已核实，数字以审计为准）

### 已有的动效资产（说明项目有动效意识，只是覆盖面窄且不一致）

| 位置 | 动效 | 审计判定 |
| --- | --- | --- |
| `sidebar.css:15-18,94` | `--sidebar-motion: cubic-bezier(.19,1,.22,1)`，侧栏 `width 360ms` | 曲线可收编；**360ms 超预算** → `F-10` |
| `sidebar.css:104-141` | 侧栏收起 `opacity 150ms ease-in` + `transform 245ms` | **`ease-in` 违规** → `F-01` |
| `sidebar.css:57` | rail 按钮 `color/background-color 130ms` | ✅ 合规 |
| `sidebar.css:76-80` | rail 选中指示条 `::before` | **无过渡** → `F-16`（条件项） |
| `conversation.css:110-114` | `conversation-status-spin .85s linear infinite`（12px 图标） | ✅ `linear infinite` 正是常量运动的正确解（`R-03`） |
| `conversation.css:222,241` | `confirmation-enter 150ms`（审批卡 `opacity + translateY(4px)`） | ✅ 停留到被回答，keyframes 可接受（`R-08`） |
| `conversation.css:715,739` | `model-effort-drift`（14s / 23s 反向） | ✅ 设计得好：`animation-play-state:paused`，只在 `[open]` 时跑（`R-04`） |
| `conversation.css:895,905` | `artifact-enter 180ms`（**右侧面板容器** `translate 12px + opacity`） | ✅ 合规（v1 误称「产物卡」，实为面板；见 `R-02`） |
| `conversation.css:402` | `.context-usage::before` `transition: inline-size 180ms` | **过渡布局属性** → `F-09` |
| `discussion.css:356,374` | 讨论声波 `950ms` / 仲裁脉冲 `1.7s` infinite | ✅ 低频页面 + 环境动画，300ms 预算不适用 |
| `plugins/kkapps/style.css:98,110,123` | 预览指针 `transform 220ms cubic-bezier(.16,1,.3,1)` + `kkapps-preview-click 180ms` | 曲线与侧栏**近似但不同** → `F-11` |
| `theme.css:10` | `#composer:focus-within` 过渡 `border-color` + `box-shadow` | **`box-shadow` 过渡** → `F-08` |
| `ui.css:20,77,79`、`theme.css:44,181` | `details/summary` 的 `›` 箭头 `transform .15s` | ✅ 合规 |

降级也做得规范：`theme.css:12` 有全局 `prefers-reduced-motion` 兜底，7 个 `@keyframes` **全部**有对应兜底（12 处 `prefers-reduced-motion`，`R-11`）。
**但兜底的方式是「抹掉一切」而非「更柔和」** → `F-07`。

### 按频率重新分级后的「死板」清单

v1 列了 10 条，其中 4 条按标准**不该修**。v2 只保留该修的：

| # | 位置 | 现状 | 频率档 | 该不该修 |
| --- | --- | --- | --- | --- |
| 1 | 99 处瞬时 `:hover`（分布见审计 F-02 表） | 颜色硬切，同屏一半有一半没有 | 数十次/天 | ✅ **修**：统一快而弱的颜色过渡（`F-02`） |
| 2 | 全站按钮无 `:active` | 按下去零变化，含 100+/天的 `#send` | 100+/天 | ✅ **修**：100–160ms 按压（`F-03`） |
| 3 | 7 个 `<dialog>` 零进入 + 遮罩无过渡 | 瞬间「传送」出来 | 偶发 | ✅ **修**：标准预算（`F-04`） |
| 4 | `.model-picker-menu`（`theme.css:42`）、`.history-actions`（`chat/main.js:384,428`） | 显隐无过渡、无 `transform-origin`，从自身中心缩放 | 数十次/天 | ✅ **修**：origin 锚到触发器（`F-05`） |
| 5 | `core/right-panel.js:20,33` 拖拽 | 每个 `pointermove` 往 `workspace` 写自定义属性，**未 rAF 节流** → 整棵消息树重算样式 | 拖拽期间每帧 | ✅ **修**：照 `resizer.js:95-97` 加 rAF（`F-06`） |
| 6 | `theme.css:12` reduced-motion | `*{transition-duration:.01ms!important}` 抹掉一切 | 无障碍 | ✅ **修**：保留 opacity/color，只去位移（`F-07`） |
| 7 | `chat/main.js:318` `showError` | `status.textContent=` 纯文本替换，无出现/消失、不自动消失；全站零 toast 机制 | 偶发 | ✅ **修**：轻量 toast（`F-12`） |
| 8 | 7 处原生 `confirm()`/`prompt()`（`chat/main.js:386,388,430,714`、`settings/models/main.js:466,502`、`settings/models/auxiliary.js:143`），其中 6 处是**破坏性删除** | 无样式、无主题、无动效，与 dialog 体系割裂 | 偶发 | ✅ **修**：应用内 dialog + 非对称时序（`F-13`） |
| 9 | `ui.css:82` `.setting-help:hover::after` | 提示气泡瞬时闪现、无延迟 | 数十次/天 | ✅ **修**：加出现延迟，首个之后即时（`F-14`） |
| 10 | **11 条** `backdrop-filter: blur()` 声明（20px ×8、12px ×2、22px ×1） | 无 `prefers-reduced-transparency` 门控 | 无障碍 | ✅ **修**（`F-15`） |
| 11 | `navigation/main.js:30` `entry.panel.hidden = !current` 切页 | 内容直接替换 | **100+/天** | ❌ **不修**（`R-13`） |
| 12 | `chat/main.js:478-479` 消息列表全量重建 | 无动画 | **Continuous** | ❌ **不加动画**（`R-12`）；性能另议 P2 |
| 13 | `chat/main.js:655` `resizePrompt` 高度硬跳 | 无过渡 | **100+/天**（逐字符） | ❌ **不加**（`R-14`） |
| 14 | `chat/main.js:115` 自动滚动硬跳 | 逐 token 设 `scrollTop` | Continuous | ⚠️ 需**节流后的平滑**，不是 CSS `scroll-behavior:smooth`（`R-15`） |
| 15 | `chat/main.js:480` welcome「Hey，你来啦！」 | 无动画 | 每次新建会话 → 实为数十次/天 | ❌ **不加 delight**（`R-16`） |

---

## 三、设计目标与原则

1. **频率是第一道闸门**（`emil-design-eng` §1）。动手前先问「这个界面一天被触发几次」：

   | 档 | 触发频率 | 规则 | 本应用对应 |
   | --- | --- | --- | --- |
   | Continuous | 程序驱动，每秒多次 | **禁止动画** | 流式消息、自动滚动、spinner |
   | Tier 1 | 100+/天 | **永不动画**（键盘触发直接不合格，非判断题） | 发送、输入框自增高、rail 导航、切页、斜杠面板 |
   | Tier 2 | 数十次/天 | 删除或削到近乎无感 | hover、侧栏折叠、模型菜单、历史项 |
   | Tier 3 | 偶发 | 标准预算 | dialog、抽屉、toast、审批卡 |
   | Tier 4 | 罕见/首次 | 愉悦预算所在 | **本应用几乎没有**（见下） |

   侦察结论：本应用**没有真正的 Tier 4 时刻**（唯一的候选 welcome 每次新建会话都出现，降级为 Tier 2）。
   → 动效人格应压到「比 crisp dashboard 更克制」：**只做反馈与连续性，不做装饰，不补 stagger。**

2. **保持现有视觉人格**：灰阶、克制、专业（`--accent:#727272`、系统字体、标题 `-.025em`、阴影 4% 透明度）。不引入彩色强调、不加新粒子/发光（已有的 `model-effort-drift` 保留原样）。

3. **动效只服务三件事**：连续性（元素从哪来、去哪）、因果（我点了所以变了）、状态（在忙/成功/失败）。

4. **只用合成层属性**：`transform` / `opacity` / `clip-path` / `filter`。
   例外只有两个，且都要写明理由：`clip-path`（第四许可属性）、accordion 的实测高度。
   已有的侧栏 `width` 过渡属**有意的布局动画**（折叠要推动主区），属性保留、只治时长（`R-06`）。

5. **可打断性**：快速可逆的 UI（toast、开关、折叠、拖拽）必须用 `transition` 或 spring，不能用 keyframes —— transition 从当前状态重定向，keyframes 从零重启。

6. **一个容器只一次入场**：父容器滑入 + 子项 stagger = 两层入场，禁止。
   本应用因高频档已排除 stagger，此约束的实际作用是**防止将来给 dialog 加进入动画时又给内部列表加一遍**。

7. **非对称时序**：用户决策阶段慢（按住删除 2s `linear`），系统响应快（松手 200ms `ease-out`）。

8. **渐进增强**：新语法（`@starting-style`、`transition-behavior: allow-discrete`、`interpolate-size`、`::details-content`）写在不支持即无效果的位置，绝不因浏览器不支持而让界面变坏。

9. **无障碍是「更柔和」不是「归零」**：reduced-motion 下保留 `opacity`/`color` 过渡，只去位移；hover 动效 gate `@media (hover:hover) and (pointer:fine)`；`backdrop-filter` 补 `prefers-reduced-transparency`。

---

## 四、动效语言（token）

新增 `kkbot/webui/motion.css`，在 `index.html` 中放在 `appearance.css` 之前。
**曲线用上游标准值，不做近似**（`F-11`）：

```css
:root {
  /* 曲线：三条，够用。UI 禁用 ease-in（起步最慢，恰好拖慢用户正盯的那一下） */
  --ease-out:    cubic-bezier(0.23, 1, 0.32, 1);    /* 进入、退出、按压：默认 */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);   /* 屏内移动、形变 */
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);    /* 抽屉 / sheet 专用 */
  /* hover 与颜色变化用内置 ease，不套变量（§2 决策树：Hover / color change → ease） */

  /* 时长：收成 4 档，替代现有 12 个手打值（70/130/140/150/160/180/200/220/240/245/340/360ms） */
  --dur-micro: 120ms;  /* hover、颜色、图标旋转、指示条 */
  --dur-press: 160ms;  /* 按压（§2 表 Button press 100–160ms 上沿） */
  --dur-fast:  200ms;  /* 弹出层、菜单、面板、toast 进入 */
  --dur-modal: 240ms;  /* 模态、抽屉、sheet —— 唯一可放宽到 500ms 的档 */

  /* 位移幅度：全站三档 */
  --rise-1: 4px;
  --rise-2: 8px;
  --rise-3: 14px;
}
```

**与 v1 的差异（重要）**

| v1 | v2 | 原因 |
| --- | --- | --- |
| `--ease-standard: cubic-bezier(.2,.8,.2,1)` | `--ease-out: cubic-bezier(0.23,1,0.32,1)` | v1 曲线太弱（`F-11`）；标准值直接照抄，不近似 |
| `--ease-exit: cubic-bezier(.4,0,1,1)` | **删** | 这是 CSS 内置 `ease-in` 的展开式，而 **UI 禁用 ease-in**。退出同样用 `--ease-out`，只是时长更短 |
| `--ease-emphasis`（收编 `cubic-bezier(.19,1,.22,1)`） | 并入 `--ease-out` | 两条近似曲线合一（`F-11`） |
| `--dur-slow: 360ms` | **改名 `--dur-modal: 240ms`** | **UI 一律 <300ms**，>300ms 的例外只有模态/抽屉/吐司（`F-10`） |
| `--dur-base: 240ms` 用于「切页」 | 用途改为「模态/抽屉」 | 切页已否决（`R-13`） |

**迁移**：`sidebar.css:15-18` 的 `--sidebar-motion` 改为 `--ease-out` 的别名（`var(--ease-out)`），保留引用不破坏；`kkapps/style.css:98` 的手打曲线换 `--ease-out`。
**单位统一为 `ms`**（现有 `.2s` 与 `130ms` 两套并存）。

**尺度约定**：对话区（消息、执行过程、输入框）只用 `--dur-micro`；外围（侧栏、面板、dialog、抽屉）才用 `--dur-fast` / `--dur-modal`。越靠近阅读焦点，动效越短越轻。

---

## 五、P0：纯 CSS，零 JS 改动

预计 1 天，风险最低。**这一层修的是「错的」和「缺的」，不是「加的」。**

| # | 项目 | 做法 | 涉及 | 依据 |
| --- | --- | --- | --- | --- |
| 1 | **修 ease-in** | `opacity 150ms ease-in` → `var(--ease-out)` | `sidebar.css:109` | `F-01` **HIGH** |
| 2 | **按压反馈** | `:active{transform:scale(.97)}` + `transition: transform var(--dur-press) var(--ease-out)`。仅按钮/可点行，文字块不加。**不用 `translateY(1px)`**（v1 写法），标准目标是 scale 0.95–0.98 | 全站按钮，优先 `#send`、`.new-chat`、`.history-item` | `F-03` **HIGH** |
| 3 | **hover 过渡统一（收窄）** | 只加**颜色类**：`transition: background-color var(--dur-micro) ease, color var(--dur-micro) ease, border-color var(--dur-micro) ease`。**不加位移、不加缩放** —— hover 属数十次/天档，只做「不硬切」，不做「有动效」。`discussion.css:45` 的 `filter:brightness(.91)` 一并纳入 | 71 个逻辑交互（分布见审计 F-02 表） | `F-02` **HIGH** |
| 4 | **弹层 transform-origin** | `.model-picker-menu` → `transform-origin: bottom right`（它 `right:0; bottom:calc(100%+8px)`，从 composer 向上长）；`.history-actions` 按锚定方向设。**模态豁免保持居中**，此处不豁免。无 Radix，拿不到 `var(--transform-origin)`，必须手写 | `theme.css:42`、`chat/main.js:384,428` | `F-05` MEDIUM |
| 5 | **details 展开动画** | `interpolate-size: allow-keywords` + `::details-content{block-size:0;transition}` → `[open]::details-content{block-size:auto}`。这是「思考与执行过程」「工具结果」体验提升最大的一项，也是**高度过渡的唯一许可例外**（accordion 实测高度） | `ui.css:77,79`、`ui.css:20`、`theme.css:44,181` | 豁免依据 `emil-design-eng` §5 |
| 6 | **上下文占用条改 transform** | `transition: inline-size` → `transform: scaleX(var(--context-used))` + `transform-origin:left`。已有的 `@media (prefers-reduced-motion: no-preference)` 正向包裹写法**保留**（这是仓库里最好的写法，值得推广） | `conversation.css:401-402` | `F-09` MEDIUM |
| 7 | **侧栏时长压回预算** | `width 360ms` → `240ms`（上限 280ms）；`transform 340ms` → `240ms var(--ease-drawer)`。属性保留（`R-06`） | `sidebar.css:94,225,231` | `F-10` MEDIUM |
| 8 | **composer 阴影** | `box-shadow` 过渡 → `filter: drop-shadow()` 过渡；或阴影做成常量子元素、只过渡 `opacity`。**需实测**（见 §九） | `theme.css:10` | `F-08` MEDIUM |
| 9 | **状态色过渡** | `.node`、`.plan-step-marker[data-status]`、`.history-item.selected`、`.turn-metrics`、`.process-tool .tool-status` 加颜色过渡（`--dur-micro`）。状态变化是「系统变了」，属该被看见的时刻 | `ui.css`、`conversation.css` | `F-02` 同源 |
| 10 | **reduced-motion 改语义** | 从 `*{transition-duration:.01ms!important}` 改为**只归零位移类**（`transform`、`translate`），保留 `opacity`/`color`/`background-color` 过渡 | `theme.css:12` | `F-07` MEDIUM |
| 11 | **pointer 门控** | 全站唯一带位移的 hover（`kkapps/style.css:46` `translateY(-2px)`）包进 `@media (hover:hover) and (pointer:fine)`。其余 71 处是颜色，粘滞 hover 属外观问题，**不在此项范围**（v1 高估了） | `plugins/kkapps/style.css:46` | `F-15` LOW |
| 12 | **reduced-transparency** | 11 条 `backdrop-filter: blur()` 加 `@media (prefers-reduced-transparency: reduce)` → 提高背景不透明度、去 blur。`prefers-contrast: more` 一并补 | `theme.css:97,137,165,204`、`appearance.css:92`、`conversation.css:218,904,1059`、`evolution/style.css:225,283`、`materials/style.css:98`（另有 `sidebar.css:325` 的 `backdrop-filter:none` 重置，无需门控） | `F-15` LOW |
| 13 | **tooltip 延迟** | `.setting-help::after` 加出现延迟（约 120ms）；**首个之后即时**（`STANDARDS.md:49`：instant tooltips after the first make a toolbar feel faster）→ 用 `transition-delay` + 首次后清零 | `ui.css:82` | `F-14` LOW |
| 14 | **token 收编** | 12 个手打时长归到 4 档；`.2s` 统一成 `ms`；两条近似曲线合一 | 全部 CSS | `F-11` LOW |

**已从 v1 删除的 P0 项**

| v1 项 | 处置 | 依据 |
| --- | --- | --- |
| ~~#6 输入框高度过渡~~ `#prompt{transition:height}` | **删** | `R-14`：`chat/main.js:655` 先 `height='auto'` 再读 `scrollHeight`（强制同步布局），且 `height` 是布局属性，Enter 逐字符触发属 Tier 1 |
| ~~#9 welcome 进入~~ `fade-rise 320ms` | **删** | `R-16`：每次新建会话都出现 → 实为 Tier 2，不配 delight 预算 |
| ~~#7 rail 选中指示条~~ | **降级为条件项** | `F-16`：属「屏内移动」该有过渡，但 rail 导航若实测接近 100+/天则直接不做。**先量频率再决定**；若做，`transform` 位移 + ≤150ms `--ease-in-out` |
| ~~#10 滚动条 hover 淡入~~ | **删** | 属装饰，且滚动条显隐在长列表上会持续触发；无用户价值 |

---

## 六、P1：少量 JS 配合

预计 2–3 天。

### 1. dialog 进出（P1 最高优先，最安全）

7 个 dialog 内容都不被 JS 重建，是全站**最安全**的一块动效。

```css
dialog {
  opacity: 0; transform: scale(.96);
  transition: opacity var(--dur-modal) var(--ease-out),
              transform var(--dur-modal) var(--ease-out),
              overlay var(--dur-modal) allow-discrete,
              display    var(--dur-modal) allow-discrete;
}
dialog[open] { opacity: 1; transform: none; }
@starting-style { dialog[open] { opacity: 0; transform: scale(.96); } }
dialog::backdrop { opacity: 0; transition: opacity var(--dur-modal) var(--ease-out); }
dialog[open]::backdrop { opacity: 1; }
```

- **禁 `scale(0)`**，从 `scale(.96)` + opacity 起（全站已核验 0 处 `scale(0)`，`R-09`）。
- **模态的 `transform-origin` 保持居中**（标准明确豁免，不要「统一」到模态上）。
- 用 `transition` 而非 keyframes：dialog 可被 Esc 中途关闭，keyframes 不可中断。
- 不支持 `@starting-style` 时退化为「无进入」，界面不变坏。
- **只给 dialog 本体加，内部列表不再加入场** —— 一个容器只一次入场。

### 2. 流式滚动平滑（不是 CSS smooth）

`restoreScrollPosition`（`chat/main.js:114-116`）的 `follow` 分支改成 rAF 插值：

```js
// follow 时：top += (scrollHeight - clientHeight - top) * 0.25，逐帧逼近
// follow=false 时：完全不动，尊重用户手动上滚
```

- 只在 `model_delta` 驱动的渲染里启用；一次性跳转（切会话、点「滚到底」）用 `behavior:'smooth'`。
- **不要**给 `.conversation` 改 `scroll-behavior:smooth`（`R-15`）：`chat/main.js:115` 逐 token 设 `scrollTop`，CSS smooth 永远追不上，只会严重掉帧。
- 这是**性能修复**顺带改善观感，不是装饰动画。

### 3. 右侧面板拖拽 rAF 节流

`core/right-panel.js:20` + `:33` 每个 `pointermove` 都往 `workspace` 写 `--{name}-preferred-width`，未节流 → 整棵消息树重算样式。
照 `resizer.js:95-97` 加 rAF 合并，并把宽度变量尽量下到 `.right-panel` 自身。
（对照：侧栏拖拽**已经**是 rAF 节流的 —— 同一仓库两种做法，属一致性缺陷。）

### 4. Toast 反馈

新增 `kkbot/webui/core/toast.js`：右下角堆叠，进入 400ms `ease`（Sonner 同档）、退出更短，2.4s 自动消失，`role="status"` + `aria-live="polite"`。

- **必须用 transition 或 spring，不能用 keyframes** —— toast 会堆叠、会被手动划走，需要中途反转。
- 替换现有「只有状态栏文字」的反馈：复制成功、保存成功、删除会话成功、附件超限、模型测试通过。
- `showError`（`chat/main.js:318`）保留写状态栏（`aria-live` 语义不变），额外弹一条 toast。

### 5. 替换原生 `confirm()` / `prompt()`

7 处（`chat/main.js:386,388,430,714`、`settings/models/main.js:466,502`、`settings/models/auxiliary.js:143`），其中 6 处是破坏性删除。换成应用内 dialog，复用 §六.1 的进出。

**非对称时序**（`emil-design-eng` §4）：破坏性操作把「确认」做成**按住** ——

```css
/* 按住阶段：慢、linear（用户在决策，不能急） */
.hold-confirm::before { clip-path: inset(0 100% 0 0); transition: clip-path 2s linear; }
.hold-confirm:active::before { clip-path: inset(0 0 0 0); }
/* 松手后的系统响应：快、ease-out（系统在办事，必须利索） */
.hold-confirm.done { opacity: 0; transform: scale(.97); }
/* ↑ 实际实现逐属性写 transition，不用 all */
```

松手即取消。`clip-path` 是 transform/opacity/filter 之外的第四许可属性。

### 6. 新增 `kkbot/webui/core/motion.js`（约 40 行，可选）

保留 `hidden` 语义（可访问性 + 大量 `display:none` 依赖），只做「先动画再隐藏」：

```js
export function show(el) { el.hidden = false; }
export function hide(el, { dur = 200 } = {}) { /* 加 .is-leaving，结束后 hidden = true */ }
```

**关键约束：必须用 `setTimeout(dur + 缓冲)` 兜底，不能只等 `transitionend`。**
`theme.css:12` 的 reduced-motion 兜底把时长压到 `.01ms`，该路径下 `transitionend` 时序不可靠，会让元素永久卡在 `.is-leaving`。（现状：全站 0 处 `transitionend`，无存量影响。）

**接入范围收窄**：只给**偶发档**的面板用 —— 执行图谱面板、右侧面板、浮层面板、搜索面板。
**不给**高频档用：附件预览增删（`chat/main.js:657`）、待发送队列（`:611`）保持瞬时。

### 已从 v1 删除的 P1 项

| v1 项 | 处置 | 依据 |
| --- | --- | --- |
| ~~#2 消息进入动画（`WeakSet` 标记首次挂载）~~ | **删** | `R-12`：`chat/main.js:478-479` 每次 `render()` 全量 `replaceChildren()`，`model_delta` 走 rAF（`:995-1003`）→ 流式期间**每帧重建整棵消息树**。CSS animation 每帧从 0 重播（闪烁）、transition 无起始态（不触发）。且消息属 Continuous 档，本就不该有动画。**v1 的 WeakSet 方案是在错误的架构上打补丁，且方向本身也错。** |
| ~~#4 切页过渡~~ `.page-enter` | **删** | `R-13`：`navigation/main.js:30` `entry.panel.hidden = !current`。rail 导航 100+/天 → 「No animation. Ever.」。注意该文件 `:23`/`:33` **已有 `leave?.()`/`enter?.()` 生命周期钩子，技术上极便宜** —— 但正确答案是不用。便宜不是理由 |
| ~~#6 加载骨架 shimmer~~ | **删** | 切会话属数十次/天档；shimmer 是持续动画，落在高频面上 = 持续绘制 + 无信息量。要「在加载」的信号，用一个静态占位即可 |

---

## 七、P2：架构级（可选，建议单独立项）

**消息列表 keyed 增量渲染**：把 `messages.replaceChildren()` 换成 `Map<runKey, {userEl, replyEl}>` 复用，只更新变化的子树。

**收益（审计支持，但理由是性能，不是动效）**：
- 长会话流式时不再每帧重建整棵 DOM 树 —— 这是真实的性能问题（`chat/main.js:478-479` + `:995-1003`）。
- 可以上 `content-visibility: auto`。
- **动效收益为零**：消息属 Continuous 档，重构完也**不加**消息动画。v1 把「进入动画天然正确」列为收益，已删。

**风险**：`chat/main.js` 的滚动位置保持（`processState`/`processViews`，`:471-475, 541-543`）、`liveDurations` 清理、`.copy` 按钮绑定都建立在「全量重建」模型上，改动面大；`tests/frontend/chat-timeline.mjs`、`chat-queue.mjs` 需跟着调整。

**建议：P0 + P1 做完、观感达标后再评估。修渲染架构的正确时机是「它慢」，不是「我想加动画」。**

---

## 八、明确不做

| 不做 | 原因 | 依据 |
| --- | --- | --- |
| 消息进入/退出动画、列表 stagger | 每帧全量重建 + Continuous 档；本产品气质比 crisp dashboard 更克制，**stagger 不该补** | `R-12` |
| 页面/路由切换转场 | rail 导航 100+/天 → 永不动画。有现成钩子也不用 | `R-13` |
| 输入框自增高过渡 | 逐字符触发（Tier 1）+ `height='auto'` 强制同步布局 + 布局属性 | `R-14` |
| `scroll-behavior: smooth` | 逐 token 设 `scrollTop`，CSS smooth 追不上 | `R-15` |
| welcome / 空状态 delight 入场 | 每次新建会话都出现 → Tier 2 | `R-16` |
| 发送按钮的键盘触发动画 | Enter 发送（`chat/main.js:1007-1008`）；键盘触发动画是 disqualified。`:active` 只覆盖指针点击，**不冲突** | `R-17` |
| 加载骨架 shimmer | 高频面上的持续动画，无信息量 | 本表 |
| 消息逐字打字机 | 后端已是 token 流，只会延迟首字、增加掉帧 | v1 保留 |
| 给 `.answer`/`.final-answer` 内容加 fade-in | 流式每帧重建，持续闪烁 | v1 保留 |
| 页面级视差、背景粒子、滚动驱动的大范围动画 | 与灰阶克制风格冲突；`.conversation` 是滚动容器且全站 11 条 `backdrop-filter: blur()`，极易掉帧 | v1 保留 |
| 3D 翻转、弹性 overshoot 用在对话区 | 图谱已有专属动效语言，对话区保持安静 | v1 保留 |
| 消息进出做高度收合动画 | 与自动滚动逻辑冲突，易抖 | v1 保留 |
| 给 `confirmation-enter`/`artifact-enter` 改 transition | 审批卡停留到被回答、右侧面板每次打开重放进入**正是想要的**。§4 的「不可中断」红线针对 toast/开关/拖拽这类快速可逆 UI | `R-08` |
| 删 `conversation-status-spin` / `model-effort-drift` | 前者挂在 12px 图标上且 `linear infinite` 正确；后者 `paused` 直到 `[open]`，设计得很好 | `R-03` `R-04` |
| 把侧栏 `width` 过渡改成 `transform` | 折叠**有意推动主区内容**，用 transform 会脱节 | `R-06` |
| 修 `conversation.css:1014-1016` 的 `transition-property:none` | 有意的布局抖动防护：面板打开会重排整个会话区，过渡会连续掉帧 | `R-07` |
| 清理 `conversation.css:1053` | **不是死规则**：`.right-panel`（`:895`）在 `:905` 确有 `animation: artifact-enter`，`:1053` 是正确生效的 reduced-motion 兜底 | `R-01` `R-02` |

---

## 九、性能与兼容性

- **三层成本模型**（`animation-performance`）：`transform`/`opacity` → 仅合成；`box-shadow`/`border-radius`/`color` → 绘制+合成；`width`/`height`/`padding`/`margin`/`top`/`left` → 布局+绘制+合成。60fps 预算 16.7ms、120Hz 只有 8ms，复杂页面一次 layout 可 >100ms。
  现状**整体纪律良好**：全站 **0 处 `transition: all`**；23 条有效 transition 逐条按属性分类 = **16 条 composite-only + 5 条含 paint + 2 条含 layout**。其中真正需要动的只有 3 条：`box-shadow`（`F-08`）、`inline-size`（`F-09`）、`width` 时长（`F-10`）；其余 4 条 paint 是 `background`/`color`，成本可接受。
- **换算套路**：`width`/`height` → `scale()`；`top`/`left` → `translate()`（百分比相对自身）；`display`/`visibility` → `opacity` + `visibility:hidden`；`box-shadow` → `filter:drop-shadow()`。
- **绝不用 `transition: all`**（会意外命中布局属性）。
- **不在父元素改 CSS 变量驱动子元素 transform** —— Vaul 抽屉约 20 项即卡。`right-panel.js:33` 正是这个模式（`F-06`）。
- **`backdrop-filter` 成本**：**11 条** `blur()` 声明（20px ×8、12px ×2、22px ×1；`theme.css:97,137,165,204`、`appearance.css:92`、`conversation.css:218,904,1059`、`evolution/style.css:225,283`、`materials/style.css:98`），另有 7 条 `-webkit-` 前缀重复、1 条 `sidebar.css:325` 的 `none` 重置。带 backdrop-filter 的层做 transform 动画会整层重新合成 —— 这些元素的动画时长压到 `--dur-fast`（200ms）以内，避免多个大面板并行动画。
- **不要**给 `.conversation` 加 `will-change`（长列表撑爆合成层）。
- **工具选择（cheapest that works）**：hover/按压/颜色/类切换 → CSS transition；无 JS 入场 → `@starting-style`；页面忙时仍需流畅的预定动画 → CSS animation；程序化控制无库 → WAAPI。
  本应用**无框架、无动效库、无构建步骤**（唯一 vendor 是 xterm），因此上游 React/Motion 相关配方（spring、layout 动画、exit、手势）**不可用**，对应工具是 CSS transition + WAAPI。
- **新语法支持面**：`@starting-style`（Chrome 117+ / Safari 17.4+ / Firefox 129+）、`transition-behavior: allow-discrete`（Chrome 117+ / Safari 17.4+）、`interpolate-size`（Chrome 129+ / Safari 17.4+）、`::details-content`（Chrome 135+ / Safari 26+）。都按渐进增强写。**需你确认日常浏览器**（本机 `browser_use` 走 Chrome/Edge，Safari 支持面更紧）。
- **两处未验证项**（审计已标注，实施前须实测）：
  1. `filter: drop-shadow()` 在非 Chrome 引擎是否真能合成 —— 上游文档自身写「measure elsewhere」。
  2. `@starting-style` + `allow-discrete` 在你日常浏览器是否生效；不支持则 dialog 退化为无进入（界面不变坏，但 P1 第 1 项收益归零）。

---

## 十、验收方式

1. **前端纯函数测试**：`node --test tests/frontend/*.mjs`（现有 11 个，含 `chat-timeline.mjs`、`chat-queue.mjs`、`artifacts.mjs`、`plan-view.mjs`）。
2. **Python 回归**：`pytest tests/test_web.py tests/test_websocket.py tests/test_chat_e2e.py` 等 Web 用例。
3. **新增 `tests/frontend/motion.mjs`**：断言
   - `motion.css` 的 3 条曲线 / 4 档时长已定义，且**全站无 `ease-in`**、无 `transition: all`；
   - 无 UI 时长 >300ms（模态/抽屉白名单除外）；
   - `prefers-reduced-motion` 下 `opacity`/`color` 过渡**仍存活**（防 F-07 回归成「抹掉一切」）；
   - `motion.js` 的 `hide()` 在 reduced-motion 下仍会置 `hidden=true`（定时器兜底）。
4. **按 `review-animations/STANDARDS.md` 复跑一遍审查**：改完再走一次同一套标准，输出 `Before|After|Why` 表，确认 F-01…F-16 逐条关闭、无新增违规。
5. **浏览器实测**：`browser_use(mode=local)` 打开本地 WebUI，逐项核对 hover、按压、弹层 origin、dialog 进出与遮罩淡入、`details` 展开、侧栏收展、右侧面板拖拽、toast、按住确认、流式滚动；开/关系统「减弱动态效果」各跑一遍；有条件时再开「减少透明度」与「增加对比度」。
6. **观感基线**：改动前后各录一段「发送消息 → 流式输出 → 展开执行过程 → 切会话 → 开设置」的屏幕录制对比。
7. **feel-check**：hover 手感、按压是否过强、滚动平滑是否「跟手」——这些无法从代码判断，必须你实际用一天再定。

---

## 十一、需要你决定的四件事

1. **日常浏览器**是 Chrome/Edge 还是 Safari？
   决定 `@starting-style` / `transition-behavior: allow-discrete` / `interpolate-size` / `::details-content` 能否作为主要手段（否则 P0#5 与 P1#1 要退化成 JS 驱动，成本上升）。
2. **风格强度**（v2 已整体比 v1 更克制）：
   - **A 极克制**：只做 P0 的 1/2/3/4/10（ease-in、按压、hover 颜色、origin、reduced-motion 语义）—— 纯 CSS，零 JS，约 1 天
   - **B 标准（推荐）**：完整 P0 + P1 的 1/2/3/4（dialog、滚动平滑、拖拽节流、toast）
   - **C 明显**：B + P1#5 替换原生 `confirm`/`prompt`（含按住确认交互形态变更）+ P0#14 token 全量收编
3. **rail 选中指示条（F-16）做不做？** 取决于你实际一天点几次左侧 rail：数十次 → 做（`transform` 位移 + ≤150ms）；接近 100+ → 不做。**这个只有你知道。**
4. **是否投入 P2** 的 keyed 渲染重构 —— 建议以「长会话是否真的卡」为依据，而不是动效。

> v1 的第 3 问「是否接受为消息进入动画加 `WeakSet`」**已撤销**：该方案连同目标一起被否决（`R-12`）。

---

## 十二、v1 → v2 修订记录

| # | v1 内容 | v2 处置 | 依据 |
| --- | --- | --- | --- |
| 1 | P1#4 切页过渡 | **删** | `R-13` |
| 2 | P1#2 消息进入动画（WeakSet） | **删** | `R-12` |
| 3 | P0#1 全量统一 hover 过渡（含 `:active{translateY(1px)}`） | **收窄**为颜色、≤120ms、`ease`、不加位移；按压改 `scale(.97)` | `F-02` `F-03` |
| 4 | P0#6 输入框高度过渡 | **删** | `R-14` |
| 5 | P0#9 welcome 进入 `fade-rise 320ms` | **删** | `R-16` |
| 6 | P1#6 加载骨架 shimmer | **删** | 高频档持续动画 |
| 7 | `--ease-standard: cubic-bezier(.2,.8,.2,1)` | 换 `--ease-out: cubic-bezier(0.23,1,0.32,1)`；`--ease-exit`（=内置 ease-in）**删**；`--ease-emphasis` 并入 | `F-11` |
| 8 | `--dur-slow: 360ms` | 改 `--dur-modal: 240ms`；**UI 上限 300ms**，例外只有模态/抽屉/吐司 | `F-10` |
| 9 | 未提及 | **补**：频率分级闸门、pointer 门控、`prefers-reduced-transparency`、非对称时序、一容器一次入场、reduced-motion 从「归零」改「更柔和」 | `F-07` `F-13` `F-15` |
| 10 | 现状数字（29 transition / 6 keyframes / 114 hover / `navigation:29` / `main.js:479`） | 更正为审计口径（28 条含 5 条 `none` / 7 keyframes / 115 实例·71 逻辑交互 / `:30` / `:478-479`）；「右侧面板无动效」更正为**有** `artifact-enter`；dialog 数 6 → **7**（补 `.project-picker`）；`backdrop-filter: blur()` 12 → **11** 处（第 12 条是 `none` 重置）；有效 transition 中 paint 类 6 → **5** 条 | `R-01` `R-02` |

**关于「一容器一次入场」**：v1 的 welcome 入场与历史列表 stagger 理论上会撞车，但两者已分别被 `R-16`/`R-12` 否决，**实际不冲突**。该约束在 v2 里的作用是防止将来给 dialog 加进入时又给内部列表加一遍（见 §六.1）。
