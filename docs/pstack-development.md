# pstack 开发经验移植记录

kkbot 从 Lauren Tan 的 pstack 移植了开发工作流和专项方法，使用现有的代码模式、工具注册表和运行时权限。上游依赖 Cursor 的命令、模型设置、后台代理和 PR 自动发布机制。kkbot 的版本通过 `load_playbook`、`list_skills` 和 `read_skill` 选择指导，按现有授权执行任务。小改动可直接处理。在发布包中随工作流附带 [pstack 的 MIT 许可证](../kkbot/plugins/agent/code_workflows/PSTACK-LICENSE.txt)。

## 工作流

kkbot 的工作流 ID 来自 [工作流清单](../kkbot/plugins/agent/code_workflows/catalog.yaml)。上游文件位于 pstack 的 `skills/poteto-mode/playbooks/`。

| kkbot 工作流 | pstack 来源 | 带入的方法 |
| --- | --- | --- |
| `investigation` | `investigation.md` | 从真实入口追调用链，用证据判断假设 |
| `bug-fix` | `bug-fix.md` | 原入口复现、排除假设、失败先行、修复后复验 |
| `feature` | `feature.md` | 先明确数据形态与验收，再接通最小可用路径 |
| `refactoring` | `refactoring.md` | 固定行为基线，小步迁移调用者 |
| `performance`、`hillclimb` | `perf-issue.md`、`hillclimb.md` | 基准与剖析分开，单假设试验，重复测量 |
| `runtime-forensics`、`trace-forensics` | 同名文件 | 固定实际版本与状态，将轨迹变成可查证的记录 |
| `prototype`、`visual-parity` | 同名文件 | 隔离原型实验，固定视觉基线并检查交互 |
| `eval` | `eval.md` | 对照样例、先定判据，从轨迹核对各组实际行为 |
| `multi-phase-plan` | `multi-phase-plan.md` | 依赖排序，每阶段可独立验证 |
| `session-pickup` | `session-pickup.md`、`pause-safely.md` | 按实际产物和证据续跑 |
| `authoring-a-skill` | `authoring-a-skill.md` | 从真实入口验证发现、引用及使用 |
| `delivery-review` | `opening-a-pr.md`、`shipping.md` | 复核差异、直接运行本次变更的用户路径、留下证据 |

## 专项 Skill

工程 Skill 放在 [项目技能目录](../kkbot/data/skills/)，统一使用 `label: 代码`。下表的来源均为上游 `skills/<name>/SKILL.md`，其中「工作流」指上表的 playbook。

| kkbot Skill | pstack 来源 |
| --- | --- |
| `code:architecture` | `architect`、`principle-model-the-domain`、`principle-boundary-discipline`、`principle-type-system-discipline` |
| `code:contract-compatibility` | `principle-boundary-discipline`、`principle-migrate-callers-then-delete-legacy-apis` |
| `code:root-cause` | `principle-fix-root-causes`、`principle-attack-the-premise` |
| `code:tdd-regression` | `tdd`、`principle-test-behavior-not-implementation` |
| `code:blast-radius` | `blast-radius` |
| `code:benchmark-discipline` | `benchmark-checklist`、`principle-explain-the-number` |
| `code:idempotent-operations` | `principle-make-operations-idempotent` |
| `code:isolated-concurrency` | `principle-separate-before-serializing-shared-state`、`principle-sequence-verifiable-units` |
| `code:verification-harness` | `create-verification-skill`、`maintain-verification-skill` |
| `code:same-surface-verification` | `principle-prove-it-works`、`create-verification-skill` |
| `code:small-diff` | `principle-laziness-protocol`、`principle-subtract-before-you-add`、`principle-minimize-reader-load` |
| `code:decision-evidence` | `principle-exhaust-the-design-space`、最小原型工作流 |
| `code:delivery-review` | `blast-radius`、PR 准备与交付工作流 |
| `code:technical-writing` | `technical-writing` |
| `code:session-pickup` | 中断续跑工作流、`show-me-your-work` |
| `code:skill-authoring` | 编写 Skill 工作流、`create-verification-skill` |
| `code:task-evaluation` | 评估工作流、`arena` 的对照评估思路 |

工作流索引只列出适用场景。读取工作流返回正文和推荐的 Skill 名称，Skill 正文由模型按需读取。用户仍可在个人 Skill 目录添加自己的方法。
