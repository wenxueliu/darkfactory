# 闭环交付框架设计

> 状态：0.1，P0–P7 框架与分发实现完成；DSH 宿主 bridge 按协议接入
> 范围：需求、验收标准、用例、问题、变更，以及设计/测试制品、模板、规则和流程编排
> 相关文档：[closed-loop.md](closed-loop.md)、[document-contracts.md](document-contracts.md)、[framework/pipeline/README.md](../framework/pipeline/README.md)

## 0. 结论先行

1. **流程、能力、制品、规则分开拥有。**
   - 流程只引用**能力契约**和**制品类型**，不写 skill 名。
   - 能力契约固定语义和版本，能力实现由绑定层选择 skill、脚本、模型或人。
   - 制品模板和模板相关检查打包成版本化的 **Artifact Profile**。
   - 安全、功能、性能等维度规则作为版本化的 **Rule Pack** 承载，不放进模板、流程或 skill。
2. **内核是事实的唯一写入者。** 实体、关系、状态、revision、门禁结论、证据索引只能由内核落盘；能力只返回结构化结果和证据。
3. **模板与检测不能完全解耦，应当作为 Profile 整体解耦。** 与模板无关的检查和关系不变量留在内核；模板相关的结构检查和语义检查留在 Profile。
4. **规则与检查解耦。** 规则只引用检查契约（如 `check.design.authz@1`），检查实现由适配器绑定，规则本身不知道检查器是脚本、模型还是人。
5. **引擎可替换。** DSH pipeline、本地脚本执行器都只是运行适配器；流程定义、能力契约、Profile、Rule Pack 不依赖某个引擎。
6. 不预设“阶段”枚举。阶段是业务流程中的标签；标准研发流程作为默认流程模板发布，业务可以复制、裁剪或重新编排。

## 1. 现状与问题

当前闭环关系已经以稳定 ID 和结构化文件落地，但仍存在四类耦合：

| 耦合 | 现状 | 问题 |
|---|---|---|
| 关系逻辑 | trace / issue / change / 校验/门禁已收口到内核 [closed_loop](../framework/kernel/closed_loop)；调度、锁、引擎适配在 [closed_loop_runtime](../framework/runtime/closed_loop_runtime)；旧 skill 脚本和旧 CLI 已删除 | 无（后续只扩展能力契约） |
| 变更模型 | CHG + revision + dispositions 是唯一变更模型；旧 phase tracker 变更命令已删除 | 无 |
| 流程写死 skill | `framework/pipeline/flows/*.yaml` 是引擎无关 Flow DSL，只引用能力契约；`policy.yaml` owner 也是能力契约；`framework/pipeline/adapters/dsh.py` 是 DSH 适配器 | 无（DSH 通过宿主桥接执行；锁、调度、变更重跑已在内核） |
| 模板与规则在 skill 内 | 文档定义转为 Profile；requirements/feature/service/e2e 的领域规则迁入 Rule Pack；模板和结构 validator 留在 skill references 作为 Profile 内容 | document-project 无稳定 section；其余人工检查清单仍待继续迁移 |

现有资产可以复用：

- `document_contracts` 已经实现模板、gate、validator 的分层解析与覆盖，是 Profile 的雏形。
- `framework/pipeline/` 已经实现实体契约、policy、run 注册表和部分确定性门禁，是控制面的雏形。
- 各 skill 的领域知识继续作为生成/评审能力的适配内容，但要通过契约接收 Profile、Rule Pack 和证据位。

## 2. 目标与非目标

### 目标

- 需求、用例、问题、变更之间的关系可机器校验，不依赖人格化记忆。
- 业务流程可编排，流程节点只依赖能力契约。
- 每个能力实现可替换（skill / 脚本 / 模型 / 人工），替换不改流程定义。
- 设计、用例等制品模板可定制，且定制后的模板仍然能被自动检查。
- 安全、功能、性能等设计规则可版本化、可组合、可按项目收紧。
- 规则、模板、检查器和生成器互不拥有对方，替换其中任意一方不需要同步修改其他三方。
- 框架独立于 skill 目录和具体运行引擎，可被不同项目、不同平台使用。

### 非目标

- 不做通用低代码平台或任意工作流引擎；只覆盖软件交付闭环所需的编排语义。
- 不试图把语义判断（需求澄清、设计、评审、RCA）脚本化；这些仍然是能力实现。
- 不要求业务从零编写所有定义；框架应提供可用基线，业务主要做选择和增量定制。
- 不把每个提示词、每个工具调用都建模成插件；能力粒度停在“可独立验收的职责”。

## 3. 术语

