# 端到端案例：图书预约服务

这个案例用一个具体的软件功能——**图书预约服务**——演示如何把框架用到自己的
业务场景：从原始需求出发，经过能力定义、流程编排、实现绑定、规则评估，一直到
生成发布记录。所有步骤都在本地可重复执行，不依赖 LLM、skill pack 或 DSH 宿主。

> 这是**框架示例**，不是内置的五段式软件开发流水线。内置流水线的定义见
> [`../../pipeline/`](../../pipeline/README.md)；需要任务、用例、Issue、变更等
> 完整控制面实体走查时，见 [`../../pipeline/examples/README.md`](../../pipeline/examples/README.md)。

## 1. 场景

馆藏系统只记录图书是否可借，读者要新增一个图书预约 API，可以提前预约一本可借
图书，并在规定时间内取书。第一期只做单实例内存实现。输入文件的验收标准是：

| AC | 验收标准 |
| --- | --- |
| AC-1 | 图书可借且没有有效预约时，预约成功并返回到期时间 |
| AC-2 | 同一本书已有有效预约时，后一个预约被拒绝，错误码 `BOOK_ALREADY_RESERVED` |
| AC-3 | 取消预约后，其他用户可以再次预约这本书 |
| AC-4 | 对不可借图书预约被拒绝，错误码 `BOOK_UNAVAILABLE` |

端到端流程：

```text
intake.md
   │  clarify   (discovery.clarify@1)     → requirement.yaml / requirement.md
   │  design    (design.service@1)        → design.yaml / design.md
   │  implement (code.implement@1)        → reservation_service + unittest
   │  verify    (test.verify@1)           → knowledge/evidence/unittest.log
   ▼  release   (release.manage@1)        → knowledge/releases/REL-*.yaml / .md

规则评估：requirement 规则包 + design 规则包，全部通过才算端到端通过
```

## 2. 目录结构

```text
book-reservation/
├── definitions/                     # 设计态：可以替换到自己的项目
│   ├── capabilities.yaml           # 能力契约（只描述业务能力）
│   ├── flows/feature-delivery.yaml # Flow DSL：节点、依赖、参数、门禁
│   ├── bindings.demo.yaml          # 本地演示绑定（command 适配器）
│   ├── bindings.skills.yaml        # 生产参考绑定（skill 适配器）
│   ├── rules.yaml                  # Rule Pack：验收证据规则
│   └── policy.yaml                 # 本案例自己的门禁策略
├── project/                         # 运行态项目骨架（复制到工作区）
│   ├── adapters/                   # 演示适配器（替换它们即可换实现）
│   │   ├── clarify.py
│   │   ├── design.py
│   │   ├── implement.py
│   │   ├── verify.py
│   │   └── release.py
│   └── knowledge/requirements/REQ-20261217-001/intake.md
├── run_example.py                   # 校验 + 执行 + 规则评估
├── .gitignore                       # 忽略默认输出 work/
└── README.md
```

## 3. 运行

在仓库根目录执行（也可以先 `cd framework/examples/book-reservation`）：

```bash
python3 framework/examples/book-reservation/run_example.py --output /tmp/book-reservation-demo
```

不传 `--output` 时输出到本目录下的 `work/`（已 gitignore）。如果输出目录已存在，
加 `--force` 覆盖。预期结尾：

```text
定义校验 PASS: flow=book-reservation@1 nodes=5 capabilities=5 bindings=5 (demo) / 5 (skills)

  succeeded  clarify    discovery.clarify@1
  succeeded  design     design.service@1
  succeeded  implement  code.implement@1
  succeeded  verify     test.verify@1
  succeeded  release    release.manage@1

规则评估 [requirement] GATE PASS
规则评估 [design] GATE PASS
...
EXAMPLE PASS
```

`run_example.py` 会依次做：

1. 用内核 `validate_workflow` 校验 Flow（能力引用、绑定、依赖、环、token 声明）。
2. 校验 `policy.yaml` 的 gate 名与 Flow 一致、owner 是已注册能力契约。
3. 复制 `project/` 到输出工作区，用 `LocalEngine` 按拓扑顺序执行 command 适配器。
4. 对生成的 `requirement.yaml` 和 `design.yaml` 分别运行对应 Rule Pack 的规则评估。
5. 任何一步失败都会返回非零退出码，并保留工作区用于排查。

运行后工作区的关键产物：

```text
work/
├── adapters/                                     # 演示适配器
├── knowledge/requirements/REQ-20261217-001/
│   ├── intake.md
│   ├── requirement.yaml / requirement.md
│   └── design/design.yaml / design.md
├── knowledge/evidence/unittest.log               # 测试命令、输出与退出码
├── knowledge/pipeline/runs/INST-DEV-20261217-001.yaml       # 运行记录
├── knowledge/releases/REL-20261217-001.yaml / .md
└── services/reservation-service/
    ├── pyproject.toml
    ├── reservation_service/__init__.py
    └── tests/test_reservation_service.py
```

