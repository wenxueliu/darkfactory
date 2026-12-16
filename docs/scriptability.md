# Skill 确定性内容脚本化 (Scriptability)

> 结论先行：技能里的**流程与判断**必须留在 SKILL.md，**可判定、可复现、可计数**的部分应当提取为脚本。
> 本文记录评估口径、已落地的工具，以及按性价比排序的候选清单。

---

## 1. 判断口径

一个技能片段适合脚本化，需要同时满足：

| 条件 | 说明 |
|---|---|
| 输入可枚举 | 文件、YAML/JSON、配置、git 状态，而不是"用户意图" |
| 输出可判定 | 存在明确 PASS/FAIL、计数、ID、路径，或可比较的产物 |
| 无判断空间 | 同样的输入永远得到同样的输出；不需要权衡或解释 |
| 重复出现 | 每次运行都要重新推导，或散落在多个技能中 |

反例（**不要**脚本化）：设计权衡、审查推理、意图分类、提问措辞、合并冲突决策、把"是否值得做"打分。

## 2. 已落地：`scripts/skill_lint.py`

技能契约中最大的确定性部分是**形式规则**：frontmatter 形状、版本与依赖元数据、必需章节、
平台无关引用、相对路径存在性。这类规则以前靠 `sw-writing-skills` 的清单人工执行，
现在由脚本一次判定：

```bash
python scripts/skill_lint.py --check-refs            # 人类可读报告
python scripts/skill_lint.py --check-refs --json     # 机器可读
python scripts/skill_lint.py --skill sw-setup --strict
```

规则分级：

- **error**（退出码 1）：frontmatter 缺失、name 非 kebab-case 或与目录不符、description > 500 字符、
  `metadata.version` / `external_dependencies` 缺失或字段不全、声明了 Input Contract 却缺少
  Input/External Dependency/Output/Acceptance 任一章节、正文出现平台变量、跨技能 `../` 引用、
  被引用的相对文件不存在。
- **warning**：裸脚本名找不到（既不在此技能内、也不在仓库任何技能/根目录）。
- **忽略**：围栏代码块与行内代码，因为技能经常用它们演示"不要这样写"。

`tests/test_skill_lint.py` 把"全部技能 0 error"固定在 CI 里；它已经抓出并修复了
`sw-verification-before-completion` 引用 5 个不存在脚本的问题。

## 3. 候选清单（按 价值/成本 排序）

| # | 技能 | 确定性内容 | 建议脚本 | 成本 | 风险 |
|---:|---|---|---|---|---|
| 1 | `sw-prd` | PRD 骨架、`FR-/SC-/P` 单调编号、文件名冲突后缀、输入历史追加、Change Log 块 | `prd.py render\|append-input\|next-id` | S | 低 |
| 2 | 14 个技能 | 每个技能各自的 `references/path-defaults.yaml` + `path-resolution.md`，共 868 行且已出现分叉 | 统一 `paths resolve --skill <id> --project <root>`，技能保留自己的数据文件 | M | 低 |
| 3 | 全部技能 | 技能形状规则（name/description/metadata/章节/引用存在性） | **已实现**：`scripts/skill_lint.py` | S | 低 |
| 4 | `sw-e2e-designer` | 每个旅程 ≥1 正常/异常/边界、领域矩阵最小条数、兼容矩阵 | `design_gate.py --variant e2e` | S | 低 |
| 5 | `sw-service-designer` | 每组件 ≥2 UT、≥1 边界、≥3 API、UT↔AC 追溯、无 `{placeholder}` | `design_gate.py --variant service` | M | 低 |
| 6 | `humanizer` | 词法规则目录（not-X-but-Y、三段式、加粗标签、弯引号……） | `humanize_lint.py`：**只检测，不改写** | S | 低 |
| 7 | `sw-task-decomposer` | 有向边类型、环检测、拓扑 Wave、并发上限、ID 唯一、tasks/plan 一致性 | `task_graph.py validate\|waves` | M | 中 |
| 8 | `sw-controller` | 阶段门禁：tracker 状态 + 产物存在 + 追溯/缺陷检查 | `phase_gate.py --phase test --requirement REQ-…` | M | 中 |
| 9 | `sw-delivery-manager` | 28 项交付清单 + G1–G5 验收门 | `delivery_gate.py` | M | 低 |
| 10 | 5 个技能 | `requirements-tracker.yaml` 的分散写入（controller / delivery / decomposer / executor / tester） | 单一写入口 `tracker.py set-phase\|add-artifact` | M | 中 |

### 落地路径（已有机器层）

仓库已经有一个 pip 安装的共享层 `document_contracts`（`resolve` / `validate`，分层覆盖 + YAML 规则引擎）。
候选 2、3、10 是跨技能规则，应扩展这一层，而不是复制 N 份脚本；
追溯、缺陷和变更等闭环关系规则及校验已迁入独立内核 `closed_loop`（见
[closed-loop-framework.md](closed-loop-framework.md)），运行时调度、锁和引擎适配在
`closed_loop_runtime`；这些规则不再由各技能私有脚本承载。
`kb-*.py`、`adrkit`、`works.py` 这类尚未进入闭环内核的领域脚本暂留原处。
每个新脚本的硬性要求：

1. 必须带 `tests/` 契约测试（仓库既有习惯）。
2. 写规范状态（`requirements-tracker.yaml`、`tasks.yaml`）必须支持 `--check` / `--dry-run`。
3. SKILL.md 只保留"何时调用 + 如何解读输出"，不再复述算法。

## 4. 明确不要脚本化

| 内容 | 原因 |
|---|---|
| `sw-grill-docs` 四阶段质询 | 术语/ADR/场景/代码的交叉判断是语义工作 |
| `sw-systematic-debugging` 反馈回路选择与迭代 | "先试哪个、如何提高复现率"正是该技能的价值 |
| `sw-brainstorming` 的 HARD-GATE | 把门禁写成脚本等于替用户做设计决策 |
| 四个 reviewer 的审查推理 | 只有输出格式是机械的 |
| `sw-controller` 的 Intent Gate | 分类需要意图推断；脚本最多给建议 |
| `humanizer` 的改写步骤 | 只有检测是确定性的，改写是编辑判断 |
| `sw-finishing-branch` 的合并/推送执行 | 破坏性 git 操作，脚本只生成报告 |

## 5. 维护

- 新增/修改技能后：`python scripts/skill_lint.py --check-refs --strict`
- 全量测试：`python -m pytest tests/ -q`
- 若某个技能连续两次因同一段确定性逻辑被判定失败，优先把它降级成脚本，而不是把 SKILL.md 写得更详细。