| 术语 | 含义 |
|---|---|
| 实体（Entity） | 需求、AC、任务、用例、问题、变更、运行、发布等有稳定 ID 的对象 |
| 能力契约（Capability Contract） | 能力职责、版本、输入、输出、证据、权限、幂等性和失败语义 |
| 能力实现 / 适配器（Adapter） | 契约的具体实现，类型可以是 skill、脚本、模型检查、人工 |
| 绑定（Binding） | 把能力契约绑定到某个适配器的部署配置 |
| 流程（Workflow） | 业务编排的节点 DAG，节点引用能力契约，不写具体实现 |
| 原子能力 | 契约级最小职责，节点通常一次只执行一个；内部可以由实现自行分解 |
| 制品类型（Artifact Type） | 具有规范模型和生命周期的一类产物，如需求、设计、用例 |
| 规范模型（Canonical Model） | 关系和通用检查唯一读取的结构化表示 |
| Profile | 制品类型的模板、结构 schema、提取规则、模板相关检查和规则包选择，整体版本化 |
| Rule Pack | 一组领域规则的版本化包，如安全设计基线、性能设计基线 |
| 规则（Rule） | 一条可判断适用性、严重级别、证据位和检查契约的领域约束 |
| 检查契约（Check Contract） | 检查行为的稳定接口，如 `check.design.authz@1` |
| Finding | 一次检查的结构化结论，包含 rule、check、status、evidence、checker |
| 门禁（Gate） | 对内核不变量、Profile 检查、规则检查和人工结论的组合判定 |
| 豁免（Waiver） | 人工批准的对某条规则的有时限豁免，单独记录，不修改规则 |
| Run / Instance | 一次流程运行的记录，绑定流程版本、输入、能力实现和证据 |

### 固定、可编排、可插拔

| 维度 | 谁拥有 | 说明 |
|---|---|---|
| 流程算子（顺序、并行、条件、门禁、人工门、重试、fan-out） | 框架 | 固定语义 |
| 能力契约及其版本 | 框架 / 领域包 | 固定语义；新增能力是注册新契约，不改内核 |
| 能力实现 | 部署方 | 可插拔，通过 binding 选择 |
| 业务流程（阶段、节点、依赖、门禁位置） | 业务 | 可编排；阶段只是标签 |
| 制品模板、schema、提取器 | 业务 / 领域包 | Profile 内定制、整体版本化 |
| 领域规则 | 业务 / 领域包 | Rule Pack；可叠加、收紧，不可静默削弱内核不变量 |
| 全局关系不变量 | 框架 | 内核拥有，任何 Profile / Rule Pack 都不能削弱 |

“固定原子能力”指能力契约的语义和输入输出稳定，**不是**指所有业务只能使用一个不可扩展的清单。新增领域职责通过注册新契约表达，内核不因新增职责而修改。

## 4. 总体架构

```text
┌─────────────────────────── 业务流程定义（可按业务替换）───────────────────────────┐
│ flow: nodes · uses → capability@version · with → Profile / 参数 · gate 引用         │
└───────────────────────────────────┬───────────────────────────────────────────────┘
                                    │ 编译 / 解释
┌───────────────────────────────────▼───────────────────────────────────────────────┐
│ 运行引擎 Runtime：DSH SOP adapter / 本地执行器 / 其他引擎                          │
│   解析 binding → 调用 adapter → 取得 result → 交内核校验并落盘                    │
└───────────────────────────────────┬───────────────────────────────────────────────┘
                                    │ 结构化结果
┌───────────────────────────────────▼───────────────────────────────────────────────┐
│ 能力适配器（可插拔）                                                              │
│   skill adapter │ script adapter │ model/review adapter │ human adapter           │
└───────────────────────────────────┬───────────────────────────────────────────────┘
                                    │ 产物 + 证据 + findings
┌───────────────────────────────────▼───────────────────────────────────────────────┐
│ 闭环内核 Kernel（独立包，无 skill 依赖）                                           │
│   实体 / 关系 / 状态机 / revision / 事件日志 / 全局不变量 / 变更闭包 / 派生视图    │
│   证据索引 / 门禁 / 运行记录契约 / 校验原语（不调度、不驱动引擎）                  │
└───────────────────────────────────┬───────────────────────────────────────────────┘
                                    │ 只读定义
┌───────────────────────────────────▼───────────────────────────────────────────────┐
│ 定义层：Profile（模板+schema+extractor+检查）+ Rule Pack + Check Contract          │
└───────────────────────────────────────────────────────────────────────────────────┘
```

### 所有权规则

- 内核写入控制面；能力可以写代码、测试、报告等产物，但不能直接写实体状态和关系。
- 能力只有两种输出：**产物**和**结构化结果**（含输出、证据、findings）。
- 流程不知道规则内容，只知道需要的 Profile 和门禁；规则不知道生成器，只知道检查契约。
- 生成与检测必须是可分开绑定的能力，门禁不信任生成者的自报，只信检查结果与证据。
- 派生视图（索引、追溯矩阵、tracker 摘要）永远由内核重建，任何能力不得手写。

## 5. 内核设计

### 5.1 实体与关系

内核拥有以下实体及其关系；权威文件和存放目录由内核定义。不承诺兼容旧脚本、旧命令或旧目录，替换时直接删除旧入口：

| 实体 | 关系 | 关键字段 |
|---|---|---|
| Requirement | 1-N AC；1-N Task；1-N Change；1-N Issue | `requirement_id`、`revision`、`acs[]`、`change_open` |
| AC | N-N Case；N-N Issue；N-N Task | 稳定的 `AC-N`，删除不复用 |
| Task | 1 Requirement；N AC；N Commit；N Instance；N-N 依赖 | `service_id`、`validity`、`ac_ids`、`depends_on` |
| TestCase | 1 Requirement；N AC；N Issue；N Guard | `requirement_id`、`ac_ids[]`、`last_run`、`guards` |
| Issue | 1 Requirement；N AC；N Case；N Commit；N Instance | `detected_by`、`escaped_from`、`guards`、`fix` |
| Change | 1 Requirement；N Disposition | `change_id`、`approvals`、`dispositions[]`、`revision_after` |
| Release | N Requirement | `requirement_ids[]`、`approval`、`artifacts` |
| Run | 1 Flow 版本；1 Requirement 或 Task/Issue/Change/Release | `instance_id`、`engine_run_id`、`gate_results` |

