# sw-controller 五段式流水线设计

版本：0.1（P0–P7 框架与分发实现完成；DSH 宿主 bridge 按协议接入）
目标执行引擎：引擎无关 Flow DSL；本地执行器与 DSH SOP 适配器共享同一份流程/契约/绑定
控制面：`knowledge/` 下的 YAML 文件；校验/门禁在 `closed_loop`，调度与执行在 `closed_loop_runtime`
执行面：绑定到能力契约的 skill / 脚本 / 模型 / 人工适配器
状态：流程、门禁、锁、调度、变更重跑已实现；内核/运行态已拆分，内核 wheel、runtime wheel 与可选能力适配器分开安装

> 实现入口：[`kernel/closed_loop`](../kernel/closed_loop)、[`runtime/closed_loop_runtime`](../runtime/closed_loop_runtime)、[`pipeline/flows`](flows/)、
> [`pipeline/adapters/dsh.py`](adapters/dsh.py)。P4 的运行语义见
> [框架设计第 11 节](../../docs/closed-loop-framework.md#11-运行模型)。

---

## 0. 结论先行

1. **一个 sw-controller 拆成五条阶段模板 + 一条变更旁路，而不是一条大流水线。**
   设计、开发、集成测试、Issue 修复、版本发布各自是独立的 DSH pipeline
   模板；需求变更由独立的 `sw-change` 模板处理。每条模板有自己的版本、
   实例和门禁，任何一段失败只重跑该段。
2. **双实例 ID。**
   每段运行分配一个可读的逻辑实例 ID（`INST-<STAGE>-<YYYYMMDD>-<NNN>`），
   同时把 DSH 引擎生成的 `run_id` 记进注册表。所有产物同时携带两者，既方便
   人读，也能直接回到引擎里查会话。
3. **控制面是 YAML，执行面是 skill。**
   需求、任务、用例、Issue、变更、运行、发布七类实体全部结构化落盘；
   模板只负责在正确的时机调用正确的 skill，并把证据写回实体。
4. **“已完成不动”靠冻结 + 后继任务实现，不靠改历史。**
   已 `done` 的任务永远不改写；需求变化时新建 `supersedes` 任务承接增量。
   运行中任务在安全边界暂停后失效重建；未开始任务原地刷新。
5. **服务内串行，跨服务并行。**
   同一个服务同一时刻只允许一个写实例（dev/fix/change）在跑；跨服务只有在没有
   `CONTRACT`/`API`/`DATA` 依赖时才并行。契约任务永远先于消费方。
6. **需求不清楚不是异常，是一等流程。**
   开发或测试中一旦发现需求缺口，立即停线、开 `CHG-*`、人工裁决、
   升需求 revision、做影响闭包、按矩阵处置任务和用例，然后恢复队列。

---

## 1. 目标与非目标

### 1.1 目标

- 把“需求 → 设计 → 任务 → 代码 → 用例 → Issue → 发布”做成一条可追溯、
  可局部重跑、可事后校准的闭环。
- 每个阶段的输入、输出、门禁、失败去向都在模板里写死，不依赖对话记忆。
- 需求或设计的每一次变化都能回答四个问题：
  1. 改了哪些 AC？
  2. 哪些任务已完成、哪些在跑、哪些还没开始？
  3. 哪些用例失效、哪些 Issue 受影响？
  4. 从哪一段开始重跑，历史证据是否仍然有效？
- 所有实体都有创建人、责任人、执行人、状态和工时估算，发布后能校准。

### 1.2 非目标

- 不做通用项目管理或工时考核系统。`workload` 只服务于估算校准。
- 不做自动合并冲突解决。同一服务的串行约束就是为了避免冲突。
- 不追求“一条模板跑完全部阶段”。五段之间的衔接由调度器负责，模板保持
  单一职责。
- 不改变现有 `closed_loop trace` / `closed_loop issue` 的核心契约；本设计只做**向后兼容的
  字段扩展**（`ownership`、`workload`、`links`、`revision`、`instance_ids`）。

---

## 2. 总体架构

```text
┌───────────────────────────── 调度器（root controller / scheduler）─────────────────────────────┐
│  生成 INST-*，启动 DSH run，轮询状态，维护服务队列和锁，执行变更处置，汇总门禁              │
└───────────────┬──────────────────────────────┬──────────────────────────────┬────────────────┘
                │                              │                              │
        ┌───────▼────────┐            ┌────────▼────────┐            ┌────────▼────────┐
        │ T1 设计模板     │            │ T2 开发模板 × N  │            │ T3 集成测试模板  │
        │ sw-design      │            │ sw-develop      │            │ sw-verify       │
        └───────┬────────┘            └────────┬────────┘            └────────┬────────┘
                │ 产出 tasks/*.yaml            │ commit + cases               │ issue / change
                │                              │                              │
                │                     ┌────────▼────────┐            ┌────────▼────────┐
                │                     │ T4 Issue 修复    │            │ T5 版本发布      │
                │                     │ sw-fix          │            │ sw-release      │
                │                     └─────────────────┘            └─────────────────┘
                │
        ┌───────▼──────────────────────────── 控制面（git 跟踪）───────────────────────────────┐
        │  requirements/{REQ}/requirement.yaml + requirement.md + design/ + e2e-cases.yaml     │
        │  tasks/{TASK}.yaml + tasks/index.yaml        test-cases/{TC}.yaml                     │
        │  issues/{ISS}/issue.yaml                     changes/{CHG}.yaml                        │
        │  knowledge/pipeline/runs/{INST}.yaml         releases/{REL}.yaml                       │
        │  requirements-tracker.yaml（阶段摘要，派生）  traceability.yaml（覆盖矩阵，派生）        │
        └───────────────────────────────────────────────────────────────────────────────────────┘
```

> 需求变更由 T6 `sw-change` 旁路处理：T1–T4 只登记 `CHG`，T6 负责批准、
> 应用和验证；图中不重复展开。

三层职责：

| 层 | 载体 | 职责 | 谁写 |
|---|---|---|---|
| 控制面 | `knowledge/**/*.yaml` | 实体、状态、关系、revision、证据索引 | 模板任务 + 调度器 |
| 执行面 | DSH pipeline run + skill | 真正做设计/编码/测试/修复/发布 | 每次 run 的独立会话 |
| 证据面 | `evidence/`、JUnit、Newman、截图、commit | 门禁只认新鲜证据 | 执行者写，门禁读 |

**权威源与派生物分离**：`index.yaml`、`traceability.yaml`、`requirements-tracker.yaml`
全部由脚本重建，手改无效。实体文件一实体一文件，避免并行 worktree 在共享
注册表上冲突。

---

## 3. 身份与编号

### 3.1 ID 规则

| 实体 | 格式 | 示例 | 说明 |
|---|---|---|---|
| 需求 | `REQ-YYYYMMDD-NNN` | `REQ-20261213-001` | UTC 日期，当天递增；一个可独立验收的业务目标 |
| 验收标准 | `AC-N` | `AC-3` | 需求内稳定编号；删除后编号不复用 |
| 任务 | `TASK-{REQ}-{NNN}` | `TASK-REQ-20261213-001-003` | 只属于一个需求、一个服务 |
| 用例 | `TC-{REQ}-{L1\|L2\|L3}-{NNN}` | `TC-REQ-20261213-001-L2-006` | 沿用现有契约，ID 不可变 |
| Issue | `ISS-YYYYMMDD-NNN` | `ISS-20261213-004` | 沿用现有契约 |
| 变更 | `CHG-YYYYMMDD-NNN` | `CHG-20261213-002` | 一次需求/设计变更请求 |
| 运行实例 | `INST-{STAGE}-{YYYYMMDD}-{NNN}` | `INST-DEV-20261213-007` | 逻辑实例 ID，由调度器分配 |
| 引擎运行 | `run-*`（DSH 生成） | `run-7f3a...` | 只存进注册表，不进入业务 ID |
| 发布 | `REL-YYYYMMDD-NNN` | `REL-20261213-001` | 一次版本发布 |
| 服务 | `SVC-*` / registry 中的 `service_id` | `order-service` | 以 `service-registry.yaml` 为准 |

### 3.2 双实例 ID

DSH pipeline 的 `run_id` 由引擎生成，任务会话拿不到稳定的业务语义；而业务
侧需要一个能写进 commit、用例结果和 Issue 的可读 ID。因此：

```yaml
instance_id: INST-DEV-20261213-007     # 调度器生成，作为 sop_run 的 params 传入
engine_run_id: run-7f3a91c2            # sop_run start 返回后写入注册表
```

- `instance_id` 是**产物上的主键**：commit trailer、`last_run.instance_id`、
  `issue.instance_ids[]`、`run.yaml` 全部用它。
- `engine_run_id` 只出现在 `knowledge/pipeline/runs/{instance_id}.yaml`，用于回查 DSH
  会话和轮询状态。
- 一个阶段运行结束后，注册表记录 `status`、`gate_results`、`outputs`，不再
  改写；需要重跑时创建 successor 实例。

### 3.3 关系图

```text
REQ 1 ─── N AC
 │           │
 │           └── N ──── TC ──── N ──── ISS
 │                        │              │
 ├── 1 ─── N TASK ────────┘              │
 │            │ 1                       │
 │            └── N COMMIT              │
 │            │                         │
 │            └── N INST（每次执行）      │
 │                                      │
 ├── 1 ─── N CHG ───────────────────────┘
 └── 1 ─── N REL（通过 TASK/TC/ISS 聚合）
```

强制约束：

- 一个 `TASK` 必须且只能属于一个 `REQ`、一个 `service_id`。
- 一个 `TC` 至少关联一个 `AC`；L1/L2 归属一个服务，L3 归属前端或编排服务。
- 一个 `ISS` 必须关联一个 `REQ`；`ac_ids` 为空时必须显式记录“AC 缺失”
  并先开 `CHG` 补需求，不能直接修。
- 一次 `INST` 必须关联一个模板版本、一个阶段、一个 `REQ`；开发实例还必须
  关联一个 `TASK`。
- 一个 `REL` 关联一组 `REQ`，并通过它们聚合任务、用例、Issue 的门禁结果。

### 3.4 外键与回写责任

| 关系 | 字段 | 谁写 | 何时 |
|---|---|---|---|
| REQ → AC | `requirement.acs[]` | clarify / CHG | 需求澄清、变更 |
| AC → TC | `case.ac_ids[]` | design / plan-cases | 设计、用例生成 |
| REQ → TASK | `task.requirement_id` | materialize | 任务创建 |
| TASK → 依赖 | `task.depends_on[]` | decompose | 任务拆分 |
| TASK → COMMIT | `task.commits[]` | commit | 提交后 |
| TASK → INST | `task.instance_ids[]`、`run.task_id` | load / close-run | 每次开发运行 |
| TC → INST | `case.last_run.instance_id` | ut/api/ui/collect | 每次执行 |
| TC → ISS | `case.trace.issue_ids[]`、`issue.detected_by.case_id` | triage | 失败分类 |
| ISS → 守卫 | `issue.guards[]`、`case.guards[]` | guard | 守卫绑定 |
| ISS → 修复任务 | `issue.fix.task_id` | fix / 变更 | 修复完成 |
| CHG → 所有实体 | `change.dispositions[]`、各实体 `change_id` | apply-change | 变更应用 |
| REQ → REL | `release.requirement_ids[]` | preflight | 发布检查 |

回写原则：关系只由产生事实的那一步写；下游只读，不“顺手补”。每个关系都必须
能双向回查——例如 `issue.detected_by.case_id` 与 `case.trace.issue_ids[]`
同时存在，任何一侧缺失都算追溯缺口。

代码不单独做 YAML 实体：一个 commit 通过 `task.commits[]` 和 commit trailer
（`Req:`/`Task:`/`Instance:`/`AC:`）归属任务，任务再归属需求。因此
`REQ → TASK → COMMIT` 就是需求到代码的链路；查代码影响面时先查任务，再查
commit 和用例绑定。

---

## 4. 数据契约与目录布局

```text
{project-root}/
├── pipeline/                         # 控制面定义与策略（项目级）
│   ├── policy.yaml                   # 粒度/并发/门禁/版本规则
│   ├── capabilities.yaml             # 能力契约
│   ├── bindings.yaml                 # 能力实现绑定
│   ├── contracts/                    # 七类实体 schema
│   ├── flows/                        # 引擎无关流程定义
│   └── adapters/                     # 引擎适配器（DSH 编译）
└── knowledge/                        # 实体与运行状态
    ├── requirements/
    │   └── REQ-20261213-001/
    │       ├── requirement.yaml      # 权威元数据 + AC 表
    │       ├── requirement.md        # 人读规格
    │       ├── design/               # 设计包
    │       ├── e2e-cases.yaml        # L3 用例
    │       └── traceability.yaml     # 派生
    ├── tasks/
    │   ├── TASK-REQ-20261213-001-001.yaml
    │   ├── TASK-REQ-20261213-001-002.yaml
    │   └── index.yaml                # 派生：任务图、服务队列
    ├── tasks.yaml                    # 派生聚合视图（兼容 sw-plan-executor）
    ├── test-cases/
    │   ├── TC-REQ-20261213-001-L1-001.yaml
    │   ├── TC-REQ-20261213-001-L2-001.yaml
    │   └── index.yaml                # 派生
    ├── issues/
    │   └── ISS-20261213-004/
    │       ├── issue.yaml
    │       ├── issue.md              # 派生
    │       ├── session-context.md
    │       ├── events.jsonl
    │       └── evidence/
    ├── changes/
    │   └── CHG-20261213-002.yaml
    ├── pipeline/
    │   ├── runs/
    │   │   └── INST-DEV-20261213-007.yaml
    │   ├── active/                   # gate 读取的当前阶段上下文
    │   │   └── dev.json
    │   ├── dispatch-manifest.yaml    # 派生
    │   └── locks.yaml                # 派生：服务队列与占用
    ├── sw-controller/
    │   └── worktree-registry.yaml
    ├── releases/
    │   └── REL-20261213-001.yaml
    └── requirements-tracker.yaml     # 派生：阶段摘要
```

写入规则：

| 规则 | 原因 |
|---|---|
| 一实体一文件 | 并行任务不争同一文件；冲突面最小 |
| `revision` 乐观锁 | 更新时校验期望 revision，冲突则重新读取 |
| 派生文件不手改 | `index.yaml` / `traceability.yaml` / `tracker` 由脚本重建 |
| 状态迁移只由脚本或模板任务执行 | 每次迁移写 `events.jsonl` 或任务历史 |
| 证据路径必须是相对项目根的真实文件 | 门禁检查文件存在与时间戳 |
| `tasks.yaml` 是派生聚合 | 权威源是 `tasks/{TASK}.yaml`；聚合只为兼容旧执行器 |

契约文件见 [`contracts/`](contracts/)，六条流程定义见 [`flows/`](flows/)，
控制面命令契约见 [`commands.md`](commands.md)，完整走查见
[`examples/README.md`](examples/README.md)。想从零定义自己的业务场景
（自定义能力、流程、物料、规则，而不是使用本内置流水线），见
[`../examples/README.md`](../examples/README.md)。

---

## 5. 状态机

### 5.1 需求（Requirement）

```text
draft → clarifying → designed → decomposing → in_dev → in_test → release_ready → released
  │         │            │            │           │         │            │
  └─────────┴────────────┴────────────┴───────────┴─────────┴────────────┴──→ blocked
                                                                              │
                                                                              └→ cancelled
```

| 状态 | 含义 | 进入条件 | 退出 |
|---|---|---|---|
| `draft` | 已登记，未澄清 | 人/agent 创建 | 开始澄清 |
| `clarifying` | 澄清对话中 | 有未决问题 | 问题清单清零或人工接受风险 |
| `designed` | 设计包完成，待 G1 | `design` 任务完成 | `materialize` 开始 |
| `decomposing` | 正在拆任务/落任务 | `sw-task-decomposer` 启动 | `tasks/index.yaml` 通过校验 |
| `in_dev` | 至少一个开发任务在跑 | 首个 T2 实例启动 | 全部任务 `done` |
| `in_test` | 集成测试进行中 | T3 实例启动 | G3 PASS |
| `release_ready` | 可以发布 | G3 PASS 且无未决 CHG | 发布完成 |
| `released` | 已发布 | tag/push 完成 | 终态 |
| `blocked` | 硬阻塞 | P0/P1 未闭合、缺关键输入、人工停止 | 阻塞解除后回到原状态 |
| `cancelled` | 不再做 | 人工决定 | 终态 |

覆盖字段：`change_open: true|false`、`revision: N`。`change_open` 不改变主状态，
但阻止 `→ release_ready`；范围性的需求变更用它标记，不要把所有在跑的运行都
置为 `blocked`。

### 5.2 任务（Task）

任务有两条正交的轴，避免把“状态”和“是否还作数”混在一起：

```text
执行状态：proposed → ready → running → review → done
                         │         │
                         │         ├→ paused → ready（恢复）
                         │         └→ failed → ready（重试）
                         └→ cancelled / superseded

有效性：  valid → stale → invalidated
```

| 状态 | 含义 | 谁可进入 |
|---|---|---|
| `proposed` | 已生成，未排期 | 设计模板 `materialize` |
| `ready` | 依赖满足，可派发 | 调度器 |
| `running` | 有活跃 T2 实例 | 调度器启动时 |
| `review` | 实现完成，审查已汇总 | `review-gate` 之后 |
| `paused` | 因变更、缺上下文或人工暂停 | 模板任务或调度器 |
| `done` | G2 通过，commit 已落 | T2 `finalize` |
| `failed` | 重试耗尽或不可恢复 | T2 `implement` / 调度器 |
| `cancelled` | 不再需要 | 变更处置或人工 |
| `superseded` | 被新任务替代 | 变更处置 |

有效性：

- `valid`：与当前需求/设计 revision 一致。
- `stale`：上游 revision 变了，尚未分析；禁止继续执行。
- `invalidated`：已确认输出不再成立；必须由 successor 任务重做，旧产物保留。

`freeze` 是变更处置动作，不是任务状态：冻结后任务保持 `done`，commit、证据和
用例结果只读，不再被改写；需要承接增量时新建 successor 任务。

### 5.3 用例（TestCase）

沿用 `sw-traceability` 契约，新增 `revision`、`stale` 状态和 `instance_id`。
**状态只表示生命周期，不表示最近一次结果**：

```text
draft → active → quarantined（有理由，需人工批准）
           ├→ stale（AC revision 变化，结果不再权威）
           ├→ retired / superseded / obsolete
           └→ active（refresh 后 revision+1）
```

`last_run.result`（`pass|fail|skipped|not_run|partial`）单独表达执行结果；
`active` + `last_run.result=pass` + `ac_revision` 匹配，才算“新鲜通过”。
`last_run` 必须带 `at`、`evidence`、`run_id`、`instance_id`、`commit`、
`ac_revision`。

### 5.4 Issue

沿用现有状态机，不新增状态：

```text
reported → triaged → rca_confirmed → fix_verified → guard_bound → closed
   ├→ duplicate
   └→ deferred / wontfix（人工签字）
```

本设计只增加 `ownership`、`workload`、`instance_ids[]`、`fix.task_id`、
`links.change_id` 字段。Issue 的 `fix` 必须由一个 T4 实例产生，`commit` 必须
能在仓库里找到。

### 5.5 变更（ChangeRequest）

```text
proposed → approved → applying → applied → verified
    │          │           │
    │          └→ rejected └→ failed → applying（重试）
    └→ withdrawn
```

| 状态 | 含义 | 门禁 |
|---|---|---|
| `proposed` | 已记录，待裁决 | 必须有证据、影响初判、提出人 |
| `approved` | 人工批准 | `approval.by` + `approval.at` |
| `applying` | 正在执行处置 | 至少一个 disposition 已开始 |
| `applied` | 所有 disposition 完成 | 无 `pending` 处置 |
| `verified` | 重跑后门禁通过 | 关联实例 G1/G2/G3 重新 PASS |
| `rejected` | 不采纳 | 理由 + 批准人 |
| `withdrawn` | 提出方撤回 | 理由 |

### 5.6 运行实例（Run）

```text
queued → running → succeeded
           ├→ paused → running
           ├→ failed
           ├→ aborted
           └→ superseded
```

DSH pipeline 本身不提供 `queued/paused`，这两个状态由调度器在注册表里维护；
引擎状态只作为 `engine_status` 记录，避免把调度语义硬塞给引擎。

---

## 6. 五段模板与变更旁路

### 6.0 共同约定

- **参数**：每条模板都必须接收 `instance_id`；其余参数见各模板。
- **输出**：每个工作节点写一个结构化 YAML 结果（`status`、`artifacts`、
  `evidence`、`next`），不能只返回自然语言；纯 `checks` 门禁节点不产出文件，
  只给判定。
- **自包含**：DSH 的任务在新会话中执行，`do` 必须包含它需要的全部路径、
  规则和禁止事项；不能依赖上一段对话的隐含上下文。
- **门禁**：优先用 `checks`（脚本或模型）而不是“任务自己说通过了”。
- **人工门**：需求签字、变更批准、发布/推送必须 `human: true`；Issue 的
  `deferred/wontfix` 由 `closed_loop issue` 的 approval 字段处理，不在模板里开门。
- **重试**：只对幂等任务开启；重试是新会话，必须从 YAML 恢复状态。
- **失败语义**：`do` 任务一旦判定本步骤失败（缺上下文、冲突、测试失败、
  证据不足），必须写状态并以非零退出/抛错结束；正常返回文本会被 DSH 记为
  done，下游不会停。
- **禁止**：模板任务不得直接改写已完成实体的历史字段；不得删除失败用例；
  不得跳过门禁宣布完成。

### 6.1 T1 设计模板（`sw-design`）

**目的**：把一条需求变成“通过门禁的设计包 + 一组可独立执行的开发任务”。

**输入**：`requirement_id`、`instance_id`、可选的 `change_id`。

**DAG**：

| 任务 | 依赖 | 调用的 skill | 产物 | 失败去向 |
|---|---|---|---|---|
| `bind` | — | 无（本地校验） | `runs/{INST}.yaml`、`active/design.json`、需求/服务快照 | 写 blockers |
| `bind-check` | bind | 无（脚本检查节点） | 入口前置条件判定 | 回到 bind；2 次后停 |
| `clarify` | bind-check | `sw-requirements-clarifier`、`sw-value-judgment` | 澄清后 `requirement.md`、`requirement.yaml`、开放问题清单 | 人工门；问题未决则停 |
| `design` | clarify | `sw-feature-designer` / `sw-service-designer` / `sw-e2e-designer` | `design/` 设计包、ADR、L1/L2/L3 用例设计 | 回到 clarify |
| `decompose` | design | `sw-task-decomposer` | 任务清单、依赖图、服务内串行顺序 | 回到 design |
| `materialize` | decompose | 无（落盘 + 派生） | `tasks/*.yaml`、`tasks/index.yaml`、`traceability.yaml`、`dispatch-manifest.yaml` | 回到 decompose |
| `gate` | materialize, design, decompose | 无（脚本 + 模型检查节点） | `runs/{INST}.gate.yaml`、G1 结论 | 覆盖缺口回 design；任务缺口回 decompose |
| `finalize` | gate | 无 | tracker、`requirement.status=in_dev`、运行记录 | — |

**关键规则**：

1. `clarify` 的开放问题必须逐条落进 `requirement.yaml.open_questions[]`；
   有 `blocking: true` 的问题时，模板在人工门停下，不允许“先做着看”。
2. `design` 按服务拓扑路由：单服务直接 `sw-service-designer`；跨服务先
   `sw-feature-designer`，再并行每服务设计，最后 `sw-e2e-designer`。
3. `decompose` 必须套用第 7 节的粒度策略；每个任务只能有一个 `service_id`。
4. `materialize` 是“创建多个任务”的落点：写任务文件、建索引、派生
   `traceability.yaml`、生成 `dispatch-manifest.yaml`（按服务分组的就绪队列）。
5. `gate` 检查 G1（见第 9 节），失败时把具体缺口写回 `gate.yaml` 并退回
   `decompose`，最多 2 次；仍失败则人工介入。
6. 带 `change_id` 时走变更分支：只处理 `affected` 闭包；`clarify` 只回答
   CHG 的 questions；`design` 只增量更新受影响文档；`decompose` 只为受影响
   实体生成 successor；未受影响的已完成任务不改。

**不做什么**：不写业务代码、不启动开发实例。开发实例由调度器根据
`dispatch-manifest.yaml` 启动。

### 6.2 T2 开发模板（`sw-develop`）

**目的**：执行一个任务，产出可审查的 commit、可追溯的用例结果和 G2 证据。

**输入**：`task_id`、`instance_id`、可选的 `change_id`。

**DAG**：

| 任务 | 依赖 | 调用的 skill | 产物 | 失败去向 |
|---|---|---|---|---|
| `load` | — | 无 | 任务快照、需求/设计引用、用例绑定、`active/dev.json`、服务锁 | 写 blockers |
| `load-check` | load | 无（脚本检查节点） | 可执行性判定 | 回到 load；2 次后停 |
| `context` | load-check | `sw-codebase-explorer` | 目标文件清单、调用链、复用点、上下文预算 | 回到 load 补上下文 |
| `plan-tests` | context | 无（按需判定） | `test-plan.yaml`（UT/API/UI 哪些做、为什么） | 默认 UT 必做 |
| `implement` | plan-tests | `sw-tdd-agent` | 代码 + UT + RED/GREEN 证据 + 新用例分片 | 修复循环，3 次后升级 |
| `lint` | implement | `sw-lint-checker` | lint/format 证据 | 回到 implement |
| `review-*` | lint | `sw-reviewer-logic`、`sw-reviewer-security`、`sw-reviewer-performance`、`sw-reviewer-context`（并行） | 四份审查报告、P0–P3 清单 | 有 P0/P1 回 implement |
| `review-gate` | review-* | 无（汇总） | `review/summary.yaml`、任务 `review` 状态 | P0/P1/P2 回 implement |
| `ut` | review-gate | 本地测试命令 | JUnit/日志 + `last_run` 回写 | 回到 implement |
| `api` | ut | `sw-integration-tester`（Newman） | Newman 报告 + `last_run` | 按需；失败回 implement |
| `ui` | api | `sw-browser-tester`（Kimi WebBridge） | 截图/轨迹 + `last_run` | 按需；失败回 implement |
| `commit` | ui | `sw-finishing-branch` | commit（带 `Req:`/`Task:`/`Instance:` trailer） | 失败回 ut |
| `gate` | implement, review-gate, ut, api, ui, commit | 无（脚本 + 模型检查节点） | `runs/{INST}.gate.yaml`、G2 结论 | 质量回 implement；追溯回 commit |
| `finalize` | gate | 无 | 任务 `done`、工时、服务锁释放、trace 更新 | — |

**关键规则**：

1. `load` 必须验证：任务 `ready`、服务锁空闲、需求 revision 与任务一致；
   否则写入 blockers，由 `load-check` 阻止，不得“先写再说”。
2. `plan-tests` 决定 API/UI 是否执行：
   - UT 永远必做；
   - 任务改了 HTTP 契约/校验/鉴权 → API 必做；
   - 任务改了用户旅程/页面状态 → UI 必做；
   - 否则写 `skipped` + 理由，`gate` 接受带理由的跳过。
3. `implement` 遵守 TDD 铁律：没有失败的测试不写生产代码；新增测试必须登记
   `TC-*` 并绑定 AC。
4. `commit` 的 trailer 是代码与需求/任务的硬链接，`gate` 会校验：
   ```text
   Req: REQ-20261213-001
   Task: TASK-REQ-20261213-001-003
   Instance: INST-DEV-20261213-007
   AC: AC-2
   ```
5. `commit` 完成后把相关 TC 的 `last_run.commit` 更新为新 sha；测试是在同一
   工作树执行的，证据仍有效；提交前后有任何代码改动就必须重跑。
6. `gate` 检查 G2；P0/P1、UT 失败、用例未登记、证据缺失任一存在都不得 `done`。

发现需求缺口时：任务转 `paused`，写 `CHG-*` 草稿，并让当前任务以非零退出结束
（DSH 的普通 `do` 任务正常返回文本会被记为 done，不能靠“返回 BLOCKED”停线）。
调度器轮询到失败后启动 T6。模板本身不批准、不应用变更。

**不做什么**：不拆新任务、不改需求、不关闭 Issue。

### 6.3 T3 集成测试模板（`sw-verify`）

**目的**：基于需求关联的用例生成/刷新集成用例，执行并记录结果；失败要
么变成 Issue，要么变成需求变更。

**输入**：`requirement_id`、`instance_id`、可选的 `change_id`、可选
`case_ids`（局部回归）。

**DAG**：

| 任务 | 依赖 | 调用的 skill | 产物 | 失败去向 |
|---|---|---|---|---|
| `load` | — | 无 | 需求、任务完成状态、用例清单、`active/verify.json` | 写 blockers |
| `load-check` | load | 无（脚本检查节点） | 验证入口判定 | 回到 load；2 次后停 |
| `integrate` | load-check | `sw-finishing-branch`（合并纪律） | 各仓库集成分支 + `integration_commit`（含 Issue fix commit） | 冲突 → 冲突修复任务/人工 |
| `prepare-env` | integrate | `sw-deployer --target test` | 环境健康报告 | 环境问题记 Issue（`none` 层） |
| `plan-cases` | prepare-env | `sw-e2e-designer`、`sw-traceability` | 新增/刷新用例、覆盖缺口清单 | 缺口 → `CHG` |
| `api` | plan-cases | `sw-integration-tester` | Newman 报告、逐用例结果 | 失败进 triage |
| `ui` | plan-cases | `sw-browser-tester` | 浏览器证据、逐用例结果 | 失败进 triage |
| `collect` | api, ui | `sw-traceability` (`closed_loop trace collect`) | `traceability.yaml`、失败候选清单 | 失败进 triage |
| `triage` | collect | `sw-issue-manager`、`sw-systematic-debugging` | Issue 或 `CHG`、分类结论 | 未分类失败则 gate 失败 |
| `gate` | plan-cases, api, ui, collect, triage | 无（脚本 + 模型检查节点） | `runs/{INST}.gate.yaml`、G3 结论 | 覆盖回 plan-cases；分类回 triage；新鲜度回 collect |
| `finalize` | gate | 无 | tracker、失败单回链、`release_ready`（无未决 CHG） | — |

**关键规则**：

1. `integrate` 先把所有任务 commit 合入每个服务的集成分支；冲突不自动做
   语义解决，必须记录双方 commit 并转冲突修复任务或人工。
2. `plan-cases` 只生成/刷新与当前需求 revision 相关的用例；未受影响的用例
   保留原结果，不重复执行。
3. 失败分类只有四种，必须选一个：
   - `product_defect` → 开 `ISS-*`；
   - `case_defect` → 修用例并重跑，同时必须开一条 P3 Issue 记录，
     不能静默把红改绿；
   - `environment` → 开 `ISS-*`（`escaped_from: none`）或重试；
   - `requirement_gap` → 开 `CHG-*`（proposed），不修代码；调度器随后启动 T6。
4. `collect` 必须用 `closed_loop trace collect` 从 JUnit/Newman/浏览器结果导入，
   不允许手工写 `pass`。
5. `gate` 检查 G3：每条 AC 至少一个 active 用例；所有 active 用例有新鲜
   结果；失败已全部转为 Issue 或 `CHG`；无 `stale` 用例未处理。

**不做什么**：不修业务代码。产品缺陷交给 T4，需求缺口交给 T6 变更模板。

### 6.4 T4 Issue 修复模板（`sw-fix`）

**目的**：把一个 Issue 修到失败用例通过，并留下能证明“修前红、修后绿”的
守卫用例。

**输入**：`issue_id`、`instance_id`。

**DAG**：

| 任务 | 依赖 | 调用的 skill | 产物 | 失败去向 |
|---|---|---|---|---|
| `load` | — | 无 | `session-context.md`、Issue 快照、`active/fix.json` | 写 blockers |
| `load-check` | load | 无（脚本检查节点） | 修复入口判定（AC/用例/锁） | 回到 load；2 次后停 |
| `reproduce` | load-check | `sw-systematic-debugging` | 确定性复现命令 + 失败日志 | 写 blockers 并非零退出 |
| `rca` | reproduce | `sw-systematic-debugging` | 根因、影响面、修复方案 | 3 次仍无根因 → `sw-strategic-advisor` |
| `fix` | rca | `sw-tdd-agent` | 修复 commit + 回归证据 | 修复循环，3 次后升级 |
| `fix-check` | reproduce, rca, fix | 无（模型检查节点） | 根因/最小修复/范围复核 | 回到 rca / fix |
| `verify-detected` | fix-check | 本地测试/浏览器命令 | 检出用例由 fail 转 pass + `last_run` | 仍失败回 fix |
| `guard` | verify-detected | `sw-issue-manager` (`guard_proof.py`) | `fails_before` / `passes_after` 证据、守卫用例 | 守卫不成立则回 fix |
| `regression` | guard | `sw-traceability` (`closed_loop trace select`) | 最小回归集结果 | 失败回 fix |
| `close` | regression | `sw-issue-manager`、`sw-knowledge-agent` | 关闭记录、知识条目、trace 更新 | 证据不全则回 guard |
| `gate` | verify-detected, guard, regression, close | 无（脚本 + 模型检查节点） | `runs/{INST}.gate.yaml`、G4 结论 | 检出回 verify-detected；守卫回 guard；闭合回 close |
| `finalize` | gate | 无 | Issue 修复回链、运行记录 | — |

**关键规则**：

1. `load` 只读 `session-context.md`，不复述聊天记录；缺关键证据写入
   blockers，由 `load-check` 阻止，不允许猜。
2. `verify-detected` 必须先让原始失败用例从 fail 转 pass；只修好别的用例不算。
3. `guard` 必须证明修前失败、修后通过；只“碰巧通过”的测试不算守卫。
4. 如果根因是需求缺口（`root_cause_class: requirement_gap`），不允许直接修；
   转 `CHG`，由 T6 批准/应用。
5. `close` 要求：检出用例已转绿、守卫用例 active 且同需求、证据文件存在、
   知识条目已写。
6. `gate` 检查 G4。

**不做什么**：不顺手重构无关代码；不修改 AC 去迎合 bug；不删除失败用例。

### 6.5 T5 版本发布模板（`sw-release`）

**目的**：在发布前做一次全局一致性检查，报告所有未完成、未解决、未通过
的项；全部通过后才允许加版本号并推送。

**输入**：`requirement_ids[]`、`instance_id`、`release_id`、可选 `version_bump`
（`major|minor|patch|auto`）、可选 `dry_run`。

**DAG**：

| 任务 | 依赖 | 调用的 skill | 产物 | 失败去向 |
|---|---|---|---|---|
| `preflight` | — | 无（脚本汇总） | `active/release.json`、发布草稿：任务/Issue/用例/变更四张清单 | 写 blockers |
| `report` | preflight | `sw-delivery-manager` | 阻塞报告（谁、什么、证据、建议动作） | 写 blockers，不退出 |
| `preflight-check` | preflight, report | 无（脚本 + 模型检查节点） | 就绪清单完整性判定 | 有阻塞回 report/preflight |
| `approve` | preflight-check | 无（人工门） | 发布批准记录 | 人工拒绝则停 |
| `bump` | approve | 无（按需） | 新版本号、版本文件、服务→版本映射 | 冲突则停 |
| `notes` | bump | `sw-delivery-manager` | Release Notes / changelog | 缺项则回 bump |
| `rollback-plan` | notes | 无 | `release.rollback.plan`、回滚步骤 | 不可执行则停 |
| `commit-release` | rollback-plan | 无（按仓库） | 每仓 release commit（带 Release trailer） | 失败则停 |
| `gate` | preflight, approve, bump, notes, rollback-plan, commit-release | 无（脚本 + 模型检查节点） | `runs/{INST}.gate.yaml`、G5 结论 | readiness→preflight；approval→approve；artifacts→commit-release |
| `push` | gate | `sw-finishing-branch`（人工门） | 每仓 tag、push、PR（按策略） | 失败则停 |
| `record` | push | `sw-traceability`、`sw-issue-manager` | `releases/{REL}.yaml`、tracker、指标 | dry_run 只记 planned |
| `finalize` | record | 无 | 发布摘要、运行记录 | — |

**关键规则**：

1. `preflight` 必须逐项列出：
   - 未 `done` 的开发任务；
   - 未闭合的 Issue（P0–P2 阻断，P3 只报告；`deferred` 且有审批的列
     waived，不阻断但仍展示）；
   - 没有新鲜通过结果的 active 用例；
   - 未 `verified` 的 `CHG`；
   - 与当前 revision 不一致的实体。
2. 有阻塞时 `report` 只报告、不修；`preflight-check` 阻止继续，不允许
   “先发再说”。`dry_run` 下永远不推送。
3. `bump` 在人工批准之后执行；`auto` 规则——breaking → major、feat → minor、
   只有 fix/docs → patch。多仓项目按服务记录版本映射。
4. `rollback-plan` 必须给出可执行步骤；`commit-release` 把版本文件、
   CHANGELOG、Notes 提交到各仓，tag 必须指向该 commit。
5. **G5 在 push 之前**：`gate` 检查就绪、批准、版本、Notes、回滚方案、发布
   提交；PASS 后才允许 `push`。`push` 仍有人工确认门。
6. `record` 在 push 之后写 `released`；`dry_run` 时只写 `planned`，不推进
   需求状态。

**不做什么**：不绕过失败用例发布；不把 P0/P1 标成 `deferred` 逃避门禁；
不在没有批准的情况下推送。

### 6.6 T6 变更模板（`sw-change`）

T1–T4 只负责**发现并登记** CHG；批准、应用、刷新任务/用例、验证受影响阶段
由 T6 负责。它是五段之外的旁路，不替代任何阶段。

**输入**：`change_id`、`instance_id`。

**DAG**：

| 任务 | 依赖 | 调用的 skill/工具 | 产物 | 失败去向 |
|---|---|---|---|---|
| `load` | — | 无 | CHG 快照、运行记录、`active/change.json` | 写 blockers |
| `load-check` | load | 无（脚本检查节点） | 变更入口判定 | 回到 load；2 次后停 |
| `assess` | load-check | `sw-change-propagator` | 影响闭包、`dispositions[]`、`rerun_stages[]` | 回到 load 补证据 |
| `approve` | assess | 无（人工门） | `approvals[]`、status=approved | 拒绝则停 |
| `apply` | approve | `closed_loop control apply-change` | revision、设计文档、任务/用例处置 | 回到 assess |
| `apply-check` | apply | 无（脚本检查节点） | 处置落盘校验 | 回到 apply |
| `refresh` | apply-check | 无 | `dispatch-manifest.yaml`、服务队列 | — |
| `verify` | refresh | `closed_loop control verify-change`（全部阶段通过后） | verified_at、`change_open=false` | `NEEDS_RERUN` 给调度器 |
| `gate` | apply, refresh, verify | 无（脚本 + 模型检查节点） | CHANGE 结论 | 回 apply / verify |
| `finalize` | gate | 无 | 运行记录、变更摘要 | — |

**关键规则**：

1. **探测与处置分离**：T3/T4 只把 CHG 写成 `proposed`；T6 才批准和应用。
2. **处置矩阵**：done 冻结；running 小改暂停后刷新恢复、大改 invalidate +
   successor；ready 刷新；case 按 AC revision 刷新，不删除。
3. **change_open**：apply 时置 true，verify 通过后清除；T5 只接受
   `CHG=verified` 且 `change_open=false`。
4. **幂等**：`apply` 以 `(change_id, entity_type, entity_id, sequence)` 去重，
   重复执行 no-op。
5. **验证**：`verify` 不复用旧 gate；受影响阶段必须由调度器启动新的
   T1/T2/T3 实例并产生新鲜证据。

### 6.7 模板之间的衔接

DSH pipeline 是静态 DAG，不能在一次 run 内部动态派生 N 个 run。因此模板
之间由一个薄调度器衔接：

```text
scheduler:
  1. start(T1, instance=INST-DESIGN-...)
  2. T1 succeeded → 读 dispatch-manifest.yaml
  3. 对每个 service queue：
       while queue 非空 and 该服务无 running:
         start(T2, task=队首, instance=INST-DEV-...)
  4. 所有任务 done → start(T3, instance=INST-VERIFY-...)
  5. T3 产生 Issue → start(T4, instance=INST-FIX-...)
     T3/T4 产生 CHG → start(T6, instance=INST-CHANGE-...)
  6. T6 applied → 按 rerun_stages 启动 T1 变更分支或新 T2/T3
  7. G3/G4 全绿 → start(T5, instance=INST-RELEASE-...)
```

调度器职责：

- 生成 `INST-*`，写 `knowledge/pipeline/runs/{INST}.yaml`；
- 维护服务锁与队列（`knowledge/pipeline/locks.yaml` 是派生视图）；
- 轮询 DSH run 状态，把结果写回任务/用例/Issue；
- 在 `do` 任务以 `NEEDS_CONTEXT`/`BLOCKED` 结束时 abort run，并按状态启动
  T6 或人工处理；
- 执行变更处置，保证幂等；
- 不替模板做业务判断。

调度器可以是一个 root agent（按上述规则决策）或一个 Python 脚本（推荐，
确定性更强）。两种方式共用同一份 YAML 契约。

---

## 7. 任务粒度控制

一个任务必须满足“单服务、可独立验收、上下文可控”。任一硬阈值超限就拆。

| 维度 | 阈值 | 超限动作 |
|---|---|---|
| 服务 | 1 个 | 按服务拆；跨服务契约单列契约任务 |
| 代码仓/可部署单元 | 1 个 | 拆 |
| AC 数 | ≤ 3 | 按行为拆 |
| 变更文件数 | ≤ 12 | 按模块拆 |
| 变更行数 | ≤ 400 | 按行为拆 |
| 预估工时 | ≤ 4h | 拆 |
| 上下文预算 | ≤ 60k tokens | 拆 |
| 主要测试层 | 1 层 | 分层拆（L1/L2/L3） |

拆分顺序：

```text
服务 → 契约 → 模块 → 行为 → 机械重构
```

规则：

1. **契约先行**：跨服务改动的第一个任务永远是契约任务（OpenAPI/事件 schema/
   数据迁移），消费方任务依赖它。
2. **服务内串行**：同一服务的多个任务按依赖链串行，不并行写同一个仓库。
   顺序通常是 schema → 领域逻辑 → API/BFF → UI。
3. **跨服务可选并行**：没有 `CONTRACT`/`API`/`DATA` 边时可以并行；有边时
   按边等待。
4. **一个任务一个 commit 系列**：任务结束时有且只有一个可审查的 commit 集合，
   带需求/任务/实例 trailer。
5. **拆不动就升设计**：如果单个 AC 在单服务内仍需 > 4h 或 > 12 个文件，
   说明设计粒度有问题，回 T1 的 `design`，不要在开发里硬拆。

`tasks/index.yaml` 会为每个服务生成串行队列：

```yaml
service_queues:
  order-service:
    - TASK-REQ-20261213-001-001   # ready
    - TASK-REQ-20261213-001-003   # blocked_by: 001
  web:
    - TASK-REQ-20261213-001-002
```

---

## 8. 需求不清楚与变更协议（核心难点）

### 8.1 原则

1. **停线优先于猜测**：需求不清时，任务暂停，不开“猜着做”的分支。
2. **文档先行**：先改 `requirement.md` / `requirement.yaml` / 设计文档，再改
   任务和用例。
3. **已完成不动**：`done` 任务冻结；增量用 successor 任务承接，历史可追。
4. **影响闭包可计算**：从 AC 出发，沿 `TC → TASK → ISS → REL` 求闭包，
   不靠人肉记忆。
5. **每次变更都有 ID 和批准人**：`CHG-*` 是唯一入口，聊天记录不算。

### 8.2 检测点与信号

| 阶段 | 信号 | 动作 |
|---|---|---|
| T1 `clarify` | 问题无法闭合、AC 相互矛盾 | 人工门，需求保持 `clarifying` |
| T1 `design` | 设计发现 AC 缺失/不可实现 | 开 `CHG`，回到 `clarify` |
| T2 `load` | 任务引用的 AC/设计已过期 | 任务 `stale`，等变更处置 |
| T2 `implement` | 实现发现边界未定义、行为有多种合理解释 | 任务 `paused`，开 `CHG` |
| T3 `plan-cases` | 用例无法从 AC 推导 | 开 `CHG`（`requirement_gap`） |
| T3 `triage` | 失败暴露 AC 未描述的行为 | 开 `CHG`，不直接开 Issue 修 |
| T4 `rca` | 根因是需求缺口 | 开 `CHG`，Issue 标记阻塞 |
| T5 `preflight` | 有未 `verified` 的 `CHG` | 阻断发布 |

### 8.3 ChangeRequest 生命周期

1. **记录**：任何检测点写 `changes/{CHG}.yaml`，至少包含：
   `type`、`detected_in`、`summary`、`evidence`、`affected`（初判）、
   `questions`、`proposed_resolution`、`ownership`。
2. **裁决**：人工门批准/拒绝。批准必须有 `approval.by`、`approval.at`、
   `approval.decision`。
3. **应用**（由 T6 `apply` 执行 `closed_loop control apply-change`）：
   - 升 `requirement.revision`；
   - 更新 `requirement.md` 的 AC 表和 `requirement.yaml` 的 AC 状态；
   - 更新设计文档（增量章节，不覆盖历史结论）；
   - 计算影响闭包；
   - 按 8.4 矩阵处置任务/用例/Issue；
   - 新建 successor 任务/实例。
4. **验证**：T6 `verify` 读取受影响阶段的新鲜 gate；需要复跑时由调度器启动
   新的 T1/T2/T3 实例；全部通过后 `CHG` 置 `verified`、`change_open=false`。
5. **留痕**：`CHG` 记录所有 disposition 和 successor ID，供发布报告引用。

### 8.4 处置矩阵

| 当前状态 | 受影响 | 不受影响 |
|---|---|---|
| `done` | **冻结**旧任务；新建 successor 任务（`supersedes`），旧 commit/证据保留 | 不动 |
| `running` | 在安全边界暂停：小改 → 刷新上下文后恢复同一任务；大改 → `invalidated` + successor；旧 attempt 记 `aborted_by_change` | 继续 |
| `ready` | 小改：原地 `refresh`（`revision+1`）；大改：新建任务 + `supersede` | 不动 |
| `paused` | 重新评估：`refresh` 或 `cancel` | 恢复 |
| `failed` | 先刷新再重试 | 重试 |
| `cancelled` / `superseded` | 不动 | 不动 |

“小改”与“大改”的判定：

- 小改：AC 文字澄清、边界补充、错误码/文案调整，任务范围不变；
- 大改：新增/删除 AC、改变服务边界、改变契约、改变数据模型、改变验收层。

**暂停不等于作废**：如果澄清只补充边界、任务范围不变，暂停后刷新上下文即可
恢复同一任务；只有大改、或已经产出的代码/测试确认错误，才 `invalidated` 并
新建 successor。这样才符合“有问题的任务暂停、未执行的刷新、已完成的不动”。

DSH run 不提供“挂起等待人工”的长事务语义：逻辑任务置 `paused` 后，run 以
`NEEDS_CONTEXT` 结束并记 `aborted_by_change`；变更批准后由调度器启动一个新的
T2 实例恢复同一 `task_id`（`revision+1`），不复用旧会话。

用例处置：

| 情况 | 动作 |
|---|---|
| AC revision 变化但语义不变 | 用例 `revision+1`，`last_run.ac_revision` 置旧值 → `stale`，重跑后恢复 |
| AC 新增 | 新增用例（新 ID），旧用例不动 |
| AC 删除 | 用例 `retired`（写理由），不物理删除 |
| 用例本身写错 | `quarantined` + 修正，重跑 |
| 受影响的守卫用例 | 保留 Issue 绑定，重跑证明仍成立 |

Issue 处置：

- 未闭合 Issue 关联的 AC 变了：`links.change_id` 记录，修复任务按新 AC 执行；
- 已闭合 Issue 的守卫用例受变更影响：不重新打开 Issue，新增回归任务验证；
  若守卫失效，开新 Issue 并 `recurrence_of` 指向旧 Issue。

### 8.5 服务内串行、跨服务并行

- 每个服务维护一个 FIFO 队列；同一时刻至多一个写该服务的实例（dev/fix/change）。
- 变更只暂停受影响服务的队列；其他服务继续。
- 跨服务并行必须满足：无 `CONTRACT`/`API`/`DATA` 阻塞边；有 `SEQ` 边则按边。
- 契约任务完成后才允许消费方任务进入 `ready`。
- 服务锁是派生状态，从 `tasks/index.yaml` 和 `runs/*.yaml` 计算，不手工维护。

### 8.6 幂等与去重

- `CHG` 的每个 disposition 有唯一键 `(change_id, entity_type, entity_id)`；
  重复应用是 no-op。
- 新任务用 `task_key = {requirement_id}:{service_id}:{slug}:{revision}` 去重，
  防止同一变更重复建任务。
- successor 实例用 `(predecessor_instance_id, change_id)` 去重。
- 调度器启动前先读注册表；已存在 `running` 的同类实例不重复启动。

### 8.7 走查 A：开发中发现需求不清楚

```text
T2 implement（TASK-...-003，order-service）
  └─ 发现 AC-2 没说“优惠券叠加后金额为负”怎么处理
       ├─ 任务 → paused（reason: ambiguity）
       ├─ 写 CHG-20261213-001（type: clarification, questions: [...]）
       ├─ 人工批准：拒绝负金额下单，新增错误码
       ├─ requirement.revision 1 → 2；AC-2 补充边界；AC-4 新增
       ├─ 影响闭包：TASK-003（running, affected）、TASK-004（ready, affected）、
       │            TASK-005（done, unaffected）
       ├─ 处置：003 invalidated + successor 003b；004 refresh；005 freeze
       └─ 用例：新增 L1 用例；受影响的 L2 用例置 stale
T2 003b 启动 → G2 通过
其他服务队列不受影响
```

### 8.8 走查 B：用例执行中发现需求要改

```text
T3 triage：L3 用例失败，期望行为在 AC 中没有定义
  ├─ 不开 ISS（不是实现 bug），开 CHG-20261213-002（type: requirement_gap）
  ├─ 人工批准：补充“部分退款后优惠券按比例回收”规则
  ├─ requirement.revision 2 → 3；新增 AC-5；设计文档增量更新
  ├─ 影响闭包：新增 TASK-006（order-service）；受影响用例 L3-003、L2-006
  ├─ TASK-006 走 T2；T3 只重跑受影响用例，其余保留原证据
  └─ 新用例通过后，CHG 置 verified，T3 再跑全量 G3
```

---

## 9. 追溯不变量与门禁

### 9.1 不变量

| 编号 | 不变量 | 检查 |
|---|---|---|
| I1 | 每个 AC 至少一个 active 用例覆盖 | `closed_loop trace check` |
| I2 | 每个 active 用例有新鲜结果 | `closed_loop trace check --max-age-days` |
| I3 | 每个 Issue 闭合都有守卫证据 | `closed_loop issue check` |
| I4 | 每个任务恰好一个服务、至少一个 AC、一个 owner、一个估算 | `tasks/index.yaml` 校验 |
| I5 | 每个 commit 带需求 + 任务或 Issue + 实例 trailer | `git log --format` 脚本 |
| I6 | 每个运行实例可回查到模板版本和输入 | `runs/{INST}.yaml` |
| I7 | 没有未 `verified` 的 `CHG` 进入发布 | T5 preflight |
| I8 | 没有 `stale` 实体进入发布 | T5 preflight |

### 9.2 门禁

| 门禁 | 阶段 | 必须满足 | 失败去向 |
|---|---|---|---|
| **G1** 设计 | T1 gate | 每条 AC 有分层用例计划；任务图无环；每任务单服务；每任务有 AC/owner/估算；服务内串行；无 blocker 问题 | `design` / `decompose`，2 次后人工 |
| **G2** 开发 | T2 gate | 审查 0 P0/P1；UT 全绿；API/UI 按需且通过；新用例已登记；commit trailer（Req/Task/Instance/AC）完整；证据新鲜 | `implement` / `commit`；重试耗尽 `failed` |
| **G3** 集成 | T3 gate | 所有 active 用例新鲜通过或有 Issue/CHG；AC 覆盖 100%；无未分类失败 | `plan-cases` / `collect` / `triage` |
| **G4** 修复 | T4 gate | 检出用例转绿；守卫 fails_before/passes_after 成立；回归通过；Issue 关闭证据完整 | `verify-detected` / `guard` / `close` |
| **G5** 发布 | T5 gate | 任务全 done；P0–P2 Issue 为 0；用例全绿；CHG 全 verified；trace/issue 检查 PASS；人工批准；回滚方案与发布提交完整 | `preflight` / `approve` / `commit-release` |
| **CHANGE** 变更 | T6 gate | 处置全 done；revision 更新；CHG approved/verified；`change_open=false`；受影响阶段证据新鲜 | `apply` / `verify` |

G5 不可人工跳过：追溯缺口只能补用例/补守卫，或把 Issue 显式 `deferred` 并由
人签字接受风险；不能删 AC、删用例或改历史证据。

---

## 10. 与 multiagents skills 的映射

| 模板 | 主责 skill | 协作 skill | 关键脚本 |
|---|---|---|---|
| T1 设计 | `sw-requirements-clarifier` | `sw-value-judgment`、`sw-feature-designer`、`sw-service-designer`、`sw-e2e-designer`、`sw-task-decomposer`、`sw-grill-docs` | `document_contracts`、`closed_loop trace` |
| T2 开发 | `sw-tdd-agent` | `sw-codebase-explorer`、`sw-lint-checker`、`sw-reviewer-*`、`sw-integration-tester`、`sw-browser-tester`、`sw-finishing-branch` | 各语言测试/lint 命令、`closed_loop trace` |
| T3 测试 | `sw-integration-tester` | `sw-browser-tester`、`sw-e2e-designer`、`sw-traceability`、`sw-issue-manager`、`sw-deployer` | `closed_loop trace collect`、`closed_loop issue new` |
| T4 修复 | `sw-issue-manager` | `sw-systematic-debugging`、`sw-tdd-agent`、`sw-traceability`、`sw-knowledge-agent` | `guard_proof.py`、`closed_loop issue`、`closed_loop trace select` |
| T5 发布 | `sw-delivery-manager` | `sw-traceability`、`sw-issue-manager`、`sw-deployer`、`sw-finishing-branch` | `closed_loop trace check`、`closed_loop issue check` |
| T6 变更 | `sw-change-propagator` | `sw-controller`、`sw-traceability`、`sw-issue-manager` | `closed_loop control apply-change` |

现有 `sw-controller` 的职责变化：

- 不再直接串行执行全部阶段，而是作为模板路由 + 调度器策略层；
- 继续持有 Intent Gate、Phase Transition、人工升级；
- 新增：选择模板版本、分配 `instance_id`、维护服务队列、执行 `CHG` 处置。

---

## 11. DSH pipeline 落地方式

### 11.1 模板即 SOP

- **输入变了**（换需求、换任务、换用例集）→ `sop_run` 的 `params`，
  模板不动。
- **SOP 变了**（加步骤、改依赖、改指令、换门禁）→ 同一条模板追加版本，
  旧版本保留，历史 run 仍可回查。
- **场景变了**（设计 → 开发 → 测试 → 修复 → 发布 → 变更）→ 新建模板；
  本设计是五个阶段 + 一条变更旁路，共六条模板。

### 11.2 参数与输出

每条模板的 `params` 至少包含 `instance_id`，以及本阶段的业务 ID：

| 模板 | 必填参数 |
|---|---|
| `sw-design` | `instance_id`、`requirement_id`，可选 `change_id` |
| `sw-develop` | `instance_id`、`task_id`，可选 `change_id` |
| `sw-verify` | `instance_id`、`requirement_id`，可选 `case_ids`/`change_id` |
| `sw-fix` | `instance_id`、`issue_id` |
| `sw-release` | `instance_id`、`release_id`、`requirement_ids[]` |
| `sw-change` | `instance_id`、`change_id` |

任务从 `input.params` 读取；上游任务的 `output` 是结构化 YAML 的路径或摘要。
每个工作任务的 `output` 必须声明，便于下游和人工核对。

### 11.3 门禁用 checks，不用自报

- **入口前置条件用检查节点**：`bind-check`/`load-check`/
  `preflight-check` 是纯 `checks` 节点；不满足就退回入口，预算耗尽后停在
  人工门。不要把“返回 BLOCKED”写在 `do` 里当停线手段——DSH 的普通 `do`
  任务正常返回文本会被记为 done，下游仍会启动。
- **硬停止由调度器 abort**：`do` 任务遇到缺上下文/需求缺口时，写状态并以
  非零退出结束；调度器轮询到失败后 abort run、释放锁，并按状态启动 T6 或
  人工处理。
- 脚本检查：`pytest`、`closed_loop trace check`、`closed_loop issue check`、lint、
  `git log` trailer 校验。check 的 `run` 命令**不做占位符替换**，统一用
  `--context knowledge/pipeline/active/{stage}.json` 读取参数。
- 模型检查：四路 review、设计一致性、用例充分性；失败原因必须映射到
  声明的 `causes`，由模板决定退回哪个任务。
- `human: true`：需求签字、变更批准、发布/推送；Issue 延期由 `closed_loop issue`
  的审批字段处理。

### 11.4 静态 DAG 与动态 fan-out

DSH pipeline 不支持 run 内循环派生 N 个 run。处理方式：

1. T1 的 `materialize` 只写 `dispatch-manifest.yaml`，不直接启动 N 个 run；
2. 调度器读 manifest，按服务队列逐个 `sop_run start`；
3. 每个 T2 run 只做一个任务；
4. T3/T4/T5/T6 同样由调度器按需启动；T6 的 `verify` 需要复跑时，调度器
   再启动新的 T1/T2/T3 实例。

这样模板保持静态、可版本化；动态性集中在调度器，便于审计和重放。

### 11.5 运行注册表

`knowledge/pipeline/runs/{INST}.yaml` 是模板与引擎之间的桥：

```yaml
instance_id: INST-DEV-20261213-007
engine: dsh-sop
engine_run_id: run-7f3a91c2
template_id: tpl-...
template_version: 3
stage: dev
status: succeeded
requirement_id: REQ-20261213-001
task_id: TASK-REQ-20261213-001-003
change_id: null
parent_instance_id: INST-DESIGN-20261213-001
params: {...}
outputs: {...}
gate_results:
  - gate: G2
    status: PASS
    checked_at: '2026-12-13T09:00:00Z'
    instance_id: INST-DEV-20261213-007
    failures: []
started_at: ...
finished_at: ...
```

调度器在 `start` 返回后立即写 `engine_run_id`；任务本身只写业务产物和
`instance_id`。两边通过 `instance_id` 对齐。

### 11.6 与现有脚本的关系

- `closed_loop trace` / `closed_loop issue` 继续做各自领域的权威校验；本设计不重写它们。
- 运行态 `closed_loop_runtime` 负责：ID 生成、运行注册表、服务队列、
  变更闭包、G1/G5 汇总。它只做确定性计算，不调用 LLM。
- `sw-change-propagator` 负责语义层的变更分析；`closed_loop` 负责内核校验，`closed_loop_runtime` 负责把已校验的结论落成运行与调度
  落成 disposition 和 successor。

### 11.7 部署形态

本目录是设计与契约源，不随 skill 自动安装到业务项目。实际部署时：

```text
{project-root}/
├── pipeline/
│   ├── policy.yaml          # 本项目阈值
│   ├── capabilities.yaml    # 能力契约
│   ├── bindings.yaml        # 能力实现绑定
│   ├── contracts/           # 校验用 schema
│   ├── flows/               # 引擎无关流程定义
│   └── adapters/            # 引擎适配器（DSH 编译）
└── knowledge/               # 实体与运行记录
```

- `sw-setup` / 工作区初始化负责把 `pipeline/` 骨架复制到项目根；
- 内核 CLI 属于 `closed_loop`（`python3 -m closed_loop ...`），运行态 CLI 属于
  `closed_loop_runtime`（`python3 -m closed_loop_runtime ...`），都不依赖某个 skill 的私有目录；
- 六条模板通过 `sop_template`发布到 DSH 宿主，模板里的命令按项目根解析；
- 流程定义只引用 `{{capability:id@version}}` token，不写 skill 名；DSH 适配器编译时由
  `pipeline/capabilities.yaml` + `pipeline/bindings.yaml` 解析为具体实现；
- 升级契约时先升 `policy_version`，再迁移实体；已发布模板追加版本，不原地改。

---

## 12. 工时估算与事后校准

每个需求、任务、用例、Issue 都有：

```yaml
workload:
  estimate_hours: 4
  estimate_confidence: medium   # low | medium | high
  actual_hours: null
  lead_time_hours: null
  reopened_count: 0
```

校准闭环：

1. 任务 `done` 时写 `actual_hours`（执行会话时长扣除等待）；
2. 需求 `released` 时汇总 `estimate vs actual`；
3. 每月按 `service_id × task_type` 计算倍率：
   `actual / estimate` 的中位数；
4. 下一轮估算使用倍率修正，但保留原始估算值，便于回看；
5. 指标：估算偏差、变更率、重开率、一次通过率、用例新鲜度、Issue 逃逸率、
   MTTR、服务队列等待时间。

`estimate_confidence: low` 的任务在 G1 会被要求拆分或补充设计，不允许直接
进入 `ready`。

---

## 13. 实施计划

### P0：契约与骨架（1–2 天）

- 落 `contracts/` 七类实体 schema；
- 落 `pipeline/policy.yaml`；
- 给现有 `requirement.yaml` / `tasks.yaml` / `issue.yaml` 增加向后兼容字段
  （`ownership`、`workload`、`revision`、`instance_ids`、`links`）；
- 实现 `closed_loop control` 的校验/门禁命令（`check-preconditions`、`gate`）与
  `closed_loop_runtime` 的调度命令，
  `apply-change`、`dispatch`（已完成；ID 生成/注册表/其余命令待实现）；
- 不改变 `closed_loop trace` / `closed_loop issue` 的现有行为。

### P1：六条模板可跑（3–5 天）

- 用 `sop_template` 的 `preview/create` 落六条模板（五阶段 + 变更）；
- 先在单服务需求上跑通 T1→T2→T3→T5；
- 用一条故意失败的用例验证 T3→T4→T3；
- 记录每个模板的实际耗时和上下文用量，校准粒度阈值。

### P2：变更协议自动化（3–5 天）

- T6 变更闭包自动化：AC → TC → TASK → ISS → REL；
- disposition 执行器：freeze/pause/invalidate/refresh/supersede/cancel；
- 服务锁与队列的自动维护；
- 变更后只重跑受影响实例的调度逻辑。

### P3：度量与优化（持续）

- 估算校准报表；
- 模板耗时/失败率看板；
- 按服务调整并发与粒度阈值；
- 把 `sw-controller` 的默认路由切到五段式。

---

## 14. 风险与待决问题

| 风险/问题 | 影响 | 建议 |
|---|---|---|
| DSH 任务会话拿不到 `run_id` | 产物无法直接回查引擎 | 调度器写注册表，产物只认 `instance_id` |
| 静态 DAG 不支持动态 fan-out | 需要额外调度器 | 调度器保持薄、确定性、可重放；模板不内嵌循环 |
| YAML 并发写冲突 | 状态丢失 | 一实体一文件 + revision 乐观锁 + 单写者 |
| 变更闭包漏掉间接依赖 | 发布带病 | 闭包脚本 + G5 二次校验 + 人工抽查 |
| 人工门过多 | 流程变慢 | 只保留四类硬门：需求签字、变更、延期、发布 |
| 估算样本少 | 校准失真 | 先记录不调整；样本 ≥ 20 后再启用倍率 |
| 五段模板版本漂移 | 行为不一致 | 模板 spec 进 git；`sop_template` create 作为发布步骤；记录版本 |
| 现有 `sw-controller` 路由冲突 | 双轨运行 | P3 前保持旧路由；新路由用 feature flag 切换 |
| 需求 revision 与“新需求”边界模糊 | 追溯混乱 | 可独立验收 → 新 `REQ`；同一目标的范围/规则变化 → 升 revision |
| `do` 任务返回业务状态不会自动停线 | 下游误启动 | 入口用 `bind-check`/`load-check`；中途失败以非零退出 + 调度器 abort |
| DSH run 不能长时间挂起等人工 | 需求澄清期间状态漂移 | 任务置 paused、run 结束；变更批准后启动新实例恢复，不复用旧会话 |

**待决**：

1. 调度器用 root agent 还是独立 Python 进程？建议脚本，agent 只做异常裁决。
2. `actual_hours` 的数据源：会话时长、commit 时间差，还是人工填报？建议
   会话时长 + 人工修正。
3. L3 用例的环境隔离策略：每需求一套环境，还是共享测试环境 + 数据命名空间？
4. `CHG` 批准人是否必须是需求 owner？建议是，owner 缺席时由值班人代批并留痕。

---

## 附录 A：六条模板速查

| 模板 | 阶段 | 输入 | 核心产物 | 门禁 |
|---|---|---|---|---|
| `sw-design` | design | `requirement_id` | 设计包、`tasks/*.yaml`、dispatch manifest | G1 |
| `sw-develop` | dev | `task_id` | commit、用例结果、G2 证据 | G2 |
| `sw-verify` | verify | `requirement_id` | 用例结果、Issue/CHG | G3 |
| `sw-fix` | fix | `issue_id` | 修复 commit、守卫证据、关闭记录 | G4 |
| `sw-release` | release | `release_id`、`requirement_ids[]` | 版本号、tag、Release Notes、发布记录 | G5 |
| `sw-change` | change | `change_id` | revision、处置后的任务/用例、CHG verified | CHANGE |

## 附录 B：实体文件速查

| 实体 | 权威文件 | 派生文件 |
|---|---|---|
| 需求 | `requirements/{REQ}/requirement.yaml` + `.md` | `traceability.yaml`、tracker |
| 任务 | `tasks/{TASK}.yaml` | `tasks/index.yaml` |
| 用例 | `test-cases/{TC}.yaml`、`requirements/{REQ}/e2e-cases.yaml` | `test-cases/index.yaml` |
| Issue | `issues/{ISS}/issue.yaml` | `issue.md`、`index.yaml` |
| 变更 | `changes/{CHG}.yaml` | 无 |
| 运行 | `knowledge/pipeline/runs/{INST}.yaml` | `knowledge/pipeline/locks.yaml` |
| 发布 | `releases/{REL}.yaml` | Release Notes |
