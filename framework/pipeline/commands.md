# 闭环内核与运行态命令契约

内核入口 `python3 -m closed_loop control ...` 提供**确定性校验/门禁命令**：
`check-preconditions`、`gate`、`apply-change`、`verify-change`、
`check-release-readiness`、`check-change-apply`。它只做计算、校验和落盘，
不调度、不启动引擎、不调用 LLM；语义判断仍由 `sw-*` skills 完成。

运行态入口 `python3 -m closed_loop_runtime ...` 提供**驱动执行的命令**：
`run`、`dispatch`、`next-instance-id`、`register-run`、`close-run`、
`schedule ...`、`lock ...`、`evaluate-rules`（运行检查适配器后交内核求值）。
运行态通过内核 API 校验并写入事实，不自行重写规则。

实现见 [`kernel/closed_loop/control.py`](../kernel/closed_loop/control.py)、
[`runtime/closed_loop_runtime/cli.py`](../runtime/closed_loop_runtime/cli.py)、
[`runtime/closed_loop_runtime/scheduler.py`](../runtime/closed_loop_runtime/scheduler.py)、
[`runtime/closed_loop_runtime/locks.py`](../runtime/closed_loop_runtime/locks.py)，测试见
[`../tests/test_pipeline_commands.py`](../tests/test_pipeline_commands.py)、
[`../tests/test_closed_loop_scheduler.py`](../tests/test_closed_loop_scheduler.py)。

## 全局约定

```text
python3 -m closed_loop control <command> [options]     # 内核校验/门禁
python3 -m closed_loop_runtime <command> [options]     # 运行态调度/执行
```

| 约定 | 值 |
|---|---|
| 项目根 | `--project-root PATH`，默认当前目录 |
| 机器输出 | `--json`，stdout 只输出一个 JSON 对象 |
| 退出码 | `0` 通过 / `1` 校验失败 / `2` 用法或 IO 错误 |
| 写盘 | 只有显式标注“写”的命令才改文件；其余只读 |
| 并发 | 写实体时校验 `revision`，冲突返回 `1` 并提示重新读取 |
| 时间 | UTC ISO 8601，统一 `...Z` |

所有路径相对项目根，使用 `/`。

**实现边界**：`gate` 已覆盖 AC 覆盖/分层、任务单服务与依赖、service_order
唯一性、G2 证据与用例新鲜度、G3 失败分类与 commit/revision 匹配、G4
detected/guard/closure、G5 readiness/approval/artifacts、CHANGE closure。
尚未在脚本里实现的两项：`contract_task_before_consumers`（需要跨服务契约
拓扑）和 git commit trailer 的 reflog 校验（需要仓库访问）；这两项由 T2
的模型检查兜底，不能仅凭脚本 PASS 宣布完成。

## 命令

### `init`（规格）

初始化控制面目录、`policy.yaml` 缺省值和派生索引。

```bash
python3 -m closed_loop control init --project-root .
```

写：`knowledge/{tasks,test-cases,issues,changes,pipeline/runs,pipeline/active,releases}/`。

### `next-instance-id`（运行态）

分配逻辑实例 ID。

```bash
python3 -m closed_loop_runtime next-instance-id --stage dev --date 20261213
```

输出：`INST-DEV-20261213-001`。按 `(stage, date)` 原子递增；不做业务锁，
调度器负责在启动前保证唯一性。

### `register-run`（运行态）

登记运行实例，写入引擎返回的 `run_id`。

```bash
python3 -m closed_loop_runtime register-run \
  --instance INST-DEV-20261213-001 --engine-run run-7f3a91c2 \
  --template tpl-sw-develop --template-version 1 --stage dev \
  --requirement REQ-20261213-001 --task TASK-REQ-20261213-001-001
```

按阶段追加 `--task`、`--issue`、`--change`、`--release`、
`--requirement`/`--requirements` 中的对应参数。写：
`knowledge/pipeline/runs/{INST}.yaml`。幂等：同 `instance_id` 重复登记只补
空字段，不覆盖已有 `engine_run_id`。

### `close-run`（运行态）

```bash
python3 -m closed_loop_runtime close-run --instance INST-DEV-20261213-001 \
  --status succeeded --gate G2 --gate-status PASS
```

