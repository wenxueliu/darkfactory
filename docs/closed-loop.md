# 需求-用例-缺陷闭环 (Requirement ↔ Case ↔ Defect Loop)

> 本文描述 v2 闭环的数据契约、命令、门禁和落地步骤。相关 Skill：
> [`sw-traceability`](../skills/sw-traceability/SKILL.md) 与
> [`sw-issue-manager`](../skills/sw-issue-manager/SKILL.md)。
>
> 目标架构（流程/能力/Profile/Rule Pack 解耦）和迁移路线见
> [closed-loop-framework.md](closed-loop-framework.md)。

## 1. 目标

闭环要回答三个问题，且答案必须是**机器可校验的事实**：

```text
I1  每条 AC 是否被用例覆盖？          → traceability.yaml.gates.ac_coverage
I2  这些用例最近一次是否真的通过？      → gates.execution
I3  漏测问题修完后，是否留下了守卫？    → gates.issue_closure
```

三条同时成立，交付门禁 G5 才 PASS。设计文档里的矩阵、聊天里的“已验证”、
Agent 的自报完成，都不算证据。

## 2. 实体与文件布局

```text
knowledge/
├── requirements/{REQ}/
│   ├── requirement.md              # AC 权威定义
│   ├── e2e-cases.yaml              # L3 用例（权威，设计期产出）
│   ├── traceability.yaml           # 派生：AC→用例→结果→问题
│   └── traceability.md             # 派生：人读报告
├── test-cases/
│   ├── TC-{REQ}-L1-001.yaml        # L1 用例分片（权威）
│   ├── TC-{REQ}-L2-001.yaml        # L2 用例分片（权威）
│   └── index.yaml                  # 派生索引
├── issues/
│   ├── ISS-YYYYMMDD-NNN/
│   │   ├── issue.yaml              # 权威记录
│   │   ├── issue.md                # 派生报告
│   │   ├── session-context.md      # 独立修复会话输入
│   │   ├── events.jsonl            # 状态迁移日志
│   │   └── evidence/               # 日志/截图/修前修后输出
│   └── index.yaml                  # 派生索引
├── base/                            # graph-wiki 知识库（唯一语义检索源）
└── requirements-tracker.yaml        # 阶段状态 + verification 摘要
```

设计原则：

- **权威源与派生物分离**：`index.yaml`、`traceability.*` 全部由脚本重建，
  手改无效。
- **一用例一文件**：并行 worktree 不会在共享注册表上冲突。
- **问题一目录**：证据、状态、会话上下文互不覆盖。

## 3. 端到端流程

```text
需求澄清
  └─ AC-1..N 写入 requirement.md
       │
设计（服务/特性/E2E）
  └─ L1/L2 用例分片 + L3 e2e-cases.yaml（每条带 requirement_id + ac_ids）
       │
执行（TDD）
  └─ 每个测试登记 TC-*，执行后 closed_loop trace record-run 带证据回写
       │
集成/浏览器测试
  └─ 失败 = 用例失败 或 漏测缺陷
       ├─ 已知问题/环境问题 → 有界循环修复
       └─ 漏测/新行为 → closed_loop issue new 受理
       │
缺陷修复（独立会话）
  └─ /sw-issue ISS-...
       ├─ 建反馈环 → rca → fix
       ├─ 最低层守卫用例 + fails_before / passes_after
       └─ guard → close（写知识）
       │
交付
  └─ closed_loop trace check + closed_loop issue check → G5 → 发布
```

### 3.1 需求 ↔ 用例

用例声明需求，矩阵由脚本生成：

```bash
python3 -m closed_loop trace validate
python3 -m closed_loop trace derive --requirement REQ-20261213-001 --update-tracker
python3 -m closed_loop trace check --requirement REQ-20261213-001 --max-age-days 7
```

- L1/L2 的 `asset` 指向真实测试文件/Newman 集合；L3 的 `asset` 就是
  `e2e-cases.yaml` 里的 GIVEN/WHEN/THEN/CLEANUP。
- 用例 ID 稳定为 `TC-{REQ}-{L1|L2|L3}-{NNN}`，历史 ID 进 `legacy_ids`。
- 一个用例可覆盖多条 AC；一条 AC 至少被一个 active 用例覆盖。

### 3.2 需求 ↔ 问题

问题必须挂在需求与 AC 上：

