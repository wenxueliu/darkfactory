# 契约索引

七类实体的 JSON Schema（YAML 表达），以及它们与现有 `closed_loop trace` /
`closed_loop issue` 契约的关系。

| 实体 | Schema | 权威文件 | 现有脚本 |
|---|---|---|---|
| 需求 | [`requirement.schema.yaml`](requirement.schema.yaml) | `knowledge/requirements/{REQ}/requirement.yaml` | `requirements-tracker.yaml` |
| 任务 | [`task.schema.yaml`](task.schema.yaml) | `knowledge/tasks/{TASK}.yaml` | `tasks/index.yaml`（新） |
| 用例 | [`case.schema.yaml`](case.schema.yaml) | `knowledge/test-cases/{TC}.yaml`、`e2e-cases.yaml` | `closed_loop trace` |
| Issue | [`issue.schema.yaml`](issue.schema.yaml) | `knowledge/issues/{ISS}/issue.yaml` | `closed_loop issue` |
| 变更 | [`change.schema.yaml`](change.schema.yaml) | `knowledge/changes/{CHG}.yaml` | 新 |
| 运行 | [`run.schema.yaml`](run.schema.yaml) | `knowledge/pipeline/runs/{INST}.yaml` | 新（本地/DSH/桥接引擎共用） |
| 发布 | [`release.schema.yaml`](release.schema.yaml) | `knowledge/releases/{REL}.yaml` | 新 |

公共定义（actor、ownership、workload、evidence、gate）在
[`common.schema.yaml`](common.schema.yaml)。

## 向后兼容

本设计不改变 `closed_loop trace` / `closed_loop issue` 已有关键字段的含义：

- `case.last_run.*`、`case.asset.*`、`case.guards` 保持原样；
- `issue.status` 的状态机、`rca` / `fix` / `guards` / `guard_proof` 保持原样；
- 新增字段全部是可选的扩展：`ownership`、`workload`、`revision`、
  `instance_ids`、`links`、`trace`。

现有脚本读取 YAML 时会忽略未知字段，因此可以先加字段、后接流水线。唯一需要
注意的是：`revision` 与 `ac_revision` 一旦启用，门禁会把旧结果视为
`not_run`，不能再靠“上次跑过”通过。

## 校验

Schema 使用 JSON Schema draft 2020-12。`$ref` 指向同目录的
`common.schema.yaml`。可以用任意兼容校验器：

```python
import pathlib, yaml
from jsonschema import Draft202012Validator
from jsonschema.validators import RefResolver

root = pathlib.Path("pipeline/contracts")
schemas = {p.name: yaml.safe_load(p.read_text(encoding="utf-8"))
           for p in root.glob("*.schema.yaml")}
store = {f"https://blacklight-factory.dev/schemas/{name}": schema
         for name, schema in schemas.items()}
resolver = RefResolver(base_uri="https://blacklight-factory.dev/schemas/",
                       referrer=schemas["task.schema.yaml"], store=store)
Draft202012Validator(schemas["task.schema.yaml"], resolver=resolver).validate(task)
```

`jsonschema` 不是运行时依赖；流水线的 `closed_loop control` 会用同一份 schema 做
写入前校验，并在校验失败时拒绝写盘。

## 条件校验

schema 用 `if/then` 表达状态相关的必填项，避免“字段合法但业务非法”：

- `issue.status=closed` → 必须有 `guards`、`guard_proof`、`fix`、`knowledge_entry`；
- `release.status=released` → 必须有 `version`、`approval`、`artifacts`、
  `rollback.plan`、`released_at`；
- `change.status=approved` → 至少一条 `approvals`；`verified` → 必须有
  `verified_at` 与 `revision_after`；
- `run.stage=dev/fix/release/change` → 分别要求 `task_id`、`issue_id`、
  `release_id`、`change_id`；
- `requirement.status!=draft` → `acs` 与 `service_scope` 至少一项。

## 派生文件的最小形状

这些文件不是实体权威源，但模板与门禁依赖其字段，实现时不要随意改形状：

| 文件 | 关键字段 |
|---|---|
| `knowledge/tasks/index.yaml` | `service_queues[service][]`、`ready[]`、`blocked_by{}`、`generated_at` |
| `knowledge/pipeline/dispatch-manifest.yaml` | `generated_at`、`requirements[]`、`services[{service_id, queue[]}]` |
| `knowledge/pipeline/locks.yaml` | `services{service_id: {instance_id, task_id, stage, acquired_at, heartbeat_at, expires_at}}` |
| `knowledge/pipeline/worktree-registry.yaml` | `worktrees{name: {task_id, branch, status, assigned_instance, head_sha}}` |
| `knowledge/pipeline/active/{stage}.json` | `instance_id`、`requirement_id`、阶段专属 ID（`task_id`/`issue_id`/`change_id`/`release_id`）、`started_at` |
| `knowledge/pipeline/runs/{INST}.gate.yaml` | `gate`、`status`、`checked_at`、`failures[]` |

## 字段约定

- 必填字段见各 schema 的 `required`；`additionalProperties: true` 允许扩展，
  但扩展字段不得改变已有语义。
- 时间统一 ISO 8601 UTC（`...Z`）。
- 路径统一相对项目根、使用 `/`，不使用绝对路径。
- `ownership` 三权分立：`creator` 记录谁创建，`owner` 对人负责，`executor`
  记录当前执行者；agent 执行时必须带 `instance_id` 或 `session_id`。
- 用例 `status` 只表达生命周期，`last_run.result` 单独表达最近结果；L3 用
  `asset.scenario_id/entry_url/flow`，多 AC 用 `last_run.ac_revisions`。
- `workload.estimate_hours` 必填；`actual_hours` 在完成时回写，用于校准。
- 状态枚举只增不改；新增状态必须同时更新 `pipeline/policy.yaml` 和门禁。