关系只由产生事实的那一步写，且必须能双向回查。例如 `issue.detected_by.case_id` 与
`case.trace.issue_ids[]` 两侧都要存在；任何一侧缺失都是追溯缺口，而不是“下游补一下”。

### 5.2 权威源与派生

- 权威源：一实体一文件；关系和 revision 在实体文件内。
- 派生源：`index.yaml`、`traceability.yaml`、`requirements-tracker.yaml`、`dispatch-manifest.yaml` 由内核重建。
- 状态迁移只由内核命令执行并写事件；能力提交的只是“请求 + 证据”。
- 变更新增 `revision`，已完成任务冻结，受影响产物用 `successor` 承接；不修改历史字段。
- 用例 `status` 只表示生命周期；`last_run.result` 表示最近结果；freshness 同时校验结果时间、commit、AC revision 和 Profile 版本。

### 5.3 全局不变量

以下不变量由内核拥有，Profile 和 Rule Pack 只能增加约束，不能削弱：

| ID | 不变量 | 主要门禁 |
|---|---|---|
| I1 | 每条 AC 至少被一个 active 用例覆盖 | 设计 / 集成 / 发布 |
| I2 | 每个 active 用例有新鲜执行结果 | 集成 / 发布 |
| I3 | 每个关闭的 Issue 有守卫用例与修前/修后证据 | 修复 / 发布 |
| I4 | 每个 Task 单服务、有 AC、owner、DoD、估算 | 设计 |
| I5 | 每个 commit 有 Req/Task/Instance 归属 | 开发 |
| I6 | 每次 Run 映射到流程版本与能力绑定 | 全阶段 |
| I7 | 发布前无未验证的 Change | 发布 |
| I8 | 发布前无 stale 实体 | 发布 |

安全/性能规则即使被豁免，也不能让 I1–I8 变绿；反过来，Profile 可以定义比基线更严格的阻断规则。

### 5.4 内核接口与旧资产替换

内核提供库 API 和确定性 CLI（示例）：

```text
python3 -m closed_loop trace validate|index|derive|check|record-run|collect|select|metrics|orphans
python3 -m closed_loop issue new|triage|rca|fix|guard|close|check|list|status|index|handoff
python3 -m closed_loop change new|assess|approve|check
python3 -m closed_loop control check-preconditions|gate|apply-change|verify-change|dispatch|...
```

规则迁入内核时**直接替换旧入口**：旧脚本、旧命令、旧调用方在同一个改动中切换或删除，不保留转发层和双轨行为。skill 通过内核命令执行确定性检查，但关系规则和数据契约只属于内核。

## 6. 流程模型

### 6.1 定义

流程是节点 DAG，节点只引用能力契约：

```yaml
id: feature-delivery
version: 1
title: 特性交付
nodes:
  - id: design
    uses: design.service@1
    with:
      profile: service-design/backend
  - id: design-check
    uses: artifact.validate@1
    needs: [design]
    with:
      profile: service-design/backend
  - id: implement
    uses: code.implement@1
    needs: [design-check]
  - id: test
    uses: test.integration@1
    needs: [implement]
```

规则：

- `uses` 只能是已注册的能力契约引用（`id@version`）；写 skill 名会在校验阶段失败。
- `needs` 必须是流程内节点，依赖图必须无环。
- 阶段/分组只是元数据，不参与内核语义。
- 门禁、人工门、失败去向是流程的一部分，但不写具体规则内容。
- 流程定义不写 API key、模型名、skill 名、路径等部署信息；这些在 binding 和环境配置里。
- 同一能力在多个节点出现时，可以在节点级覆盖参数；实现选择仍在绑定层。

### 6.2 固定原语与业务编排

固定的是编排原语：节点、依赖、并行（运行器支持时）、条件/循环、门禁、人工门、重试、fan-out。业务可以：

- 增删阶段和节点，重新排列依赖；
- 选择该节点需要的 Profile 和 Rule Pack；
- 决定门禁位置、阻断级别和人工审批点；
- 替换能力实现，而不修改流程。

标准研发流程（需求→设计→开发→集成→修复→发布）作为默认流程模板提供，业务复制后修改；它不进入内核。

### 6.3 流程校验

校验至少包含：

1. 节点 ID 唯一，依赖存在且无环；
2. 每个 `uses` 在能力目录中可解析；
3. 每个被使用的契约在绑定表中有可用实现；
4. 引用的 Profile 存在且版本兼容；
5. 门禁引用的不变量、规则包和检查契约存在；
6. 不允许直接写具体实现名；与实现相关的字段只能在 binding 中；
7. 节点声明的输入能否由流程输入、上游输出或定义常量提供（按引擎能力做静态检查）。

## 7. 能力模型

### 7.1 能力契约

契约是版本化的数据，示例：

