# 端到端走查：优惠券结算

这个例子把七类实体串起来，并演示“开发中发现需求不清楚”时任务如何处置。
示例只保留关键字段，完整字段见 [`../contracts/`](../contracts/)。

> **时间线**：第 1 节是变更后的最终需求（rev 2，Q-1 已回答）；第 5 节的
> `CHG-20261213-001` 是把 rev 1 推到 rev 2 的那次变更，它处理的是另一个
> 边界问题 Q-2。各节按“最终状态”展示，不代表同一时刻的快照。

## 1. 需求

`knowledge/requirements/REQ-20261213-001/requirement.yaml`

```yaml
schema_version: 1
id: REQ-20261213-001
title: 优惠券结算与金额下限
revision: 2
status: in_dev
priority: P1
ownership:
  creator: {kind: human, id: alice, name: Alice}
  owner: {kind: human, id: bob, name: Bob, role: requirement-owner}
  executor: {kind: agent, id: sw-controller, instance_id: INST-DESIGN-20261213-001}
workload:
  estimate_hours: 24
  estimate_confidence: medium
  actual_hours: null
service_scope: [order-service, web]
acs:
  - id: AC-1
    text: 单张优惠券在结算时按面额抵扣，金额不得小于 0
    priority: P0
    layers: [L1_UT, L2_API]
    status: active
    revision: 1
  - id: AC-2
    text: 多张优惠券叠加时，抵扣总额不得超过订单金额；为负时拒绝下单
    priority: P0
    layers: [L1_UT, L2_API]
    status: active
    revision: 2
  - id: AC-3
    text: 结算页展示每张优惠券的抵扣额与最终应付金额
    priority: P1
    layers: [L3_UI]
    status: active
    revision: 1
  - id: AC-4
    text: 0 元订单必须带风控标记，且不得绕过库存校验
    priority: P1
    layers: [L1_UT, L2_API]
    status: active
    revision: 2
open_questions:
  - id: Q-1
    text: 优惠券叠加后金额刚好为 0 时，是否允许下单？
    blocking: true
    status: answered
    answer: 允许 0 元订单，但必须打风控标记
design_refs:
  - knowledge/requirements/REQ-20261213-001/design/feature.md
  - knowledge/requirements/REQ-20261213-001/design/services/order-service.md
  - knowledge/requirements/REQ-20261213-001/design/services/web.md
task_ids:
  - TASK-REQ-20261213-001-001
  - TASK-REQ-20261213-001-002
  - TASK-REQ-20261213-001-003
case_ids:
  - TC-REQ-20261213-001-L1-001
  - TC-REQ-20261213-001-L1-003
  - TC-REQ-20261213-001-L2-001
  - TC-REQ-20261213-001-L3-001
issue_ids: [ISS-20261213-001]
change_ids: [CHG-20261213-001]
change_open: false
created_at: '2026-12-13T02:00:00Z'
updated_at: '2026-12-13T02:30:00Z'
```

> `Q-1` 是 blocking。T1 的 `clarify` 会停在人工门；在它被回答前，任务不会
> 进入 `ready`。

## 2. 任务拆分

`knowledge/tasks/TASK-REQ-20261213-001-001.yaml`（order-service，契约 + 后端）

```yaml
schema_version: 1
id: TASK-REQ-20261213-001-001
requirement_id: REQ-20261213-001
title: 结算金额校验与优惠券 API
revision: 1
status: ready
validity: valid
service_id: order-service
task_type: backend
priority: P0
ownership:
  creator: {kind: agent, id: sw-task-decomposer}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-tdd-agent}
workload: {estimate_hours: 4, estimate_confidence: high}
ac_ids: [AC-1, AC-2]
depends_on: []
service_order: 1
wave: 1
allowed_paths:
  - services/order-service/src/pricing/
  - services/order-service/tests/pricing/
context_budget: {max_files: 12, max_tokens: 60000}
definition_of_done:
  - 金额为负时返回 COUPON_OVERFLOW，不创建订单
  - 单张与叠加两种路径都有 L1 用例
  - 新增错误码写入 OpenAPI
test_bindings:
  ut: [TC-REQ-20261213-001-L1-001, TC-REQ-20261213-001-L1-002]
  api: [TC-REQ-20261213-001-L2-001]
  ui: []
commits: []
instance_ids: []
change_id: null
links: {supersedes: null, superseded_by: null}
created_at: '2026-12-13T03:00:00Z'
updated_at: '2026-12-13T03:00:00Z'
```

