# 问题单契约 (Issue Schema)

一个问题单 = 一个目录 + 一个权威 YAML + 若干证据文件。稳定 ID 为
`ISS-YYYYMMDD-NNN`（UTC 日期，当天递增）。

## 1. 权威记录

`knowledge/issues/{ISS-YYYYMMDD-NNN}/issue.yaml`：

```yaml
schema_version: 1
id: ISS-20261213-004
title: 优惠券叠加后金额为负仍可下单
summary: 结算页未校验优惠后金额符号
status: guard_bound          # 见状态机
severity: P1                 # P0 | P1 | P2 | P3
source: iteration-test       # iteration-test | production | review | monitoring | user-report | design
requirement_id: REQ-20261213-001
ac_ids: [AC-4]
service_id: order-service
component: pricing
escaped_from: L2_API         # none | design | L1_UT | L2_API | L3_UI
root_cause_class: missing_branch_guard
fingerprint: 0aa486db0af95873
detected_by:
  case_id: TC-REQ-20261213-001-L2-006
  evidence:
    - knowledge/issues/ISS-20261213-004/evidence/run-20261213.log
expected: 金额 ≤ 0 时拒绝下单并提示
actual: 订单创建成功，金额为 -12.00
rca:
  summary: 折扣计算后未复用金额校验分支
  evidence: knowledge/issues/ISS-20261213-004/evidence/rca.md
  confirmed_at: '2026-12-13T08:00:00+00:00'
fix:
  commit: 9f2c1ab
  summary: 折扣后统一走 assert_positive_total
  evidence: knowledge/issues/ISS-20261213-004/evidence/fix.log
  verified_at: '2026-12-13T09:00:00+00:00'
guards: [TC-REQ-20261213-001-L1-007]
guard_proof:
  fails_before: knowledge/issues/ISS-20261213-004/evidence/guard-before.log
  passes_after: knowledge/issues/ISS-20261213-004/evidence/guard-after.log
  recorded_at: '2026-12-13T09:10:00+00:00'
duplicate_of: null
recurrence_of: null
knowledge_entry: knowledge/lessons/2026-12-13-negative-total.md
approval: {}                 # deferred/wontfix 需要 {by, reason, at}
created_at: '2026-12-13T07:30:00+00:00'
updated_at: '2026-12-13T09:10:00+00:00'
closed_at: null
```

## 2. 字段规则

| 字段 | 何时必需 | 规则 |
|------|---------|------|
| `requirement_id` | 始终 | 必须存在于 tracker |
| `ac_ids` | 推荐 | 必须存在于需求规格；为空说明 AC 缺失，需先补需求 |
| `service_id` | 始终 | 归属服务；跨服务问题填主要责任服务 |
| `severity` | 始终 | P0/P1 阻断交付 |
| `source` | 始终 | 决定后续流程（迭代测试 / 生产 / 评审 …） |
| `escaped_from` | `triaged` 起 | 漏测归因；决定守卫的最低层 |
| `root_cause_class` | `triaged` 起 | 自由文本分类，建议稳定枚举（见下） |
| `fingerprint` | `triaged` 起 | 16 位 sha1 前缀；用于复发识别与去重 |
| `rca` | `rca_confirmed` 起 | 摘要 + 证据路径 |
| `fix` | `fix_verified` 起 | 提交 + 摘要 + 证据路径 |
| `guards` | `guard_bound` 起 | 至少一个 active 用例，且同需求 |
| `guard_proof` | `guard_bound` 起 | `fails_before` 与 `passes_after` 必须真实存在 |
| `knowledge_entry` | `closed` | 结构化知识文件路径 |
| `approval` | `deferred` / `wontfix` | 审批人 + 理由 |

建议的 `root_cause_class`：

```text
missing_branch_guard | missing_input_validation | wrong_state_transition
race_condition | error_handling_gap | contract_mismatch | data_migration
configuration_drift | observability_gap | requirement_gap
```

## 3. 状态机

```text
reported ──triage──▶ triaged ──rca──▶ rca_confirmed ──fix──▶ fix_verified
   │                    │                                        │
   │                    └────────────── duplicate ◀──────────────┤
   │                                                             │
   └──────────── deferred / wontfix (approval) ◀─────────────────┤
                                                                 ▼
                                                             guard_bound ──close──▶ closed
```

- 只有 `guard_bound` 可以 `close`。
- `duplicate` / `deferred` / `wontfix` 可从任意未闭合状态进入，但必须留痕。
- 不允许把 `closed` 直接改回 `guard_bound`；复发应新建 issue 并设置
  `recurrence_of`。

## 4. 派生文件

- `issue.md`：人读报告，每次状态变化重建。
- `session-context.md`：独立修复会话的唯一输入，见
  `references/session-context-template.md`。
- `events.jsonl`：`{at, event, detail}` 追加行，不重写历史。
- `index.yaml`：全局索引与 open 列表，供 `sw-traceability` 和报告消费。