```yaml
id: design.service
version: 1
kind: propose              # propose | validate | execute | review | approve | derive
title: 服务设计
inputs:
  required: [requirement_id, ac_ids, profile]
  optional: [rule_packs, context_pack]
outputs:
  required: [artifact]
  optional: [rule_evidence, decisions]
evidence: [design_document, rule_evidence]
permissions: [read_workspace, write_artifact]
idempotent: false
failure_semantics: blocked_with_reason
```

- 输入中的 `profile` / `rule_packs` 由运行时按流程配置和项目策略解析为结构化 bundle 后传入。
- 能力实现不需要把“安全”“性能”规则写进自己的提示词；它消费 bundle。
- 输出必须带 `rule_evidence`（若适用规则有证据位），由内核校验覆盖完整性。
- `kind` 是编排/展示用的原语类别，不替代能力 ID；框架不根据 kind 猜测语义。

### 7.2 结果信封

所有适配器返回同一结构，避免每个实现自定义 YAML：

```yaml
status: succeeded        # succeeded | failed | blocked | needs_human
outputs: {...}
artifacts:
  - path: knowledge/designs/REQ-.../design.md
    artifact_type: service-design
    profile: service-design/backend
    version: "1.2"
evidence:
  - path: ...
    kind: design_document
findings: []             # 检查能力的输出；生成能力可以为空
diagnostics: []
next_actions: []
```

- 非 `succeeded` 不可继续；失败状态需携带原因，不允许用正常返回文本伪装失败。
- 能力可以写产物文件；实体状态、关系、证据登记由内核应用结果后写入。
- 生成能力返回的 findings 只作为参考，不作为通过证明；门禁需要独立绑定的检查能力。

### 7.3 绑定与适配器

```yaml
bindings:
  - capability: design.service@1
    adapter:
      type: skill
      name: sw-service-designer
  - capability: code.implement@1
    adapter:
      type: skill
      name: sw-tdd-agent
  - capability: release.approval@1
    adapter:
      type: human
```

- 适配器类型至少包括 `skill`、`command`/`script`、`review`/`model`、`human`。
- 绑定是部署配置，可包含模型、超时、权限、环境等运行参数；不能把实现名反向写进流程。
- 同一契约可以有多个实现；按策略选择或按顺序回退，替换实现只改绑定。
- 适配器声明自己支持的契约版本；运行时校验，不兼容直接拒绝。

## 8. 制品 Profile 与规范模型

### 8.1 Profile 是什么

Profile 是“一类制品长什么样、如何被机器读取、如何被检查”的版本化包。它在现有文档定义包基础上扩展：

```yaml
document_type: service-design
variant: backend
contract: sw.service-design
version: "2.0"

resources:
  template: template.md
  validator: validator.yaml
  gate: gate.yaml

# 新增
rule_packs:
  - design.functional@1
  - design.security@1
  - design.performance@1
evidence_slots:
  - technical_decisions
  - architecture_design
  - api_design
  - security_design
  - security_design.auth
  - security_design.data_protection
  - performance_design
```

- `template`：人读模板/编辑骨架。
- `validator` / `gate`：原有结构检查（替换现有 `document_contracts` 资源即可）。
- `rule_packs`：该制品必须满足的规则包。
- `evidence_slots`：规范模型暴露给规则和检查器的证据位；规则包要求的证据位必须被 Profile 声明，否则 Profile 加载失败。
- 后续可增加 `canonical_schema` 与 `extractor`，用于把自定义模板解析成规范模型。

### 8.2 模板、规范模型和关系

模板不是事实源。关系的唯一输入是规范模型：

```text
自定义模板（Markdown / Word / Gherkin ...）
        │ extractor（Profile 提供）
        ▼
规范模型：id, requirement_id, ac_ids, status, asset, last_run, ...
        │
        ├─ 关系引擎：AC ↔ TC ↔ ISS ↔ CHG
        └─ 通用检查：覆盖、绑定、freshness
```

- 关系引擎只认规范字段，不解析章节标题、表格布局或模板措辞。
- 用例模板必须能提取出 `requirement_id`、`ac_ids`、`level`、`asset`、`last_run` 等规范字段；否则该模板不能进入自动追溯。
- 设计模板同理：AC、决策、接口、数据模型、证据位必须落到规范模型；纯自由文本模板只能人工评审。
- 自定义模板 = 新 Profile / variant。业务选择自己的 Profile，不需要改流程、内核或规则引擎。

### 8.3 模板相关检查的归属

- 体积、章节存在、字段格式、必填证据位等结构检查：Profile 拥有，由 schema/template 派生。
- 模板相关的语义检查：Profile 拥有或选择，作为检查契约实现；例如“安全设计章节必须包含认证、授权、输入校验、数据保护”。
- 与模板无关的检查：内核或共享规则包拥有；例如 AC 覆盖、证据新鲜、revision 一致。
- Profile 版本、模板哈希、规范模型哈希写入制品和检查结果。Profile 升级后，旧制品按 change/freshness 机制重新校验或标记 stale，不静默沿用旧结论。

## 9. Rule Pack

### 9.1 规则模型