写：运行记录 `status`、`finished_at`、`gate_results`；释放服务锁。

### 调度与锁（独立入口）

```bash
# 提交一个流程实例；engine=local 在进程内执行 command/script，
# engine=dsh 需要 --engine-command 提供 DSH 宿主桥接
python3 -m closed_loop_runtime schedule start --flow-id sw-develop \
  --params '{"requirement_id":"REQ-...","task_id":"TASK-..."}' \
  --services order-service --engine dsh \
  --engine-command '<host-bridge-command>' --json

# 为每个就绪服务的队首任务提交 dev 实例（会自动把 proposed 置 ready）
python3 -m closed_loop_runtime schedule tasks --requirement REQ-... --engine dsh \
  --engine-command '<host-bridge-command>' --json

# 为已应用变更推导复跑集并提交实例；重复执行跳过已存在的运行
python3 -m closed_loop_runtime schedule change --change CHG-... --engine dsh \
  --engine-command '<host-bridge-command>' --json

# 推进 queued/running 实例：回收过期锁、轮询异步引擎、开始等锁的运行
python3 -m closed_loop_runtime schedule tick --json
python3 -m closed_loop_runtime schedule status --json

# 查看 / 释放服务锁
python3 -m closed_loop_runtime lock status --json
python3 -m closed_loop_runtime lock release --service order-service --instance INST-DEV-... --json
```

调度规则：同一服务同一时刻只允许一个实例持有锁；锁按
`policy.yaml` 的 `scheduling.lock_ttl_minutes` 到期，运行结束（成功/失败/暂停）
自动释放。正常返回文本不是成功，引擎必须返回结构化状态。

`verify-change` 会从变更的受影响实体与 dispositions 推导复跑集，并要求每个
复跑项都有在 `applied_at` 之后成功的运行记录（design/dev/verify/fix）。
缺少证据时退出 `1`，必须先 `schedule change` 并由引擎执行完成。

### `check-granularity`

```bash
python3 -m closed_loop control check-granularity \
  --draft knowledge/tasks/_draft/INST-DESIGN-20261213-001.yaml
```

只读。校验：每任务单服务、AC ≤ 3、预估 ≤ 4h、上下文预算、DoD/owner/估算、
依赖图无环、同服务串行。违反任一项退出 `1`，stdout/JSON 给出任务与字段。

### `materialize-tasks`

把草稿转正式任务文件（`materialize` 任务可调用，也可由 agent 直接写）。

```bash
python3 -m closed_loop control materialize-tasks \
  --draft knowledge/tasks/_draft/INST-DESIGN-20261213-001.yaml \
  --requirement REQ-20261213-001 --instance INST-DESIGN-20261213-001
```

写：`knowledge/tasks/{TASK}.yaml`、`tasks/index.yaml`、
`knowledge/tasks.yaml`（兼容聚合视图）、`knowledge/pipeline/dispatch-manifest.yaml`、
`traceability.yaml`。幂等键：`requirement_id:service_id:slug`。

### `check-coverage`

```bash
python3 -m closed_loop control check-coverage --requirement REQ-20261213-001
```

只读。输出每条 AC 的 active 用例、缺口、分层义务；不要求 100% 才算命令
成功——缺口以 JSON 返回，由 G3 判定。

### `check-preconditions`

各阶段入口的检查节点调用；读取 active 上下文，校验任务/需求/CHG 前置条件。

```bash
python3 -m closed_loop control check-preconditions --stage dev \
  --context knowledge/pipeline/active/dev.json
```

只读。失败退出 `1`，返回 blockers[]。

### `check-release-readiness`

T5 `preflight-check` 调用；有阻塞即失败。

```bash
python3 -m closed_loop control check-release-readiness \
  --context knowledge/pipeline/active/release.json
```

只读。失败退出 `1`，返回 readiness/blockers。

### `check-change-apply`

T6 `apply-check` 调用；校验 dispositions 是否全部落盘。

```bash
python3 -m closed_loop control check-change-apply \
  --context knowledge/pipeline/active/change.json
```

只读。失败退出 `1`，返回 pending[]。

### `gate`

```bash
python3 -m closed_loop control gate --gate G3 --only coverage \
  --context knowledge/pipeline/active/verify.json
```

