# 文档定义包与分级解析

文档资源由统一解析器按以下优先级查找：

```text
项目级：{project-root}/knowledge/templates/
用户级：{user-context-root}/templates/
Skill 内置：skills/<owner-skill>/references/document-definitions/
```

优先级从高到低。每个资源单独回退：项目或用户层可以只覆盖模板、门禁或验证器，未声明的资源继续继承下一层。一个完整的解析结果必须有可用模板；门禁和验证器可以缺省，因此覆盖层可以只声明需要替换的资源。

文档定义与文档产物分离：定义包只负责模板、门禁和验证器；正式需求/设计文档等文档产物写入 `knowledge/` 下对应的工作流目录，定义包放在 `knowledge/templates/`（项目级），长期可复用的 ADR、契约、模式和经验沉淀在 `knowledge/`。不要把源码仓库放进 `knowledge/` 或 `_context/`，源码统一位于 `services/`。

## 安装位置

机器层以 pip 包安装到执行安装命令的 Python 环境，不会写入工作区目录。安装完成后：

- `harness-document-contracts` 提供 `document_contracts`：`python3 -m document_contracts resolve|validate ...`。
- `harness-closed-loop` 提供内核 `closed_loop`：`python3 -m closed_loop ...`（校验、trace、issue、规则、门禁、变更闭合）。
- `harness-closed-loop-runtime` 提供运行态 `closed_loop_runtime`：`python3 -m closed_loop_runtime ...`（调度、锁、本地 runner、引擎适配、检查适配器执行）。
- hooks 用同一解释器 `import document_contracts`；skills 用同一解释器执行内核与运行态命令。安装时运行 `python3 package.py ...` 的解释器必须与之后使用的 `python3` 一致。
- 运行时依赖 `PyYAML>=6.0` 会在安装前检查，缺失时自动安装。

系统 Python 受 PEP 668（externally managed）限制时，安装会失败并给出提示：使用虚拟环境，或显式传 `--break-system-packages`。

```bash
python3 package.py init --target <dir> --break-system-packages
python3 -m pip uninstall harness-document-contracts harness-closed-loop harness-closed-loop-runtime   # 卸载
```

旧版本安装曾在工作区根目录留下 `document_contracts/` 文件夹；升级后可安全删除，不影响 pip 安装的版本。

## 定义包目录

```text
templates/{document-type}/{variant}/
├── manifest.yaml
├── template.md       # 必选
├── gate.yaml         # 可选
└── validator.yaml    # 可选
```

当前实现支持的文档类型由调用方传入，例如：

```text
requirements/default
requirements/fintech
service-design/backend
feature-design/default
```

当前内置定义包位置：

| Skill | 文档类型 | 可用 variant |
|---|---|---|
| `sw-requirements-clarifier` | `requirements` | `default`、`fintech`、`ecommerce`、`internal-tools` |
| `sw-feature-designer` | `feature-design` | `default` |
| `sw-service-designer` | `service-design` | `default`、`backend`、`frontend`、`bff`、`data-pipeline` |
| `sw-e2e-designer` | `e2e` | `default` |
| `sw-strategic-planner` | `plan` | `default` |
| `sw-document-project` | `project-overview`、`project-index`、`source-tree`、`deep-dive` | `default` |

这些定义包分别位于对应 Skill 的 `references/document-definitions/` 下。新增 variant 只需新增目录和 manifest，不需要修改解析器。

`variant` 精确匹配失败时，在同一层回退到 `default`，然后才进入下一层。

## manifest.yaml

```yaml
document_type: requirements
variant: fintech
contract: sw.requirements
version: "1.0"

resources:
  template: template.md
  gate: gate.yaml
  validator: validator.yaml
```

资源默认采用 `replace`。显式禁用下层资源：

```yaml
resources:
  gate:
    mode: disabled
```

自定义资源已声明但文件不存在时，解析器会失败，不会静默回退到内置资源。

## Profile 扩展字段