```yaml
id: design.security
version: 1
title: 安全设计基线
applies_to: [service-design]
rules:
  - id: SEC-DESIGN-AUTH-01
    statement: 外部可访问端点必须声明认证、授权方案及证据
    severity: error
    applies_when:
      exposure: [public, partner]
    evidence_slots:
      - security_design.auth
      - api_design.auth_scheme
    verify:
      - check.design.authz@1
      - review.security@1
    guidance: 至少说明认证方式、授权粒度、失败行为和密钥管理。
  - id: SEC-DESIGN-DATA-02
    statement: PII、凭证必须说明传输和存储加密方式
    severity: error
    evidence_slots:
      - security_design.data_protection
    verify: [check.design.data-protection@1]
```

| 字段 | 语义 |
|---|---|
| `id` | 规则稳定 ID；变更语义需要新版本或新 ID |
| `statement` | “必须满足什么”，不写由谁检查 |
| `severity` | `error` / `warning` / `info`；是否阻断由 policy 决定 |
| `applies_when` | 适用条件，从规范模型/上下文取值；无法求值不能默认“不适用” |
| `evidence_slots` | 规范模型中必须存在的证据位 |
| `verify` | 引用的检查契约；不写 skill、脚本或模型名 |
| `guidance` | 给生成和评审的指导，非阻断内容 |

规则包是安全、功能、性能等维度的承载体，但框架不内置这些枚举；它们只是业务/领域包。

### 9.2 分层与组合

- 解析顺序沿用“项目 > 用户 > 领域/内置”，Profile 可以追加或收紧规则包。
- 同名 Rule Pack 的版本冲突必须显式解决；内核不静默选择。
- 基线规则不能被项目静默删除；只能通过 Profile 变体、显式豁免或换基线（需人工批准）处理。
- 规则包可以引用共享检查契约，禁止直接依赖 skill。
- 规则可以拆成多个包，例如 `design.security`、`design.performance`、`design.functional`；规则 ID 全局唯一（同名 ID 在组合时报错）。

### 9.3 规则与检查解耦

```text
Rule Pack ── 引用 contract ──▶ Check Contract ◀── 绑定 ── Check Adapter（脚本/模型/人工）
   │                                  │
   └──────── evidence_slots ──────────┴──── findings ─────▶ 内核门禁
```

- 规则只决定“检查什么、什么条件下适用、需要什么证据”。
- 检查契约只定义“输入、输出 findings、证据语义”。
- 检查适配器决定“怎么检查”：静态分析、脚本、模型评审、人工签字。
- 同一规则可由多个检查器实现；同一检查器可服务多条规则。
- 生成能力可以消费规则 bundle 并提交规则覆盖追溯；但门禁只接受独立检查器或人工证据给出的 findings（内置结构检查除外）。
- 规则变更若只是适用性、阈值、证据位变化，不需要改检查器；只有新增检查契约/检查逻辑时才需要新插件。

### 9.4 适用性、豁免与生命周期

- 判为不适用必须有可追溯条件；selector 缺值不能默认跳过，应报阻塞/未知。
- 豁免记录为独立对象：规则 ID、制品、范围、理由、批准人、生效/过期时间；过期后重新进入门禁。
- 规则包版本升级通过变更闭环传播：影响旧制品时标记需要重检/stale，不静默沿用旧 PASS。
- 规则的 warning/info 只报告，不作为阻断；但要计入报告，避免“规则存在但无人看”。

## 10. 门禁与检查

### 10.1 检查分类

| 检查类别 | 谁拥有 | 是否依赖模板 | 例子 |
|---|---|---|---|
| 文件/元数据/证据新鲜度 | 内核 | 否 | 文件存在、commit 存在、结果未过期 |
| Profile 结构检查 | Profile | 是 | 必填章节、字段 schema、无占位符 |
| 全局关系不变量 | 内核 | 否 | AC 覆盖、Issue 守卫、revision 一致 |
| 领域规则检查 | Rule Pack + Check Contract | 通常否（读规范模型） | 外部端点必须鉴权、关键路径有延迟预算 |
| 人工判断 | Human | 可配置 | 风险接受、发布批准、豁免 |

### 10.2 Finding 与门禁判定

```yaml
rule_id: SEC-DESIGN-AUTH-01
check: check.design.authz@1
status: pass               # pass | fail
severity: error
evidence:
  - knowledge/designs/.../design.md#security_design.auth
message: 已声明 OAuth2 + 基于角色的授权边界
checker: script:authz-model-check
checked_at: 2026-12-16T08:00:00Z
```

门禁算法：

1. 加载 Profile、Rule Pack、全局不变量、检查契约和当前制品版本。
2. 确定规则适用性；缺 selector 证据时阻塞，不默认跳过。
3. 对每条适用规则，收集所有要求的检查结果；没有独立检查结果即 unverified。
4. 检查证据位是否存在且新鲜；缺证据即失败。
5. 豁免只对有权限的批准人有效，且未过期；豁免不使全局不变量通过。
6. severity 达到阻断级别的失败/unverified 使门禁 FAIL；warning 报告但不阻断。
7. 生成器自报的 completed 永远不能替代上述事实。

门禁输出包含每个失败的具体原因、被违反的规则/不变量、缺失证据、需要的动作和复查位置，不能只给 PASS/FAIL。

## 11. 运行模型

