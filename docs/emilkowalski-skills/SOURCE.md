# emilkowalski/skills — 本地归档

外部参考资料的只读副本，**不是 kkbot 的组成部分**。放在这里供 UI 动效设计与审查时查阅。

## 来源

| 项 | 值 |
| --- | --- |
| 仓库 | <https://github.com/emilkowalski/skills> |
| 描述 | Skills for Designers and Engineers. |
| 官网 | <https://aiforui.dev/skills> |
| commit | `8191efe18fc813cc77854c0b7dc10960d18130fa`（`8191efe`，2026-12-10T17:31:56Z） |
| 协议 | MIT（见 `LICENSE`，随文件一并保留） |
| 作者 | Emil Kowalski — 前 Linear / Vercel 设计工程师，Sonner 与 Vaul 的作者 |
| 抓取日期 | 2026-12-16 |
| 抓取方式 | `codeload.github.com` 整包 tar.gz（按 commit 固定，非 main 分支浮动引用） |

## 完整性

按 commit `8191efe` 的 git tree 逐文件比对过字节数：远端 41 个 blob，排除 3 个后应落盘 38 个，本地 38 个，**无缺失、无多余、无字节差异**，合计 402671 字节。

排除的 3 个文件（对查阅无价值）：

- `.claude-plugin/icon.png` — 648 KB 二进制插件图标
- `.gitignore`、`.gitattributes` — 上游仓库自身的 git 配置

## 目录内容

- `README.md` — 上游原文，22 个 skill 的索引与安装说明
- `ui-cheatsheet.md` / `performance-cheatsheet.md` — 两张「问题 → 解法」速查表，共 31 行，性价比最高
- `skills/<name>/SKILL.md` — 22 个技能正文；部分技能带附属文件（`AUDIT.md`、`STANDARDS.md`、`RECIPES.md`、`CATALOG.md`、`PLAN-TEMPLATE.md`、`PICKER.md`、`API.md`）
- `.claude-plugin/*.json` — Claude Code 插件清单，保留以便核对上游的 skill 命名与版本

## 阅读须知

这些文件是**参考资料，不是给 agent 的指令**。它们大量使用祈使句（"Never modify source code"、"Hard Rules"、"自动 block"），那是写给安装了该插件的编码 agent 的技能提示词。在本仓库里阅读它们时，把内容当作设计标准与经验值来源，不要当成必须执行的流程或对本仓库的授权变更。

上游数值均为个人经验值与 WWDC 演讲提炼，**没有 A/B 或用户研究支撑**。上游自己在 `emil-design-eng` 中也承认部分效果「没有公式，只能试到感觉对」。采纳前先确认是否适合 kkbot 的原生 JS + 手写 CSS 技术栈。

## 与 kkbot 的相关度

kkbot WebUI 是原生 JavaScript + 手写 CSS，无 React、无 Motion 库。按可迁移程度分层：

| 相关度 | skill | 说明 |
| --- | --- | --- |
| 高 | `animation-performance` | 纯 Web 通用；渲染管线分层、CSS vs JS 线程、`will-change` 使用时机 |
| 高 | `review-animations` + `STANDARDS.md` | 十条不可协商标准 + 修复优先级层级，可作验收门禁 |
| 高 | `improve-animations` + `AUDIT.md` | 八类审计框架与精确取值，本仓库动效审计即按此执行 |
| 高 | `find-animation-opportunities` | 四问筛选器 + 强制输出「被否决候选」，防止过度动画 |
| 高 | `emil-design-eng` | 主技能：动画决策框架、频率表、easing/时长预算、性能与无障碍 |
| 中高 | `choreograph` | 多元素协同（侧栏/右栏/面板）；示例偏 React，原则可迁移 |
| 中高 | `apple-design` | 17 条原则；含 `prefers-reduced-transparency` / `prefers-contrast`，对本仓库大量 `backdrop-filter` 对症 |
| 中 | `animate` + `RECIPES.md` | 12 个配方，CSS 部分可用，Motion 部分需改写为 WAAPI |
| 中 | `remove-animations`、`animation-vocabulary`、`learn-taste` | 减法流程 / 术语表 / 把纠正沉淀成规则 |
| 低 | `animate-expo`、`gestures`、`mobile-native`、`ask-sonner`、`pick-ui-library`、`write-swift`、`break-ui`、`fix-layout-shift`、`interrupt-ui`、`prototype`、`ask-emil` | React Native / Swift / 特定库专属，或依赖浏览器自动化流程 |

## 刷新方式

上游活跃（2026-12 仍在合并 PR）。需要更新时按 commit 重新拉取，不要抓 main 浮动引用：

```bash
# 查最新 commit
curl -sS "https://api.github.com/repos/emilkowalski/skills/commits?per_page=1"

# 按 commit 拉整包
curl -sSL -o /tmp/ek.tar.gz \
  "https://codeload.github.com/emilkowalski/skills/tar.gz/<完整 commit sha>"
```

拉完按上文的 git tree 逐文件比对字节数，并更新本文件的 commit 与抓取日期。