```bash
python3 -m closed_loop issue new --title "..." --requirement REQ-20261213-001 \
  --service order-service --severity P1 --source iteration-test \
  --ac AC-4 --case TC-REQ-20261213-001-L2-006 \
  --evidence knowledge/issues/ISS-.../evidence/run.log
```

- `ac_ids` 必须已存在于 `requirement.md`；缺 AC 说明需求不完整，先走
  `sw-change-propagator` 创建 CHG 补 AC，批准应用后再挂用例。
- `escaped_from` 记录“本应由哪层拦住”，决定守卫加在哪层。
- 指纹相同的第二次问题自动写 `recurrence_of`，触发守卫失效复盘，而不是
  再修一遍。

### 3.3 问题 ↔ 守卫

```bash
python3 -m closed_loop issue triage --id ISS-... --escaped-from L2_API \
  --root-cause-class missing_branch_guard --component pricing \
  --error-class NegativeAmount --message "amount must be positive"
python3 -m closed_loop issue rca  --id ISS-... --summary "..." --evidence evidence/rca.md
python3 -m closed_loop issue fix  --id ISS-... --commit 9f2c1ab --summary "..." --evidence evidence/fix.log
python3 -m closed_loop issue guard --id ISS-... --case TC-REQ-20261213-001-L1-007 \
  --fails-before evidence/guard-before.log \
  --passes-after  evidence/guard-after.log
python3 -m closed_loop issue close --id ISS-... --knowledge knowledge/lessons/2026-12-13-....md
```

`guard` 会同时：

1. 校验守卫用例存在、active、同需求；
2. 校验 `fails_before` 与 `passes_after` 证据文件真实存在；
3. 把 `ISS-*` 回写到用例的 `guards` 字段（双向可追溯）。

没有“修前红”的测试不是守卫，只是恰好通过的测试。

## 4. 独立修复会话

技能不能创建会话，所以闭环用**自包含 handoff 包**衔接：

```text
knowledge/issues/{ISS}/session-context.md
```

包含身份、现象与证据、确定性反馈环、边界、DoD、禁止事项。新会话只读这一
份文件，入口约定为 `/sw-issue {issue_id}`。复现失败返回 `BLOCKED` 并记录
缺失证据，不允许凭猜测改代码。

## 5. 门禁矩阵

| 阶段 | 检查 | 命令 |
|------|------|------|
| 设计 | 每个 AC 至少一层用例；`e2e-cases.yaml` 通过校验 | `closed_loop trace validate` + `derive` |
| 执行 | 每个 active 用例有新鲜 PASS 证据；新测试已登记 | `closed_loop trace check` |
| 测试 | 无未分类失败；漏测已转 issue | `closed_loop trace check` + `closed_loop issue check` |
| 交付 G5 | 三条不变量全部成立；无孤儿 AC/用例/守卫 | `closed_loop trace check` + `closed_loop trace orphans` |

G5 不可人工跳过：追溯缺口只能补用例/补守卫，或把问题显式 `deferred` 并由
人签字接受风险。

## 6. 知识库

- 唯一语义检索源：`{project-root}/knowledge/base`。`python package.py init`
  默认安装 `graph-wiki-skills` 并执行
  `graph-wiki setup --vault knowledge/base --project <root> --agent none --knowledge-pack software-knowledge`；
  已有 vault 直接复用，`--no-knowledge-base` 才跳过。
- 设计期 `sw-grill-docs` 先查知识库：命中且无冲突 → **备选答案**（带证据
  路径与置信度，请用户确认）；冲突 → CHALLENGE；无命中 → 问题。
- 缺陷闭合时写结构化知识（含 `root_cause_class`、`guard_case`、
  `service_id`），下一次受理先按指纹/服务检索，避免重复踩坑。
- `knowledge/` 下其他目录是工作流状态，不参与语义检索。

## 7. 度量

`traceability.yaml.summary` 直接给出：

| 指标 | 字段 |
|------|------|
| AC 覆盖率 | `acs_covered / acs_total` |
| 执行通过率 | `cases_passing / cases_total` |
| 未闭合问题 | `open_issues` |
| 守卫缺口 | `guard_gaps` |
| 漏测率（按需求/迭代聚合） | `issues[].escaped_from != none` |
| 复发率 | `issues[].recurrence_of` 非空的比例 |
| 汇总报告 | `closed_loop trace metrics --write knowledge/reports/metrics.md` |

## 8. 迁移一个已有项目

1. 初始化工作区时创建 `knowledge/test-cases/`、`knowledge/issues/`、
   `knowledge/base/`。