- Run 记录：流程 ID/版本、输入、实例 ID、能力绑定快照、每节点状态、产物/证据/findings、门禁结果、引擎状态。
- 运行器职责：解析流程和绑定、注入 Profile/Rule Pack bundle、调用适配器、校验结果信封、交给内核、轮询/处置失败、释放锁。
- 运行器不是规则裁判：它只执行门禁命令/不变量校验；不得根据自然语言“看起来没问题”继续。
- 引擎适配：
  - **DSH adapter**：把流程编译为 DSH SOP 模板，能力适配器变成对应任务/prompt，人工门变成 `human` 节点；DSH 只负责执行，只读取同一份流程/契约/绑定。DSH 宿主的 `sop_template` / `sop_run` 只暴露给宿主内的 agent，因此内核通过 **host bridge** 边界提交已编译模板；桥接命令负责 `sop_template preview/create` 和 `sop_run start/get`，协议见 [framework/pipeline/adapters/README.md](../framework/pipeline/adapters/README.md)。
  - **本地 adapter**：执行顺序 DAG，使用 `command` 适配器，支持 `params`、节点重试，适合测试、无 DSH 环境和确定性工具链；它和 DSH 适配器、调度器、服务锁都位于 `closed_loop_runtime`，内核不导入运行态。
  - **桥接 adapter**：任何引擎都可以按同一 JSON stdin/stdout 协议接入；支持同步返回终态，也支持返回 `running + engine_run_id` 供调度器轮询。检查契约的适配器执行也在运行态，内核只根据 findings 做规则/门禁判定。
  - 调度器按引擎名记录运行、持有服务锁、轮询并释放锁；`schedule` 命令负责实例调度，`schedule change` 只按 CHG 的受影响实体启动复跑。
  - 引擎在创建运行前声明支持范围：本地引擎只接受只含单个 `uses`（`command`/`script`）的节点；需要 `instruction`、`checks` 或人工门的流程必须交给 DSH 等 agent 引擎，不能静默降级。
  - 未来其他引擎适配同一流程定义，不修改定义。
- 失败语义：节点返回 `failed/blocked/needs_human` 时运行停止或进入流程定义的失败去向；正常返回文本不表示成功。
- 幂等：带副作用的节点需要幂等键（流程、节点、输入/变更标识）；重试由运行器控制，能力实现必须能从持久化状态恢复。
- 服务锁：`knowledge/pipeline/locks.yaml` 是派生锁视图，由内核原子读改写；同一服务同一时刻只允许一个 queued/running 实例。锁有 TTL 和心跳，过期可由调度器回收。锁的持有者是运行实例，不是 skill 或某个 agent。
- 变更重跑：`apply-change` 后，内核从受影响 AC/任务/用例/Issue 和 dispositions 推导复跑集（design/dev/verify/fix 各实体）。`verify-change` 要求每个复跑项都有在该变更应用之后成功的运行记录，不能直接复用旧证据。

## 12. 目录与打包

目标布局（实现分阶段迁移）：

framework/                      # 独立框架子项目（可独立发布）
  kernel/closed_loop/           # 内核：模型、定义解析、规则/门禁、流程校验、运行记录契约、CLI
    builtin/                    # 固定编排原语、基线能力契约
  runtime/closed_loop_runtime/  # 运行态：调度、服务锁、引擎适配、本地 runner、运行注册表、CLI
  contracts/document_contracts/ # Profile 与文档契约
  pipeline/                     # 项目控制面模板：流程定义、绑定、policy、运行状态
    flows/                      # 引擎无关 Flow DSL
    adapters/                   # 引擎适配器（DSH 编译）
    bindings.yaml
    policy.yaml
  install.py                    # 框架安装器
  tests/                        # 框架测试
knowledge/
  templates/                    # 项目级 Profile 覆盖（沿用 document_contracts）
  rules/                        # 项目级 Rule Pack
  ...                           # 实体、证据、运行