## 4. 分步命令（可选）

`run_example.py` 会自动把框架源码加入路径。如果框架已经安装
（见 [`../../README.md`](../../README.md)），也可以用内核/运行时 CLI 单独校验；
在未安装的源码仓库里，先设置
`PYTHONPATH=framework/kernel:framework/runtime:framework/contracts`（Windows 用 `;`
分隔）即可：

```bash
# 校验 Flow 定义（成功返回 0）
python3 -m closed_loop validate-flow \
  --workflow framework/examples/book-reservation/definitions/flows/feature-delivery.yaml \
  --capabilities framework/examples/book-reservation/definitions/capabilities.yaml \
  --bindings framework/examples/book-reservation/definitions/bindings.demo.yaml \
  --json

# 准备一个工作区（复制 project/），再用运行时调度器提交这个 Flow。
# 调度器会写运行注册表、服务锁，并调用本地 LocalEngine 执行 command 绑定。
cp -r framework/examples/book-reservation/project /tmp/book-reservation-scheduled

python3 -m closed_loop_runtime schedule --project-root /tmp/book-reservation-scheduled start \
  --flow framework/examples/book-reservation/definitions/flows/feature-delivery.yaml \
  --flow-id book-reservation@1 \
  --capabilities framework/examples/book-reservation/definitions/capabilities.yaml \
  --bindings framework/examples/book-reservation/definitions/bindings.demo.yaml \
  --params '{"requirement_id": "REQ-20261217-001", "release_id": "REL-20261217-001", "instance_id": "INST-DEV-20261217-001"}' \
  --services reservation-service \
  --json

# 对已生成的工件评估规则
python3 -m closed_loop evaluate-rules \
  --rules framework/examples/book-reservation/definitions/rules.yaml \
  --data /tmp/book-reservation-demo/knowledge/requirements/REQ-20261217-001/requirement.yaml \
  --artifact-type requirement

python3 -m closed_loop evaluate-rules \
  --rules framework/examples/book-reservation/definitions/rules.yaml \
  --data /tmp/book-reservation-demo/knowledge/requirements/REQ-20261217-001/design/design.yaml \
  --artifact-type design
```

> 调度器只负责校验/调度/执行，不会替你做规则评估，也不会像 `run_example.py`
> 那样校验 `policy.yaml` 与 capability 的一致性；这些是示例驱动额外做的检查。
> `bindings.demo.yaml` 的命令用 `python3`；在只有 `python` 可用的环境里改成对应
> 可执行文件名。`closed_loop_runtime run` 不接受 Flow params，因此带参数的
> 流程用 `schedule start`（或 `run_example.py`）。

## 5. 如何定制成自己的场景

### 5.1 只改需求内容

编辑 `project/knowledge/requirements/REQ-20261217-001/intake.md`，保持小节和
AC 行格式：

```markdown
## 验收标准
- AC-1 (P0, L1_UT): 描述

## 非目标
- ...

## 服务范围
- reservation-service

## 并发与一致性
...
```

- 把需求目录名改成新的 `REQ-YYYYMMDD-NNN`，`run_example.py` 会从目录名推导
  实例 ID（`INST-DEV-<日期>-001`）和发布 ID（`REL-<日期>-001`）；也可以用
  `--requirement` 指定目录。
- 新增 AC 或换场景时，`design.py` 的 `DESIGN_BY_AC` 目前只认识 AC-1..AC-4，
  会明确失败并提示扩展映射或换 skill 绑定。这是演示适配器的固有限制，
  不是框架限制。
- 规则只依赖 `requirement.yaml` 的字段（`acceptance_criteria`、`non_goals`、
  `concurrency`、`multi_service` 等）；字段内容变了规则仍然生效。

### 5.2 改能力边界与流程

- **新增能力**：在 `capabilities.yaml` 追加能力契约（`id`、`version`、`kind`、
  `title`），在 `bindings.demo.yaml` 和 `bindings.skills.yaml` 给出绑定，
  然后在 Flow 里用 `{{capability:id@version}}` 引用。
- **改流程**：在 `flows/feature-delivery.yaml` 增删节点、改 `needs`、`uses`、
  `with`（传给适配器的输入）、`retry`、`output`、`params` 定义。
  `validate-flow` 会检查未知能力、缺少绑定、未声明 token、未知依赖和环。
- **人工门 / 指令 / 检查**：节点可加 `instruction`（用 `{{capability:id@version}}`
  引用能力）、`checks`、`human: true`、`max_returns`，写法见内置
  `../../pipeline/flows/`。这些是 agent 引擎（如 DSH）执行的字段；本地引擎
  （`schedule start --engine local`）只接受「一个 `uses` × command/script 适配器」
  的节点，遇到这些字段会拒绝整条 Flow（本示例因此没有在节点里加它们）。