只读校验 + 写 gate 结果文件。带 `--only` 时写
`runs/{INST}.{GATE}.{class}.gate.yaml`（各检查类互不覆盖，避免后一个 PASS
盖掉前一个 FAIL）；不带 `--only` 时跑完整门禁并写 `runs/{INST}.gate.yaml`。
G1–G5/CHANGE 的检查项来自 `policy.yaml`；`--only` 把门禁拆成可分别映射退回
目标的检查类
（G1: design/tasks；G2: quality/trace；G3: coverage/failures/freshness；
G4: detected/guard/closure；G5: readiness/approval/artifacts；CHANGE: closure）。
退出 `0` = PASS，`1` = FAIL（附 failures[]）。

### `check-review`

```bash
python3 -m closed_loop control check-review --run INST-DEV-20261213-001
```

只读。读取 `review/*.yaml`，校验 P0/P1/P2 是否清零、finding 是否有证据。
失败退出 `1`。

### `check-ut` / `check-api` / `check-ui`

```bash
python3 -m closed_loop control check-ut --run INST-DEV-20261213-001
```

只读。校验测试命令退出码、结果文件、`last_run` 回写、按需测试是否执行或
有理由跳过。

### `check-reproduce` / `check-guard` / `check-regression`

```bash
python3 -m closed_loop control check-guard --issue ISS-20261213-001 \
  --instance INST-FIX-20261213-001
```

只读。校验复现证据、守卫 `fails_before`/`passes_after`、回归结果；失败退出
`1`。

### `apply-change`

应用一个已批准的 `CHG`：升 revision、更新 AC revision、写 change log、
执行 dispositions、创建 successor 任务。

```bash
python3 -m closed_loop control apply-change --change CHG-20261213-001 \
  --instance INST-CHANGE-20261213-001 --dry-run
```

写：`changes/{CHG}.yaml`、`requirement.yaml`、`requirement.md`（追加
Change Log）、`tasks/*.yaml`、`tasks/index.yaml`。幂等键：
`(change_id, entity_type, entity_id, sequence)`；重复执行返回 `already
applied`。`--dry-run` 只打印计划，不写文件。

### `verify-change`

T6 `verify` 在受影响阶段全部通过后调用；写 `CHG.status=verified`、
`verified_at`，并清 `requirement.change_open`。不要手工改这两个字段。

```bash
python3 -m closed_loop control verify-change --change CHG-20261213-001 \
  --instance INST-CHANGE-20261213-001 --json
```

要求：`CHG` 为 `applied/applying`、所有 disposition 为 `done`、需求 revision
不小于 `revision_after`。重复执行幂等。`--dry-run` 只校验不写。

### `dispatch`（运行态）

按任务文件重建 `tasks/index.yaml`，再按服务队列（`service_order` 优先，
`priority` 仅作同序 tie-break）输出“下一个该启动什么”。同一服务只返回
队首；已完成/取消/被替代的任务不阻塞队列。

```bash
python3 -m closed_loop_runtime dispatch --requirement REQ-20261213-001 --json
```

默认写 `tasks/index.yaml`，输出
`{ready: [{task_id, service_id}], blocked_by: {...}, service_queues: {...}, locks: {...}}`。
加 `--apply` 时把 ready 任务从 proposed 置为 ready 并重建 index；不启动 run，
启动由调度器执行。

### `preflight-release`

T5 的四张清单。

```bash
python3 -m closed_loop control preflight-release \
  --requirements REQ-20261213-001 --release REL-20261213-001 --json
```

只读，输出 `readiness` 与 `blockers`。写发布草稿由模板任务完成。

### `calibrate`

按 `policy.yaml` 的窗口和分组计算估算倍率。

```bash
python3 -m closed_loop control calibrate --output knowledge/reports/estimation.md
```

只读 + 写报告；不改历史估算值。

## 与 `closed_loop trace` / `closed_loop issue` 的边界

- `closed_loop trace` 继续负责用例校验、覆盖派生、结果采集、追溯门禁；
- `closed_loop issue` 继续负责缺陷状态机、守卫绑定、闭合；
- `closed_loop control` 只做跨实体编排：ID、运行注册、服务队列、变更闭包、G1/G5
  汇总、估算校准。

`closed_loop control` 调用前两者，不复制它们的计算。