`knowledge/tasks/TASK-REQ-20261213-001-002.yaml`（web，前端）

```yaml
schema_version: 1
id: TASK-REQ-20261213-001-002
requirement_id: REQ-20261213-001
title: 结算页优惠明细
revision: 1
status: ready
validity: valid
service_id: web
task_type: frontend
priority: P1
ownership:
  creator: {kind: agent, id: sw-task-decomposer}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-tdd-agent}
workload: {estimate_hours: 3, estimate_confidence: medium}
ac_ids: [AC-3]
depends_on:
  - task_id: TASK-REQ-20261213-001-001
    type: API
    blocking: true
    reason: 需要稳定的优惠券明细响应结构
service_order: 1
wave: 2
allowed_paths: [services/web/src/checkout/]
context_budget: {max_files: 10, max_tokens: 60000}
definition_of_done:
  - 展示每张券抵扣额与最终应付
  - 空券/超额/零元三种状态有 UI 断言
test_bindings:
  ut: []
  api: []
  ui: [TC-REQ-20261213-001-L3-001]
commits: []
instance_ids: []
change_id: null
links: {supersedes: null, superseded_by: null}
created_at: '2026-12-13T03:00:00Z'
updated_at: '2026-12-13T03:00:00Z'
```

## 3. 用例

`knowledge/test-cases/TC-REQ-20261213-001-L2-001.yaml`

```yaml
schema_version: 1
id: TC-REQ-20261213-001-L2-001
requirement_id: REQ-20261213-001
ac_ids: [AC-1, AC-2]
layer: L2_API
service_id: order-service
title: 叠加优惠券超过订单金额时拒绝下单
status: active
revision: 2
priority: P0
ownership:
  creator: {kind: agent, id: sw-service-designer}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-integration-tester}
workload: {estimate_hours: 0.5}
asset:
  collection: tests/api/coupon.postman_collection.json
  request_name: POST /orders with stacked coupons
guards: [ISS-20261213-001]
last_run:
  at: '2026-12-13T08:00:00Z'
  result: fail
  evidence: knowledge/issues/ISS-20261213-001/evidence/run-20261213.log
  run_id: run-7f3a91c2
  instance_id: INST-VERIFY-20261213-001
  commit: 9f2c1ab
  ac_revision: 1
  ac_revisions:
    AC-1: 1
    AC-2: 1
trace:
  task_ids: [TASK-REQ-20261213-001-001]
  issue_ids: [ISS-20261213-001]
  change_id: null
created_at: '2026-12-13T04:00:00Z'
updated_at: '2026-12-13T08:00:00Z'
```

## 4. 缺陷与修复

`knowledge/issues/ISS-20261213-001/issue.yaml`