- **检查契约**：规则里的 `verify` 可以引用 `check.*@1` 检查契约，由运行时
  `closed_loop_runtime evaluate-rules --check-bindings ...` 驱动检查适配器；
  本示例用 `evidence_slots` 保持零额外依赖。

### 5.3 换实现方式（不改流程）

同一份 Flow 和能力契约可以换绑定：

```yaml
# definitions/bindings.demo.yaml —— 本地可运行
- capability: code.implement@1
  adapter:
    type: command
    command: [python3, adapters/implement.py]

# definitions/bindings.skills.yaml —— 生产参考
- capability: code.implement@1
  adapter:
    type: skill
    name: sw-tdd-agent
```

- `command` / `script` 适配器由本地 `Runner`/`LocalEngine` 执行。
- `skill` / `model` / `human` 适配器需要真正的引擎（DSH 通过
  [`../../pipeline/adapters/dsh.py`](../../pipeline/adapters/dsh.py) 把 Flow 编译成
  SOP 模板；协议见 [`../../pipeline/adapters/README.md`](../../pipeline/adapters/README.md)）。
- 自定义 Flow 也可以交给运行时调度器，用 `schedule start --flow ... --bindings ...`
  指向自己的定义；调度、锁、运行注册表与门禁仍由框架负责（第 4 节有命令）。
  调度器要求 Flow 的 `stage` 属于框架已有的 `design/dev/verify/fix/release/change`，
  实例 ID 形如 `INST-<STAGE>-<日期>-<序号>`；本案例用 `stage: dev`。

### 5.4 改规则与门禁

- `rules.yaml`：`applies_to` 选择工件类型，`applies_when` 判断规则是否适用，
  `evidence_slots` 是工件字段路径（点号路径可指向嵌套字段，如
  `test_plan.command`）。字段缺失/为空会判 `fail`，阻断性 severity 为
  `error`/`fatal`；`warning` 不阻断。
- `policy.yaml`：gate 名与 Flow 的 `gates` 保持一致，`owner` 用能力契约，
  `checks` 写门禁检查名；`run_example.py` 会校验这些一致性。
- 想加检查实现时，在规则中用 `verify: [check.xxx@1]` 并准备
  `check-bindings`；这部分由 runtime 的 `evaluate-rules` 执行。

### 5.5 接入项目与发布

- 把 `definitions/` 按需放进自己项目的控制面定义位置，把 `project/` 当作目标
  项目的初始化骨架；框架安装见 [`../../README.md`](../../README.md)。
- 案例中的 `LocalEngine` 只负责本地 command/script 适配器；正式运行请使用
  项目控制面 + 调度器 + 引擎适配器，保留同样的能力契约、绑定和 Flow 定义。
- 演示案例不会真的执行 `git commit`/`git push`；生产流程中发布适配器应产出
  可追溯的提交与发布证据。

## 6. 演示适配器的协议与边界

适配器从 stdin 读取一次调用（包括 `workspace`、`params`、`inputs`、`upstream`
和节点信息），向 stdout 输出一个 JSON 对象：

```json
{
  "status": "succeeded",
  "outputs": {"...": "..."},
  "artifacts": [{"kind": "design", "path": "knowledge/.../design.yaml"}],
  "evidence": [{"kind": "test_log", "path": "knowledge/evidence/unittest.log"}],
  "diagnostics": []
}
```

`status` 只能是 `succeeded / failed / blocked / needs_human`。失败时通过
`diagnostics` 说明原因；`failed` 会让流程在当前节点停止。规则评估由示例驱动
在流程成功后执行，而不是适配器自己宣布通过。

**边界**：这些适配器是确定性的演示脚本，不调用 LLM，也不会根据任意新需求生成
新设计/代码；它们只覆盖本案例的业务逻辑。真实使用时，保持 `definitions/` 与协议
不变，把绑定切换到 skill/模型适配器，或自行扩展这些脚本。

## 7. 常见校验错误

| 错误码 | 含义 | 处理 |
| --- | --- | --- |
| `unknown_capability` | Flow 引用了未注册的能力 | 在 `capabilities.yaml` 补能力契约 |
| `missing_binding` | 能力没有可用绑定 | 在 `bindings.*.yaml` 补绑定 |
| `undeclared_capability` | `instruction` 里的 token 没在节点声明 | 给节点加 `uses` 或 `capabilities` |
| `dependency_cycle` | 节点依赖形成环 | 调整 `needs` |
| `unknown_dependency` | `needs` 指向不存在的节点 | 修正节点 ID |
| 规则 `fail` / `blocked` | 工件缺证据或适用性字段缺失 | 补工件字段或调整规则 |
