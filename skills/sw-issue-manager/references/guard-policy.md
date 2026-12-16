# 守卫策略 (Guard Policy)

守卫不是“再加一个测试”，而是**一条能证明这个缺陷不会再发生的用例**。
本文件定义守卫的选择、证明、去重和升级规则。

## 1. 最低层原则

守卫要加在**能拦住该缺陷的最低层**，而不是一律补 E2E：

| 缺陷性质 | 守卫层 | 例 |
|---------|--------|----|
| 纯逻辑分支 / 计算 / 边界 | L1 UT | 金额符号、四舍五入、空集合 |
| 接口契约 / 校验 / 鉴权 / 错误码 | L2 API | 缺字段 400、越权 403、幂等 |
| 用户旅程 / 页面状态 / 交互 | L3 UI | 支付失败恢复、会话过期跳转 |
| 配置 / 部署 / 环境漂移 | 无自动化守卫 | 用 runbook + 监控；`escaped_from: none` 并说明理由 |

低层能拦住却补在高层，是成本浪费；只有高层能观察到，才允许补 E2E。

## 2. 守卫证明（硬要求）

绑定守卫时必须提供两个真实存在的证据文件：

```text
fails_before   新增用例在**修复前**的提交/工作区上运行，失败输出
passes_after   同一用例在**修复后**运行，通过输出
```

验证方法：

```bash
# 推荐：自动采集（L1/L2）
python guard_proof.py --issue ISS-... --case TC-... \
  --fix-commit <sha> \
  --test-command "python -m pytest {file}::{method} -q" \
  --require-failure-pattern "AssertionError" --json

# 然后直接绑定
python3 -m closed_loop issue guard --id ISS-... --case TC-... --proof-json <guard-proof.json>
```

`guard_proof.py` 的行为：

1. 在 `.worktree/guard-{issue}-before` 创建父提交的 detached worktree；
2. 从修复提交（或当前工作区，若守卫尚未提交）取出守卫用例；
3. 在父提交上执行命令，**必须失败**（可用 `--require-failure-pattern` 收窄
   失败原因，避免“收集错误”冒充修前红）；
4. 在 `.worktree/guard-{issue}-after` 创建修复提交的 worktree，执行同一命令，
   **必须通过**；
5. 将两份输出写入 `knowledge/issues/{id}/evidence/guard-{before,after}-*.log`；
6. 清理自己创建的 worktree，不触碰主工作区。

脚本会拒绝**假阳**：超时（exit 124）、`no tests ran`、`collected 0 items`、
`error collecting` 都不算“修前失败”，而是要求修正命令或 fixture。需要更精确
时用 `--require-failure-pattern` 指定期望的断言/异常文本。

L3/UI 用例无法自动执行：用 `sw-browser-tester` 在修复前后各跑一次，手工附上
WebBridge 证据，再执行 `closed_loop issue guard --fails-before ... --passes-after ...`。

手工兜底（不推荐）：

```bash
git worktree add /tmp/guard-check <fix-parent-commit>
# 把用例复制/检出到该 worktree 后执行，保存输出
<run case> > evidence/guard-before.log
```

没有 `fails_before` 的守卫视为**未证明**：它可能只是恰好通过，不能阻止
回归。`closed_loop issue guard` 会校验两个路径都存在，`closed_loop issue check` 会再次校验。

## 3. 需求缺口优先

如果缺陷违反的行为**没有任何 AC 覆盖**，按以下顺序处理：

1. 先走 `sw-change-propagator` 创建并评估 CHG，补齐 AC；
2. 再登记用例并把 `ac_ids` 指向新 AC；
3. 最后绑定守卫并关闭。

禁止把“bug 当预期”改 AC 来关闭问题；也禁止在 `ac_ids` 里挂一个语义无关
的 AC 来伪造覆盖。

## 4. 复发与去重

- 指纹 = `service | component | error_class | normalized_message | frame`
  的 sha1 前缀。
- 同指纹第二次出现：`triage` 自动写 `recurrence_of`。复发**不允许**再走
  一遍“修 + 加守卫”了事，必须：
  - 复查既有守卫为何没拦住（层级错误？数据不真实？被跳过？）；
  - 写一条知识（pattern/lesson）并考虑 ADR；
  - 在 issue 中记录“为什么既有守卫失效”。
- 同一问题的重复上报用 `closed_loop issue duplicate --of`，不新建独立修复流程。

## 5. 延迟与豁免

只有人能决定“不修”：

```bash
closed_loop issue defer  --id ISS-... --reason "..." --approved-by "<name>"
closed_loop issue wontfix --id ISS-... --reason "..." --approved-by "<name>"
```

`deferred` 仍计为未闭合，交付门禁默认阻断；人工签字接受风险后，在
Release Notes 与交付门禁中显式记录。`wontfix` 必须给出“为何可接受”。

## 6. 关闭前必须真的跑过

`closed_loop issue close` 要求每个守卫用例 `last_run.result == pass` 且带 `evidence`。
顺序是：

```bash
closed_loop trace record-run --case TC-... --result pass --evidence <guard-after.log>
# 或 closed_loop trace collect --source junit|newman|browser ...
closed_loop issue close --id ISS-... --knowledge ...
```

`closed_loop issue check` 还会校验 `rca.evidence`、`fix.evidence`、`guard_proof` 两份
日志和 `knowledge_entry` 仍然存在；证据文件被删除的已闭合问题会让门禁失败。

## 7. 反模式

| 反模式 | 为什么不行 |
|--------|-----------|
| 只跑一遍修复后测试就认为有守卫 | 没有修前失败证据，无法证明看护 |
| 为了绿把断言删掉 / 加 `skip` | 守卫消失，问题会复发 |
| 把 E2E 当万能守卫 | 慢、脆、定位差；应下沉到最低层 |
| 手工改 `issue.yaml` 跳过状态 | 证据链断裂，门禁失效 |
| 关闭后删除 issue 目录 | 丢失复发指纹与复盘依据 |
| 用 `passes_after` 冒充 `fails_before` | 等于没有证明 |

## 7. 与追溯的关系

- 守卫用例必须登记在 `knowledge/test-cases/**` 或
  `knowledge/requirements/{REQ}/e2e-cases.yaml`，并带 `guards: [ISS-...]`。
- `closed_loop trace derive` 会把“已闭合问题是否都有守卫”计入
  `traceability.yaml.issues.guard_gaps`；交付门禁 G5 读取该字段。
- `closed_loop trace record-run` 必须记录守卫用例的执行结果，否则它只是“存在”，
  不是“在跑”。