```yaml
schema_version: 1
id: ISS-20261213-001
title: 叠加优惠券后金额为负仍可下单
status: closed
severity: P0
source: iteration-test
requirement_id: REQ-20261213-001
ac_ids: [AC-2]
service_id: order-service
component: pricing
escaped_from: L2_API
root_cause_class: missing_branch_guard
fingerprint: 0aa486db0af95873
detected_by:
  case_id: TC-REQ-20261213-001-L2-001
  evidence: [knowledge/issues/ISS-20261213-001/evidence/run-20261213.log]
  instance_id: INST-VERIFY-20261213-001
ownership:
  creator: {kind: agent, id: sw-integration-tester}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-issue-manager}
workload: {estimate_hours: 2, actual_hours: 1.5}
rca:
  summary: 折扣计算后未复用金额校验分支
  evidence: knowledge/issues/ISS-20261213-001/evidence/rca.md
  confirmed_at: '2026-12-13T08:30:00Z'
fix:
  commit: 9f2c1ab
  summary: 折扣后统一走 assert_positive_total
  evidence: knowledge/issues/ISS-20261213-001/evidence/fix.log
  verified_at: '2026-12-13T09:00:00Z'
  task_id: null
  instance_id: INST-FIX-20261213-001
guards: [TC-REQ-20261213-001-L1-003]
guard_proof:
  fails_before: knowledge/issues/ISS-20261213-001/evidence/guard-before.log
  passes_after: knowledge/issues/ISS-20261213-001/evidence/guard-after.log
  recorded_at: '2026-12-13T09:10:00Z'
duplicate_of: null
recurrence_of: null
knowledge_entry: knowledge/lessons/2026-12-13-negative-total.md
approval: {}
instance_ids:
  - INST-VERIFY-20261213-001
  - INST-FIX-20261213-001
links: {change_id: null, release_id: null, related_issues: []}
created_at: '2026-12-13T07:30:00Z'
updated_at: '2026-12-13T09:10:00Z'
closed_at: '2026-12-13T09:15:00Z'
```

## 5. 开发中发现需求不清楚

T2 执行 `TASK-...-001` 时，发现“叠加后金额为负”没有定义；这是 AC-2 的
边界缺口（Q-2）。任务暂停，写变更：

`knowledge/changes/CHG-20261213-001.yaml`

```yaml
schema_version: 1
id: CHG-20261213-001
requirement_id: REQ-20261213-001
type: clarification
status: verified
revision_before: 1
revision_after: 2
detected_in: T2_develop
detected_by: {kind: agent, id: sw-tdd-agent, instance_id: INST-DEV-20261213-001}
summary: AC-2 未定义“叠加后金额为负”的行为
background: 实现到金额校验分支时发现两种合理解释
evidence:
  - path: knowledge/pipeline/runs/INST-DEV-20261213-001/evidence/ambiguity.md
    kind: report
questions:
  - id: Q-2
    text: 叠加优惠券后金额为负时是否允许下单？
    status: answered
    answer: 拒绝下单，返回 COUPON_OVERFLOW
proposed_resolution: 补充 AC-2 的边界，新增 AC-4 描述 0 元订单风控标记
decision: 采纳 proposed_resolution
ownership:
  creator: {kind: agent, id: sw-tdd-agent}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-controller}
workload: {estimate_hours: 1}
affected:
  acs: [AC-2, AC-4]
  designs: [knowledge/requirements/REQ-20261213-001/design/services/order-service.md]
  tasks: [TASK-REQ-20261213-001-001]
  cases: [TC-REQ-20261213-001-L1-001, TC-REQ-20261213-001-L2-001]
  issues: [ISS-20261213-001]
  services: [order-service]
dispositions:
  - entity_type: task
    entity_id: TASK-REQ-20261213-001-001
    action: supersede
    status: done
    reason: 任务在运行中，AC-2 边界变化导致实现范围变化
    successor_id: TASK-REQ-20261213-001-003
    applied_at: '2026-12-13T05:00:00Z'
  - entity_type: case
    entity_id: TC-REQ-20261213-001-L2-001
    action: refresh
    status: done
    reason: AC-2 revision 变化，旧结果不再新鲜
    successor_id: null
    applied_at: '2026-12-13T05:00:00Z'
approvals:
  - by: bob
    decision: approved
    reason: 边界按风控意见执行
    at: '2026-12-13T04:50:00Z'
applied_instances: [INST-DESIGN-20261213-002]
verified_at: '2026-12-13T05:30:00Z'
created_at: '2026-12-13T04:20:00Z'
updated_at: '2026-12-13T05:00:00Z'
```

处置结果：

