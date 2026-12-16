# 用例注册契约 (Test Case Schema)

本文件是需求 ↔ 用例关联的**唯一数据契约**。所有层级的用例都必须能被
`closed_loop trace` 解析；不能解析的用例不进入追溯，也不被门禁承认。

## 1. 稳定 ID

```text
TC-{REQ}-{L1|L2|L3}-{NNN}
```

- `REQ` 使用需求 ID（`REQ-YYYYMMDD-NNN`）。
- `L1` = 单元测试（UT），`L2` = 接口/契约测试（API），`L3` = 浏览器 E2E（UI）。
- `NNN` 是需求内该层的三位序号，从 `001` 开始。
- 例：`TC-REQ-20261213-001-L2-003`。

ID 一经创建不得改变。历史 ID（`UT-xxx`、`API-xxx`、`E2E-xxx`）写入
`legacy_ids`，用于在日志、旧报告和人的记忆中建立映射，**不得**再作为主键。

## 2. L1/L2 用例分片

一个用例一个文件：`knowledge/test-cases/TC-{REQ}-{L1|L2}-{NNN}.yaml`。

```yaml
schema_version: 1
id: TC-REQ-20261213-001-L1-003
legacy_ids: [UT-order-003]
requirement_id: REQ-20261213-001
ac_ids: [AC-2]
layer: L1_UT                    # L1_UT | L2_API
service_id: order-service
title: 金额为负时拒绝创建订单
status: active                  # active | quarantined | superseded | obsolete
asset:
  test_file: tests/unit/test_order.py
  test_method: test_reject_negative_amount
  collection: null              # L2 使用
  request_name: null            # L2 使用
guards: []                      # 本用例看护的缺陷 ID
last_run:
  at: null
  result: not_run               # pass | fail | skipped | not_run | partial
  evidence: null
  run_id: null
created_at: '2026-12-13'
updated_at: '2026-12-13'
```

字段规则：

| 字段 | 必需 | 规则 |
|------|:---:|------|
| `id` | ✅ | 必须与文件名一致，且内嵌的 REQ/layer 与字段一致 |
| `requirement_id` | ✅ | 必须存在于 `requirements-tracker.yaml` |
| `ac_ids` | ✅ | 至少一个；必须存在于 `requirement.md` 的验收标准表 |
| `layer` | ✅ | `L1_UT` 或 `L2_API`（L3 不走分片） |
| `service_id` | ✅ | 用例归属的服务；跨服务 E2E 填前端或编排服务 ID |
| `title` | ✅ | 一句话描述被测行为 |
| `status` | ✅ | 只有 `active` 参与覆盖与门禁 |
| `asset.test_file` + `asset.test_method` | L1 ✅ | 测试文件与方法必须真实存在（执行时校验） |
| `asset.collection` 或 `asset.request_name` | L2 ✅ | Newman 集合路径 / 请求名 |
| `guards` | — | 缺陷 ID 列表；`closed_loop issue guard` 会回写 |
| `last_run` | ✅ | 结果与时间由执行者回写，不得手填 `pass` |

## 3. L3 用例（E2E）

`knowledge/requirements/{REQ}/e2e-cases.yaml`，由 `sw-e2e-designer` 产出：

```yaml
schema_version: 1
requirement_id: REQ-20261213-001
cases:
  - id: TC-REQ-20261213-001-L3-001
    legacy_ids: [E2E-CART-001]
    requirement_id: REQ-20261213-001
    ac_ids: [AC-3]
    layer: L3_UI
    service_id: web
    title: 完整下单流程
    category: functional          # functional | non-functional | compatibility
    subcategory: happy            # happy | error | boundary | state | auth | ...
    priority: P0
    status: active
    journey: 浏览 → 加购 → 结算 → 支付成功
    given: ["users 表存在 id='e2e-u-001'，balance=1000.00"]
    when: ["打开 /products", "搜索 test-product", "点击 data-testid=buy-btn"]
    then: ["显示 '支付成功'", "GET /orders?userId=e2e-u-001 返回 status=PAID"]
    cleanup: ["DELETE FROM orders WHERE user_id='e2e-u-001'"]
    selectors:
      - {step: 1, target: 'data-testid=search-input', action: fill}
      - {step: 3, target: 'data-testid=buy-btn', action: click}
    guards: []
    last_run: {at: null, result: not_run, evidence: null, run_id: null}
```

`given/when/then/cleanup` 必须非空且是具体值；禁止 `{占位符}`。执行由
`sw-browser-tester` 完成并回写 `last_run`，执行结果文件仍写
`browser-e2e-results.yaml`。

## 4. 覆盖语义

- 一条 AC 被覆盖 = 至少一个 `status: active` 的用例声明了该 AC。
- 一个用例可以覆盖多条 AC（`ac_ids` 列表），但必须分别证明；不得为了凑
  覆盖把无关 AC 塞进来。
- 层间不是替代关系：涉及 API 契约的 AC 必须有 L2；涉及用户旅程的 AC 必须
  有 L3；纯逻辑的 AC 至少有 L1。`closed_loop trace` 只做“至少一层”检查，分层义务由
  设计门禁按 `references/traceability-rules.md` 判定。

## 5. 禁止事项

- 禁止在 `traceability.yaml` / `index.yaml` 中手写内容。
- 禁止删除失败用例来“通过”门禁；只能改 `status: quarantined`（需理由）或
  修正用例。
- 禁止用 `last_run.result: pass` 手工伪造证据；必须由执行者带 `evidence`
  路径回写。
- 禁止在 `ac_ids` 中引用不存在的 AC；AC 缺失时先补需求，再挂用例。
