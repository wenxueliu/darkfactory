# 配置参考 (Configuration)

> **初次接触？** 先看 [README.md](../README.md) 和 [quickstart.md](quickstart.md)。本文是黑灯工厂所有可配置项的完整参考，覆盖 Config YAML、业务领域模板和场景示例。

---

## 配置项总表

以下配置项在 `_context/config.yaml` 和 `_context/config.user.yaml` 中设置：

| Key | Default | Description |
|-----|---------|-------------|
| `worktree_base` | `{project-root}/.worktree` | Worktree 目录位置 |
| `min_iteration_before_human` | 3 | AI 自主迭代几次后升级到人工 |
| `enabled_reviewers` | `security,logic,performance` | 启用的审查类型 |
| `knowledge_base_auto_update` | `true` | 开发完成后自动更新知识库 |
| `merge_strategy` | `merge` | Worktree 合并策略 |
| `document_output_language` | `Chinese` | Agent 通信和文档输出语言 |
| `communication_language` | `Chinese` | Human-Agent 交互语言 |
| `supported_languages` | `*` (auto-detect) | 目标编程语言列表，`*` 表示自动检测 |
| `business_domain` | `general` | 业务领域标记，驱动模板选择 + Reviewer 策略 + 门禁严格度。支持: `general`, `fintech`, `ecommerce`, `internal-tools`, `java-springboot-enterprise` |
| `kb.freshness.confidence_decay.observed` | 60 | observed 来源衰减：每 N 天 -1 confidence |
| `kb.freshness.confidence_decay.inferred` | 30 | inferred 来源衰减：每 N 天 -1 confidence |
| `kb.freshness.confidence_decay.cross-model` | 30 | cross-model 来源衰减：每 N 天 -1 confidence |
| `kb.freshness.confidence_decay.user-stated` | 0 | user-stated 不衰减（人类知识稳定） |
| `kb.freshness.stale_threshold_days` | 90 | 超过此天数 + effective confidence ≤5 即标记 stale |
| `kb.freshness.auto_expire_days` | 365 | 超过此天数标记为 expired，触发审查 |
| `sw.document_contracts.user_context_root` | (空) | 用户级文档定义包根目录；项目级资源优先于用户级，用户级优先于 Skill 内置 |

---

## 工作区目录约定

以下边界是所有项目的固定约定，不通过“单体/微服务”模式开关切换：

| 目录 | 约定 |
|------|------|
| `services/{repository-name}/` | 用户放入的独立源码仓库；每个直接子目录都是一个服务单元，一个仓库也按同一流程处理 |
| `knowledge/` | 项目知识与工作流状态：企业级 `decisions/`、`patterns/`、`lessons/`、`contracts/`，以及 `domains/`、`services/{service-id}/` 和需求、任务、审查、注册表等状态文件 |
| `_context/` | 项目配置（`config.yaml`、`config.user.yaml`），不存放业务源码、项目知识或流程状态 |
| `knowledge/service-registry.yaml` | 从 `services/` 自动生成的服务注册表 |

