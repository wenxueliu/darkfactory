# 追溯规则与门禁 (Traceability Rules and Gates)

## 1. 三条不变量

```text
I1  每个 AC 至少被一个 active 用例覆盖
I2  每个 active 用例在允许新鲜度内有一次 PASS 证据
I3  每个已闭合缺陷至少绑定一个守卫用例，且该用例声明了本缺陷
```

门禁只接受 `closed_loop trace` 的计算结果。人工“看过了”不算证据；手写的追溯矩阵不被接受，
只能引用生成的 `traceability.yaml`。

## 2. 覆盖与缺口

| 概念 | 定义 | 处置 |
|------|------|------|
| `uncovered_acs` | 没有任何 active 用例声明的 AC | 补用例；若该 AC 无法测试，需在 `requirement.md` 中改写为可验证条件或显式标注 `manual` 并人工签字 |
| `execution_failures` | 最近一次结果非 `pass`，或时间戳缺失/超过 `--max-age-days` | 重跑；环境问题走 `sw-deployer`，代码问题登记 issue |
| `open_issues` | 该需求下状态不属于 `closed/duplicate/wontfix` 的缺陷 | 交付前必须归零，或由人工签署 `deferred` |
| `guard_gaps` | `guard_bound/closed` 但没有 `guards` 的缺陷 | 回到 `sw-issue-manager` 补守卫 |
| `orphans` | 无效引用（未知需求/AC/缺陷/用例） | 修正引用；孤儿用例要么补需求，要么标记 `obsolete` |

## 3. 门禁矩阵

| 消费点 | 读取 | 判定 | 失败后果 |
|--------|------|------|---------|
| 设计门禁（Stage 1/2/3 汇总） | `traceability.yaml.gates.ac_coverage` | 每个 AC 至少一层有设计用例 | 阻断进入拆分 |
| 执行门禁（每个 wave） | `traceability.yaml.gates.execution` | 声明覆盖的任务用例全绿 | 阻断合并 |
| 测试门禁（merge→test） | `gates.execution` + `open_issues` | 全绿且无未分类失败 | 阻断进入交付 |
| 交付门禁 G5 | `gates.passed` + `open_issues` + `guard_gaps` | 三条不变量全部成立 | 阻断发布 |
| 需求变更 | `traceability.yaml` 新旧对比 | 变更后 AC 集合与覆盖重算 | 触发用例修订 |

## 4. 新鲜度

- `--max-age-days` 默认 14。交付门禁可用 7，日常开发可用 30。
- 结果时间戳缺失、无法解析或未来时间一律视为不新鲜。
- 只看“最近一次”结果；历史失败若已修复，必须用新的 PASS 覆盖，而不是删除记录。

## 5. 分层义务（设计门禁判定，不由脚本自动推断）

| AC 类型 | 最低覆盖 |
|---------|---------|
| 涉及 API 端点 / 契约 | L2 必选 |
| 涉及用户交互 / 旅程 | L3 必选 |
| 纯算法 / 纯逻辑 | L1 必选 |
| 非功能（性能/安全/兼容） | 按 `business_domain` 场景矩阵 |

脚本无法理解语义，所以“层次是否足够”由设计门禁在阅读 AC 文本后判定；
脚本负责把“声明了什么、跑没跑、过没过”变成确定事实。

## 6. 命令与退出码

```bash
python3 -m closed_loop trace validate [--requirement REQ] [--json]
python3 -m closed_loop trace index
python3 -m closed_loop trace derive [--requirement REQ] [--update-tracker]
python3 -m closed_loop trace check --requirement REQ [--max-age-days 14] [--update-tracker] [--json]
python3 -m closed_loop trace record-run --case TC-... --result pass --evidence PATH
python3 -m closed_loop trace collect --requirement REQ --source junit|newman|browser --path PATH [--strict] [--dry-run]
python3 -m closed_loop trace select --requirement REQ [--changed-file PATH] [--service SVC] [--ac AC] [--layer L1_UT] [--risk-weighted] [--top N]
python3 -m closed_loop trace metrics [--write PATH] [--check] [--min-ac-coverage 1.0]
python3 -m closed_loop trace orphans
```

| 退出码 | 含义 |
|--------|------|
| 0 | 校验通过 / 门禁 PASS |
| 1 | 存在违规或门禁 FAIL |
| 2 | 输入不可用（缺 tracker、文件损坏、路径错误） |

## 7. 度量口径

`traceability.yaml.summary` 直接提供：

- `acs_covered / acs_total` → 需求-用例覆盖率；
- `cases_passing / cases_total` → 执行通过率；
- `open_issues` → 未闭合问题；
- `guard_gaps` → 守卫缺口。

跨需求汇总由 `closed_loop trace metrics` 输出（AC 覆盖、执行通过率、漏测归因、守卫绑定、
复发、MTTR、服务维度），可用 `--check` 卡阈值；看板外接属于 P3。