文档定义同时可作为闭环框架的 **Artifact Profile**。在 manifest 中可选声明：

```yaml
rule_packs:
  - design.security@1
  - design.functional@1
  - design.performance@1
evidence_slots:
  - security_design
  - performance_design
```

- `rule_packs`：该制品必须评估的规则包引用（`id@version`）。分层解析时按优先级合并；高层声明同名规则包的其他版本时，以高层版本为准。
- `evidence_slots`：Profile 暴露给规则和检查器的规范模型证据位；各层并集继承。规则包要求的证据位必须被 Profile 声明，否则 `closed_loop validate-profile` 报 `unknown_evidence_slot`。
- 字段在 `DocumentDefinition` 上以元组暴露；未声明的旧定义保持空元组，行为不变。
- 规则包与证据位的兼容校验由 `python3 -m closed_loop validate-profile` 完成，模板/validator/gate 的分层解析仍由本包负责。

### 内置 Rule Pack 与检查契约

框架内置规则包与检查契约位于 `framework/kernel/closed_loop/builtin/`：

- `rules/design.yaml`：`design.security@1`、`design.functional@1`、`design.performance@1`；
- `rules/feature.yaml`：`feature.functional@1`；
- `rules/e2e.yaml`：`e2e.functional@1`、`e2e.performance@1`；
- `rules/requirements.yaml`：`requirements.functional@1`；
- `checks.yaml`：`check.evidence@1`、`check.design.*@1`、`check.feature.functional@1`、
  `check.e2e.functional@1`、`check.e2e.performance@1`、`check.requirements.functional@1`。

Profile 选择对应文档类型的规则包：

| 文档类型 | 默认 Profile 的规则包 |
|---|---|
| `requirements`（各业务变体） | `requirements.functional@1` |
| `feature-design` | `feature.functional@1` |
| `service-design`（版本 1.1） | `design.functional@1`、`design.security@1`、`design.performance@1` |
| `e2e` | `e2e.functional@1`、`e2e.performance@1` |

`service-design` 的 Profile（版本 1.1）同时声明了稳定的 section 证据位：

```yaml
evidence_slots: [technical_decisions, architecture_design, api_design,
                 state_management, error_handling, security_design,
                 performance_design, unit_test_design, api_test_design]
```

Profile 校验会自动加载内置规则包和检查契约；项目/用户规则用 `--rules` 追加，同名 `id@version` 可覆盖内置定义。Markdown 证据由稳定 `section-id` 提取，不解析标题或版式：

```bash
python3 -m closed_loop validate-profile \
  --document-type service-design --variant backend \
  --root skill=./skills/sw-service-designer/references/document-definitions

python3 -m closed_loop extract --document ./knowledge/designs/REQ-.../services/svc/design.md

python3 -m closed_loop evaluate-rules --include-builtin \
  --artifact-type service-design \
  --document ./knowledge/designs/REQ-.../services/svc/design.md \
  --findings findings.yaml
```

`evaluate-rules` 缺 findings 时，引用语义检查契约的规则会保持 `unverified` 并使门禁失败；`check.evidence@1` 由框架直接求值。

### 检查契约适配器

检查契约到实现的绑定与能力绑定分开：

```yaml
check_bindings:
  - contract: check.design.security@1
    adapter:
      type: command
      command: [python3, scripts/review-security.py]
```

```bash
python3 -m closed_loop_runtime evaluate-rules --include-builtin \
  --artifact-type service-design \
  --document design.md \
  --check-bindings check-bindings.yaml --json
```

运行态 `closed_loop_runtime` 执行 `command`/`script` 检查适配器；`skill`/`model`/`human` 由对应引擎适配器执行。
适配器失败、超时或输出格式错误时，会为相关规则生成失败 finding，而不是让规则静默通过。检查器返回
`{"findings": [{"rule_id": ..., "status": "pass|fail", ...}]}`；同一契约一次接收该契约需要的全部规则，但必须逐规则返回结论。