初始化后如果 `services/` 没有至少一个可识别的 Git 仓库，控制器会阻塞后续需求处理。完整的目录关系见 [architecture.md](architecture.md#工作区边界)，知识库维护规则见 [knowledge-base.md](knowledge-base.md)。

---

## 业务领域模板

不同业务领域使用不同的需求模板。通过 `business_domain` 配置自动切换：

| business_domain | 需求模板 | 特点 |
|-----------------|---------|------|
| `general` | `requirements/default` | 通用需求结构，适用大多数场景 |
| `fintech` | `requirements/fintech` | 增加合规/监管/审计追踪/交易一致性/SLA 章节 |
| `ecommerce` | `requirements/ecommerce` | 增加用户旅程/转化指标/支付结算/A/B 测试/库存状态机 |
| `internal-tools` | `requirements/internal-tools` | 简化版，减少 ceremony，专注集成点和运维手册 |

**新增业务领域：** 在对应 Skill 的 `references/document-definitions/{document-type}/{variant}/` 中创建定义包；项目专属场景放在 `knowledge/templates/{document-type}/{variant}/`。详细规则见 [document-contracts.md](document-contracts.md)。

## 文档定义包定制

项目级定义包优先级最高，用户级定义包用于多个项目共享，Skill 内置定义包作为最后兜底：

```text
项目：knowledge/templates/<document-type>/<variant>/
用户：<user_context_root>/templates/<document-type>/<variant>/
内置：skills/<owner-skill>/references/document-definitions/<document-type>/<variant>/
```

例如，为当前项目定制金融需求文档：

```text
knowledge/templates/requirements/fintech/
├── manifest.yaml
├── template.md
├── gate.yaml          # 可选
└── validator.yaml     # 可选
```

`manifest.yaml` 至少声明文档身份和模板资源：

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

项目/用户层也可以只声明需要替换的 `gate` 或 `validator`，其他资源按层级继承；最终解析结果必须能解析出模板。资源已声明但文件不存在时会直接失败，不会静默回退。

用户级根目录通过以下配置指定：

```yaml
sw:
  document_contracts:
    user_context_root: "../shared-harness-context"
```

修改模板结构时，同时更新模板中的 `document_type`、`contract`、`contract_version` frontmatter 和稳定的 `section-id`，再使用统一 CLI 验证：

```bash
python3 -m document_contracts validate \
  --document-type requirements \
  --variant fintech \
  --document knowledge/requirements/REQ-001/requirement.md \
  --root project=./knowledge/templates \
  --root skill=./skills/sw-requirements-clarifier/references/document-definitions
```

---

## 业务场景适配示例

### 金融 API 服务

```yaml
# _context/config.yaml
sw:
  enabled_reviewers: "security,logic,performance"  # 全开
  business_domain: "fintech"
  knowledge_base_auto_update: true
  min_iteration_before_human: 2  # 关键项目加强人工介入

# _context/config.user.yaml — 日文团队
communication_language: Japanese
user_name: Tanaka
```

### 内部工具脚本

```yaml
# _context/config.yaml
sw:
  enabled_reviewers: "logic"  # 仅逻辑审查
  business_domain: "internal-tools"
  knowledge_base_auto_update: false
  min_iteration_before_human: 5  # 减少打断
```

---

---

## 需求跟踪器 (Requirements Tracker)

需求全生命周期跟踪由 `knowledge/requirements-tracker.yaml` 实现。该文件**不是配置文件**，而是各阶段 Agent 自动写入的共享状态文件——sw-controller 将其作为阶段转换检查的权威数据源。

### 文件结构

```yaml
requirements:
  - id: REQ-YYYYMMDD-NNN
    title: 需求标题
    priority: P1
    current_phase: execution
    status: active
    phases:
      ideation:           { status: done, artifacts: [...], completed_at: '...' }
      value_assessment:   { status: done, artifacts: [...], completed_at: '...' }
      design:             { status: done, artifacts: [...], completed_at: '...' }
      decomposition:      { status: done, artifacts: [...], completed_at: '...' }
      execution:          { status: in_progress, progress: {...}, artifacts: [...] }
      merge:              { status: pending, artifacts: [], completed_at: null }
      test:               { status: pending, artifacts: [], completed_at: null }
      delivery:           { status: pending, artifacts: [], completed_at: null }
```

### 需求变更管理

需求进入设计、拆分或执行阶段后，不能直接覆盖已完成的下游产物。由
`sw-change-propagator` 创建和评估 `knowledge/changes/{CHG}.yaml`：

- 变更类型、摘要、证据和 ownership 由 `change new` 记录；
- 影响闭包覆盖 affected AC、用例、任务、Issue、设计与服务；
- 每个受影响的 task/case/issue 都有 disposition，批准前必须校验闭包完整；
- 人工批准后由 `control apply-change` 应用 revision 和处置，
  受影响的阶段重跑并通过门禁后由 `control verify-change` 关闭。

旧的 phase tracker `small/partial/large` 与 `phase-deltas` 变更包不再使用。
`requirements-tracker.yaml` 只保留阶段摘要，变更事实以 CHG 文件为准。

### 与 harness_framework 的协作

| 层级 | 跟踪文件 | 粒度 | 用途 |
|------|---------|------|------|
| 需求级 | `requirements-tracker.yaml` | 阶段 + 任务计数 | sw-controller 决策、人工查进度 |
| 任务级 | Consul KV `workflows/<req_id>/tasks/` | 每个任务实时状态 | Aggregator 调度、Watchdog 恢复 |
| 仪表盘 | WebAPI `/api/workflows` | 全局实时视图 | DAG 可视化、控制操作 |

### 如何查看进度

```bash
# 查看所有需求的阶段状态（一行一个需求）
grep -A1 '^  - id:' knowledge/requirements-tracker.yaml

# 查看特定需求的执行进度
# 找 phases.execution.progress 字段

# 查看运行时任务级状态（需 harness_framework 运行中）
curl http://localhost:8080/api/workflows
```

## 下一步

| 我想… | 看这里 |
|-------|--------|
| 了解核心设计理念 | [concepts.md →](concepts.md) |
| 查看系统架构 | [architecture.md →](architecture.md) |
| 了解知识库和 KB 生命周期 | [knowledge-base.md →](knowledge-base.md) |
| 多平台技能开发 | [multi-platform.md →](multi-platform.md) |