skills/                         # 只保留领域提示词、参考资料、薄适配器
docs/
```

- `closed_loop` 无 skill 依赖，也不导入 `closed_loop_runtime`；`document_contracts` 继续作为 Profile 的结构验证层，可由内核引用。运行态单向依赖内核。
- 能力/流程/规则/制品定义的解析采用与文档定义相同的分层原则；项目只覆盖差异。
- 安装时内核、运行态与所需适配器可分开安装；不要求安装所有 skill 才能运行框架。`install.py` / `package.py` 默认只安装 `pipeline/bindings.yaml` 引用的技能适配器加 bootstrap 技能，`--adapters` 可选显式子集，`--all-skills` 才安装全部；内核作为 `harness-closed-loop` 与 `harness-document-contracts` wheel 安装，运行态作为 `harness-closed-loop-runtime` wheel 安装，安装记录写入已选适配器列表。

## 13. 实施顺序

| 阶段 | 内容 | 完成标准 |
|---|---|---|
| P0（已完成） | 设计文档；独立 `closed_loop` 契约、流程校验、规则引擎、Profile 元数据、最小本地运行器 | 框架测试通过；无 skill 依赖 |
| P1（已完成） | trace/issue/change/pipeline 的确定性规则直接迁入内核；删除旧脚本、旧命令、旧调用方式 | 旧入口不存在；调用方全部切到内核命令；关系不变量测试通过 |
| P1.5（已完成） | 用 CHG/revision/dispositions 模型替换旧 phase 变更模型，更新 `sw-change-propagator` | 旧阶段变更命令和模型删除，只保留一套变更语义 |
| P2（已完成） | 文档定义升级为 Profile；安全/功能/性能规则迁到 Rule Pack；建立检查契约和 finding | requirements/feature-design/service-design/e2e/plan 补齐 evidence_slots（service-design 变体继承 default；document-project 模板为动态 Handlebars，无稳定 section）；service-design 1.1 与 requirements/feature-design/e2e 的领域规则迁入内置 Rule Pack；检查契约、可变检查适配器、section 证据提取均可用 |
| P3（已完成） | `pipeline` 模板改为流程定义 + 能力绑定；移除模板/policy 中的 skill 名 | `framework/pipeline/flows/*.yaml` 为引擎无关 Flow DSL，无 skill/DSH 字段；能力契约与绑定驱动实现；`framework/pipeline/adapters/dsh.py` 编译为 DSH YAML 模板 |
| P4（已完成） | 接 DSH 适配、服务锁、调度和变更重跑 | `framework/runtime/closed_loop_runtime/engines.py` 提供本地与桥接引擎，`framework/runtime/closed_loop_runtime/scheduler.py` 按运行注册表、服务锁和引擎轮询调度，`framework/pipeline/adapters/dsh.py` 是 DSH 编译+桥接适配器；`framework/kernel/closed_loop/rerun.py` 从 CHG 推导复跑并强制 `verify-change` 有新运行证据；DSH 与本地运行器共享同一份流程/契约/绑定 |
| P5（已完成） | 打包分发、安装脚本 | `install.py`/`package.py` 始终安装内核 wheel，默认只安装绑定的能力适配器和 bootstrap 技能；`--adapters`/`--all-skills`/`--minimal` 可选集合；Agent 模板与 OpenCode 副本跟随选择；安装记录包含适配器；升级清理旧 `pipeline/pipeline.py`、旧导出器与旧 JSON 模板，不再安装旧闭包脚本 |
| P6（已完成） | 内核/运行态边界收口 | `closed_loop` 只保留定义校验、流程环检测、实体一致性、可追溯性、规则/门禁与运行记录契约；调度、服务锁、引擎适配、本地 runner、检查适配器执行与运行注册表迁入 `closed_loop_runtime`；安装为内核 wheel + runtime wheel + 所需能力适配器 |
| P7（已完成） | 仓库内框架/技能包隔离 | 框架迁入 `framework/`：`kernel/closed_loop`、`runtime/closed_loop_runtime`、`contracts/document_contracts`、`pipeline/`、独立 `install.py` 与 `tests/`；三包各有 pyproject；根安装器只组合技能适配器与框架安装；独立发行物可单独构建 |

不保留旧 CLI、旧数据模型或旧目录的兼容承诺；切换直接完成，旧实现同批次删除。

P7 后的源码布局：

```text
framework/
  kernel/pyproject.toml + closed_loop/
  runtime/pyproject.toml + closed_loop_runtime/
  contracts/pyproject.toml + document_contracts/
  pipeline/
  install.py
  tests/
skills/ agents/ hooks/        # 技能适配包与平台接入
install.py / package.py       # 技能包安装与组合分发
```

P6 后的安装形态：

```text
kernel wheel + document-contracts wheel       # 必装
runtime wheel                                 # 调度/锁/引擎适配器
pipeline/                                     # 项目控制面与引擎适配器
selected skill adapters + bootstrap skills    # 按绑定/显式选择安装
.harness/installation.json                    # 记录版本、平台、适配器
```

默认适配器集合从 `pipeline/bindings.yaml` 计算，而不是按 `skills/` 目录总数
安装。新增或替换适配器只改变绑定和安装集合，不改变内核或流程定义。

## 14. 测试与验收

- **契约测试**：能力契约、流程、Profile、Rule Pack、Finding、Run 的加载/拒绝/版本兼容。
- **解耦测试**：
  - 流程不包含 skill 名也能校验和运行；
  - 替换同一能力的两个绑定，流程不变、产物变化；
  - 自定义模板 Profile 不改内核即可通过结构校验；
  - 模板相关规则只在 Profile/Rule Pack 中，新增模板不修改关系引擎；
  - 规则包引用的检查契约可换实现，规则定义不变；
  - 任何 Profile/Rule Pack 都不能削弱全局不变量。
- **关系不变量测试**：AC 覆盖、用例结果、Issue 守卫、变更处置的负例必须失败。
- **替换完整性测试**：旧脚本、旧命令和旧调用点不再存在；调用方全部指向内核命令。
- **运行安全**：schema 校验失败、未知绑定、超时、检查器缺失、finding 缺失都不能被当成功。

## 15. 风险与待决

| 风险 | 影响 | 应对 |
|---|---|---|
| 规则数量膨胀、低价值阻断 | 流程变慢、绕行 | 只用 error 放真正必须验证的条目；指导类放 guidance/knowledge |
| 自定义模板无法提取规范模型 | 无法自动追溯 | Profile 必须提供 extractor/schema；不支持则降级为人工评审并明确标记 |
| 语义检查不稳定 | 门禁抖动 | 确定性检查优先；模型检查要求证据与版本，必要时人工复核 |
| 豁免滥用 | 风险沉积 | 限定范围/期限/批准人，过期自动失效，发布时汇总 |
| 旧新实现并存漂移 | 同一事实出现两套结论 | 每个能力迁入内核时同批次删除旧脚本与旧入口，不做兼容壳 |
| 规则与 Profile 版本组合爆炸 | 难维护 | 规则包主版本 + Profile 固定引用；变更走统一 revision/stale 流程 |
| 运行引擎能力差异 | DSH 与本地行为不一致 | 流程定义引擎无关；运行器能力作为可校验的 adapter 特性，不支持即拒绝而非静默降级 |

待决问题：

1. 规范模型是否全部使用 YAML/JSON 结构，还是允许 Markdown frontmatter 作为一等输入；建议前者为权威、后者由 extractor 产生。
2. Rule Pack 的项目级覆盖是“追加 + 收紧”还是允许同 ID 新版本替换；当前按追加且冲突显式失败设计。
3. 非 DSH 运行器的问题已定：内核提供独立的引擎无关调度器，本地引擎负责顺序执行 `command`/`script` 节点，DSH 引擎通过宿主桥接处理 agent/人工节点；所有引擎共用运行注册表和服务锁。
4. 豁免的审批权限如何与现有 owner/approver 模型统一。

## 16. 第一阶段实现范围（P0，已完成）

1. 新增 `closed_loop` 包：能力契约、流程定义、绑定、Profile 元数据、Rule Pack 的加载和校验。
2. 流程校验：依赖图、能力契约存在性、绑定覆盖、禁止未注册实现名。
3. 最小本地运行器：顺序执行，命令适配器通过 JSON stdin/stdout 交互，记录 run YAML；用于验证流程与实现解耦。
4. 规则引擎：规则适用性、证据位、检查结果、豁免的评估与门禁结果；缺检查结果必须阻塞。
5. Profile 指向 Rule Pack 的证据位兼容校验；继续复用 `document_contracts` 的结构校验。
6. 测试覆盖上述行为，并提供运行命令示例。

P1 已完成直接替换：`traceability`、`issue`、`change` 与 pipeline 控制面已迁入
`closed_loop`（[traceability.py](../framework/kernel/closed_loop/traceability.py)、[issues.py](../framework/kernel/closed_loop/issues.py)、
[changes.py](../framework/kernel/closed_loop/changes.py)、[control.py](../framework/kernel/closed_loop/control.py)），旧 skill 脚本、根目录
`change.py` 和 `pipeline/pipeline.py` 已删除。P1.5 已将旧 phase 变更模型替换为 CHG / revision /
dispositions 模型，`sw-change-propagator` 已按新模型重写。

当前可执行命令（定义文件均可用文件或目录传入；以下路径为示例，按项目实际定义替换）：

```bash
# 校验流程：能力契约、依赖、绑定
python3 -m closed_loop validate-flow \
  --workflow pipeline/flows/feature.yaml \
  --capabilities pipeline/capabilities.yaml \
  --bindings pipeline/bindings.yaml --json

# 用本地命令适配器顺序执行流程；skill/human 适配器由 DSH 等引擎执行
python3 -m closed_loop_runtime run \
  --workflow pipeline/flows/feature.yaml \
  --capabilities pipeline/capabilities.yaml \
  --bindings pipeline/bindings.yaml \
  --workspace . --run-id run-001 --json

# 按 Profile 的规则包评估规范模型
python3 -m closed_loop evaluate-rules \
  --rules knowledge/rules \
  --data knowledge/artifacts/design-model.yaml \
  --findings knowledge/artifacts/design-findings.yaml --json

# 校验 Profile 引用的规则包和证据位
python3 -m closed_loop validate-profile \
  --document-type service-design --variant backend \
  --root project=knowledge/templates \
  --root builtin=skills/sw-service-designer/references/document-definitions \
  --rules knowledge/rules --json

# 调度：启动一个流程实例（本地引擎或 DSH 宿主桥接）
python3 -m closed_loop_runtime schedule start --flow-id sw-develop \
  --params '{"requirement_id":"REQ-...","task_id":"TASK-..."}' \
  --services order-service --engine dsh \
  --engine-command '<host-bridge-command>' --json

# 调度：为就绪任务启动 dev 运行；或为已应用的变更启动复跑
python3 -m closed_loop_runtime schedule tasks --requirement REQ-... --engine dsh \
  --engine-command '<host-bridge-command>' --json
python3 -m closed_loop_runtime schedule change --change CHG-... --engine dsh \
  --engine-command '<host-bridge-command>' --json

# 查看运行注册表与活动服务锁
python3 -m closed_loop_runtime schedule status --json
python3 -m closed_loop_runtime lock status --json
```

本地运行器只执行 `command` / `script` 适配器；`skill`、`model`、`human` 的绑定需要 DSH 等引擎执行：DSH 适配器把流程编译为 SOP 模板，通过 host bridge 交给宿主注册和运行，再用引擎返回的 `engine_run_id` 轮询。`closed_loop`、`document_contracts` 与 `closed_loop_runtime` 作为 machine layer wheel 安装：内核命令（`trace` / `issue` / 规则 / 门禁）与运行态命令（`run` / `schedule` / `lock`）分属两个入口；能力适配器按绑定选择安装，安装记录写入所选适配器。

后续不再保留旧实现：每个能力迁入内核时同步删除旧脚本和旧调用方式，不做兼容壳或双轨切换。
