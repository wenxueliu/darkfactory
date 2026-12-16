# 引擎适配器

`pipeline/flows/*.yaml` 是引擎无关的 Flow DSL。引擎适配器只负责把同一份
流程、能力契约和绑定交给某个运行时执行；流程定义里不出现引擎字段。

## 引擎协议

所有非本地引擎都使用同一个 JSON stdin/stdout 桥接协议。内核把它们当作
`Engine`：`start` 提交实例，引擎可以同步返回终态，也可以返回 `running` 加
`engine_run_id`，之后由调度器用 `status` 轮询。HTTP/ACP 等传输方式由桥接
命令自己封装，内核只认下面的信封。

请求（stdin）：

```json
{
  "protocol": "closed_loop.engine/v1",
  "action": "start | status | abort",
  "instance_id": "INST-DEV-20261216-001",
  "workspace": "/abs/project",
  "flow": {"id": "sw-develop", "version": 1, "stage": "dev", "title": "..."},
  "stage": "dev",
  "params": {"instance_id": "...", "requirement_id": "REQ-...", "task_id": "TASK-..."},
  "context": {},
  "engine_run_id": null,
  "engine": "dsh-sop",
  "template": {"name": "sw-develop", "description": "...", "tasks": []}
}
```

`template` 只在 `action=start` 时出现，是 DSH 适配器从 Flow DSL 编译出的
`name / description / tasks` 草稿；具体引擎使用自己的字段，通用桥接器可以忽略它。
`engine_run_id` 只在 `status` / `abort` 时使用。

响应（stdout，单个 JSON 对象）：

```json
{
  "status": "running | succeeded | failed | blocked | needs_human | aborted",
  "engine_run_id": "run-7f3a91c2",
  "engine_status": "running",
  "outputs": {},
  "artifacts": [],
  "evidence": [],
  "findings": [],
  "diagnostics": [],
  "next_actions": [],
  "task_states": [{"task_id": "implement", "status": "succeeded"}]
}
```

规则：

- 退出码非 0、输出不是单个 JSON、状态非法或 `running` 没有 `engine_run_id`，
  都记录为失败；普通文本不会被当作成功。
- 内核只在运行处于 `queued/running` 时持有服务锁；进入终态后释放。返回
  `needs_human` 会落到 `paused` 并释放锁，恢复时由调度器启动新实例，不复用
  旧会话。
- 同一服务同一时刻至多一个实例持有锁，冲突的运行会在注册表中保持 `queued`，
  直到 `lock` 释放后由 `schedule tick` 重新推进。
- 编排器不解释引擎自然语言，只消费上述结构化状态；门禁与实体校验仍由内核完成。

## DSH 适配器

`dsh.py` 提供两件事：

1. `compile_flows()` / `compile_flow()`：把 Flow DSL 解析为 DSH SOP 的
   YAML 草稿，把 `{{capability:id@version}}` 替换为绑定实现，把
   `command` / `judgment` 检查映射为 DSH `checks`，并保留人工门、重试、
  `max_returns` 和依赖。
2. `DshEngine`：在 `start` 请求中附带编译结果，经桥接命令执行；`status` /
   `abort` 转发给桥接命令。

DSH 宿主的 `sop_template` 和 `sop_run` 是宿主内 agent 的工具，不是内核对
话能直接调用的函数；桥接命令（host bridge）是 DSH 侧的集成点，负责：

- `start`：把 `template` 交给 `sop_template preview/create`（模板创建仍需
  宿主批准），再 `sop_run start`，返回 `engine_run_id` 和初始状态；
- `status`：用 `sop_run get` 映射回上面的状态信封；
- `abort`：请求终止对应 SOP run。

桥接失败、超时、模板缺少绑定、引擎状态非法时，内核把运行标记为 `failed`，
保留诊断并释放服务锁；不会静默降级到本地执行或把普通文本当成功。

使用桥接调度 DSH 流程：

```bash
python3 -m closed_loop_runtime schedule tasks --requirement REQ-... \
  --engine dsh --engine-command '<host-bridge-command>' --json

python3 -m closed_loop_runtime schedule change --change CHG-... \
  --engine dsh --engine-command '<host-bridge-command>' --json
```

`--engine-command` 会按 shell 词语切分为参数数组，工作目录是项目根，stdin 是
请求 JSON。没有桥接命令时 DSH 引擎会直接报错，不会改用本地执行。运行态入口
是 `closed_loop_runtime`；内核入口 `closed_loop` 不负责调度或启动引擎。

## 本地适配器

`closed_loop_runtime.engines.LocalEngine` 使用同一份流程/契约/绑定，通过 `Runner`
在进程内执行 `command` / `script` 适配器，支持流程 `params` 和节点 `retry`。
`skill` / `model` / `human` 绑定需要真正的引擎适配器；本地执行遇到这类绑定
会明确失败，而不是跳过。