模板相关的结构检查仍在 `validator.yaml` / `gate.yaml`；领域规则（安全、功能、性能等）由 Rule Pack 承载，见 [closed-loop-framework.md](closed-loop-framework.md)。

## 配置用户级上下文

```yaml
sw:
  document_contracts:
    user_context_root: "../shared-harness-context"
```

相对路径相对于项目根目录解析。项目级模板根目录固定为 `knowledge/templates`；用户级模板根目录为 `{user_context_root}/templates`。

## 解析和验证

```bash
python3 -m document_contracts resolve \
  --document-type requirements \
  --variant fintech \
  --root project=./knowledge/templates \
  --root user=../shared-harness-context/templates \
  --root skill=./skills/sw-requirements-clarifier/references/document-definitions

python3 -m document_contracts validate \
  --document-type requirements \
  --variant fintech \
  --document ./knowledge/requirements/REQ-001/requirement.md \
  --project-root . \
  --root project=./knowledge/templates \
  --root user=../shared-harness-context/templates \
  --root skill=./skills/sw-requirements-clarifier/references/document-definitions
```

`--project-root` 供 `traceability` 规则定位工作区；不传时默认当前目录。

## 规则类型

`gate.yaml` / `validator.yaml` 支持以下规则：

| type | 字段 | 语义 |
|------|------|------|
| `required_frontmatter` | `fields` | 必填 frontmatter |
| `required_sections` | `sections` | 必填 section（稳定 ID） |
| `non_empty_sections` | `sections` | section 非空 |
| `min_section_length` | `minimum`、`sections` | section 最小长度 |
| `contains` | `pattern`、`target` | 文档必须匹配正则 |
| `no_placeholders` | `pattern` | 禁止未解析占位符 |
| `traceability` | `gates`、`report`、`max_age_hours`、`requirement_id` | 读取 `knowledge/requirements/{id}/traceability.yaml`，要求指定门禁为 PASS、报告新鲜 |

`traceability` 规则示例：

```yaml
rules:
  - id: design.traceability
    type: traceability
    severity: error
    gates: [ac_coverage, execution]
    report: knowledge/requirements/{requirement_id}/traceability.yaml
    max_age_hours: 24
```

需求 ID 的解析顺序：`requirement_id` 规则字段 → 文档 frontmatter 的
`requirement_id` → 正文中的 `REQ-YYYYMMDD-NNN` → `context.requirement_id`。
规则在缺少 `context.project_root` 时按声明 severity 报错，不会静默跳过。

模板可以使用稳定的 section ID，避免验证器依赖标题或章节编号：

```markdown
---
document_type: requirements
contract: sw.requirements
contract_version: "1.0"
---

<!-- section-id: acceptance_criteria -->
## 成功标准
```

文档身份元数据和稳定 section ID 都是契约的一部分。没有 section ID 的受结构规则约束的文档不通过验证；标题只是展示文本，不能作为契约字段。

## Python API

```python
from document_contracts import DefinitionResolver, DocumentValidator, ResourceRoot

definition = DefinitionResolver([
    ResourceRoot("project", project_templates),
    ResourceRoot("user", user_templates),
    ResourceRoot("skill", builtin_templates),
]).resolve("requirements", "fintech")

result = DocumentValidator().validate(
    definition,
    document_path,
    context={"project_root": project_root, "requirement_id": "REQ-20261213-001"},
)
```

解析结果包含每个资源的实际来源，便于诊断模板覆盖和验证规则继承问题。

## 独立运行与组合运行

每个产出 Skill 都可以只使用自己的内置定义包独立生成文档；组合运行时，上游文档通过契约身份和稳定 section ID 被下游消费：

```text
sw.requirements → sw.feature-design → sw.service-design → sw.e2e
        └──────────────────────────────→ sw.plan
```

`sw-grill-docs` 是横向审查消费者，不拥有上述文档的模板；`sw-controller` 只负责编排和汇总，不跨 Skill 读取内部资源。