| 实体 | 变更前 | 处置 | 变更后 |
|---|---|---|---|
| `TASK-...-001` | `running` | `supersede` | `superseded`，commit/证据保留 |
| `TASK-...-003` | — | 新建 | `ready`，`links.supersedes=...-001` |
| `TASK-...-002` | `ready` | 不动 | 仍 `ready`（不受 AC-2 影响） |
| `TC-...-L2-001` | `active` | `refresh` | `revision=2`、`last_run.ac_revision=1`、`status=stale` |
| `ISS-...-001` | `guard_bound` | 关联 `change_id` | 修复任务按新 AC 验证 |

## 6. 运行实例

`knowledge/pipeline/runs/INST-DEV-20261213-001.yaml`

```yaml
schema_version: 1
instance_id: INST-DEV-20261213-001
engine: dsh-sop
engine_run_id: run-3c9e01ab
template_id: tpl-sw-develop
template_version: 1
stage: dev
status: aborted
requirement_id: REQ-20261213-001
task_id: TASK-REQ-20261213-001-001
issue_id: null
change_id: CHG-20261213-001
parent_instance_id: INST-DESIGN-20261213-001
params:
  instance_id: INST-DEV-20261213-001
  task_id: TASK-REQ-20261213-001-001
  change_id: null
git: {base_sha: 1a2b3c4, head_sha: null, branch: sw/task-001}
gate_results:
  - gate: G2
    status: NOT_RUN
    checked_at: '2026-12-13T04:20:00Z'
    instance_id: INST-DEV-20261213-001
    failures: []
error:
  code: CHANGE_REQUESTED
  message: AC-2 边界未定义，任务在 implement 阶段暂停
  evidence: knowledge/changes/CHG-20261213-001.yaml
started_at: '2026-12-13T03:10:00Z'
finished_at: '2026-12-13T04:20:00Z'
```

## 7. 发布

`knowledge/releases/REL-20261213-001.yaml`

```yaml
schema_version: 1
id: REL-20261213-001
version: 1.4.0
previous_version: 1.3.2
bump: minor
status: released
requirement_ids: [REQ-20261213-001]
ownership:
  creator: {kind: human, id: alice}
  owner: {kind: human, id: bob}
  executor: {kind: agent, id: sw-delivery-manager}
workload: {estimate_hours: 1, actual_hours: 0.8}
readiness:
  unfinished_tasks: []
  open_issues: []
  failing_cases: []
  unverified_changes: []
blockers: []
gates:
  - gate: G5
    status: PASS
    checked_at: '2026-12-13T10:00:00Z'
    instance_id: INST-RELEASE-20261213-001
    failures: []
artifacts:
  tag: v1.4.0
  commit: 4d5e6f7
  changelog: CHANGELOG.md
  release_notes: knowledge/releases/REL-20261213-001-notes.md
  push_target: origin/main
approval:
  by: bob
  at: '2026-12-13T09:50:00Z'
  reason: 四张清单为空，风险可接受
rollback:
  plan: knowledge/releases/REL-20261213-001-rollback.md
  executed_at: null
  reason: null
instance_id: INST-RELEASE-20261213-001
created_at: '2026-12-13T09:30:00Z'
updated_at: '2026-12-13T10:00:00Z'
released_at: '2026-12-13T10:00:00Z'
```

## 8. 关系回放

```text
REQ-20261213-001 (rev 2)
├── AC-1, AC-2 (rev 2), AC-3, AC-4
├── TASK-...-001  backend  order-service  superseded
│     └── TASK-...-003  backend  order-service  done  (supersedes 001)
│           └── commit 9f2c1ab  (Req/Task/Instance trailer)
├── TASK-...-002  frontend web  done
├── TC-...-L1-001 / L2-001 / L3-001 / L1-003(guard)
├── ISS-20261213-001  closed  guard=TC-...-L1-003
├── CHG-20261213-001  verified  successor=TASK-...-003
└── REL-20261213-001  v1.4.0  released
```

这条链上的每个箭头都能用 YAML 字段回查，不依赖聊天记录或人工记忆。