2. `init` 默认已建立知识库；没有历史知识时保持空 vault 即可。
3. 从现有设计文档/测试文件回填一次用例分片（L1/L2 指向真实文件，L3 迁到
   `e2e-cases.yaml`），历史 ID 放 `legacy_ids`。
4. 运行 `closed_loop trace validate`，修完引用错误后 `derive` 出第一份
   `traceability.yaml`，确认 AC 覆盖缺口清单。
5. 把缺口分配给补测任务；不要为了让门禁变绿而删 AC 或用例。

## 9. 已实现的自动化

### 9.1 结果文件导入

```bash
python3 -m closed_loop trace collect --requirement REQ-... --source junit \
  --path knowledge/requirements/REQ-.../test-artifacts/ --strict
python3 -m closed_loop trace collect --requirement REQ-... --source newman \
  --path <newman-report.json> --strict
python3 -m closed_loop trace collect --requirement REQ-... --source browser \
  --path knowledge/requirements/REQ-.../browser-e2e-results.yaml --strict
```

- JUnit：按 `asset.test_method`（辅以 `file`）映射到 L1 用例；
- Newman JSON：按 `asset.request_name` 映射到 L2 用例；
- 未映射/歧义测试会列出；`--strict` 下直接失败，避免“没登记也算跑过”；
- `--dry-run` 只预览不写回；
- 每条采集到的 `fail` 会出现在 `failure_candidates` 中，并附带一条建议的
  `closed_loop issue new` 命令；脚本不自动建单，受理仍由人/控制器决定。

### 9.2 守卫证据自动采集

```bash
python guard_proof.py --issue ISS-... --case TC-... --fix-commit <sha> \
  --test-command "python -m pytest {file}::{method} -q" \
  [--require-failure-pattern "AssertionError"] --json
python3 -m closed_loop issue guard --id ISS-... --case TC-... --proof-json <proof.json>
```

脚本在 `.worktree/` 下创建父提交和修复提交两个 detached worktree，把守卫用例
materialize 到父提交，分别在修前/修后执行，输出写入 `evidence/` 后清理。
`--require-failure-pattern` 用于排除“收集错误”冒充修前失败；脚本也会拒绝
超时、`no tests ran`、`collected 0 items`、`error collecting`。L3/UI 用例仍需
`sw-browser-tester` 手工提供 WebBridge 证据。

### 9.3 回归选择与度量

```bash
# 按改动文件/服务/AC/层选最小回归集；开放缺陷的守卫总是被带上
python3 -m closed_loop trace select --requirement REQ-... \
  --changed-file services/order-service/src/price.py --json \
  --command-template "pytest {file}::{method} -q"

# 跨需求度量（可选 --check 卡阈值）
python3 -m closed_loop trace metrics --write knowledge/reports/metrics.md \
  --check --min-ac-coverage 1.0 --max-open-issues 0 --min-guard-binding 1.0
```

`select` 的依据：测试文件/集合路径、改动文件所属服务、AC、层；`open_issue_guard`
保证未闭合问题的守卫一定被选中。`--risk-weighted` 按问题历史（未闭合守卫、复发、
最近失败、服务未闭合问题）排序，`--top N` 取前 N 条。`metrics` 输出 AC 覆盖、执行通过率、漏测归因、
守卫绑定率、复发数、MTTR 和服务维度分布。

### 9.4 文档门禁的 traceability 规则

`document_contracts` 新增 `traceability` 规则类型，可把“AC 覆盖/执行结果”从
脚本门禁提升为文档 validator：

```yaml
rules:
  - id: design.traceability
    type: traceability
    severity: error
    gates: [ac_coverage, execution]
    max_age_hours: 24
```

需求 ID 依次从规则字段、frontmatter、正文 `REQ-YYYYMMDD-NNN`、`context` 解析；
缺少 `context.project_root` 或报告缺失/过期/门禁 FAIL 都会产生 finding。

### 9.5 知识入库的机械部分

```bash
python skills/sw-knowledge-agent/scripts/kb_ingest.py plan --json
python skills/sw-knowledge-agent/scripts/kb_ingest.py mark --all
```

只处理哈希清单与类别映射；页面编译仍由 `graph-wiki` 完成。

## 10. 尚未实现（P3）

- 按历史失败率/风险动态调整回归集权重；
- 度量看板接入外部 BI/时序存储；
- `graph-wiki` 页面编译的端到端自动化（当前 `kb_ingest.py` 只做计划与记账）。
