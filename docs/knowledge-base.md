# 知识库 (Knowledge Base)

> **初次接触？** 先看 [README.md](../README.md) 和 [quickstart.md](quickstart.md)。本文是知识库架构的完整说明，覆盖编写层/检索层、两阶段初始化、更新策略和生命周期。

> 黑灯工厂的知识管理架构：如何初始化、如何分层、何时更新、如何维护。

---

## 设计理念

知识库是黑灯工厂的**机构记忆**——每次开发自动沉淀可复用的知识，后续开发自动引用。核心理念：

- **知识是投资** —— 花时间记录，后续节省更多时间
- **准确优先于数量** —— 一条准确的记录胜过十条模糊的
- **可追溯** —— 每条知识都知道何时、为何、如何获得
- **自动优先** —— 能从代码检测的信息不应由人工手写

---

## 物理位置与初始化

语义检索的唯一入口是项目内的 Obsidian 兼容 vault：

```text
{project-root}/knowledge/base/
```

由 `graph-wiki` 初始化并建立索引：

```bash
graph-wiki setup --vault {project-root}/knowledge/base \
  --project {project-root} --knowledge-pack software-knowledge
```

运行期查询走 `graph-wiki query`，失败或空结果时才在同一个 vault 内降级
grep。`knowledge/` 下的其他目录（`requirements/`、`test-cases/`、`issues/`、
`requirements-tracker.yaml` 等）是**工作流状态**，由各自 Skill 直接读写，
不参与语义检索，也不要复制进 vault。

## 两层结构：编写层与检索层

两层目录名有重叠（`decisions/`、`domains/`、`patterns/` 各出现两次，
`index.md` 也有两份），但**不是重复存储**：编写层是源文件，检索层是编译产物。
`init` 会把这条边界写进 `knowledge/README.md`，避免 Agent 写错层或手改 vault。

### 编写层 — `knowledge/` 下的知识与状态

各 Skill 直接读写的权威产物（ADR、模式、经验、契约、服务概览、需求/用例/
缺陷）都在 `knowledge/` 下。它们是**可审查、可 diff 的源文件**，不是语义
检索入口：

```text
knowledge/
├── decisions/                  # 企业级 ADR
├── patterns/                   # 跨仓库可复用模式
├── lessons/                    # 经验教训
├── contracts/                  # 跨仓库 API/事件契约
├── domains/{domain}/           # 领域级知识
├── services/{service-id}/      # 服务概览、API、Schema（生成）
├── requirements/  designs/  test-cases/  issues/
└── requirements-tracker.yaml   # 工作流状态
```

### 检索层 — `knowledge/base/`（graph-wiki vault）

`knowledge/base` 是唯一语义检索源，由 `graph-wiki` 按 software-knowledge
布局组织：

```text
knowledge/base/
├── projects/     # 项目概览与边界
├── terms/        # 领域术语
├── domains/      # 业务领域
├── capabilities/ behaviors/ rules/ models/ processes/
├── systems/ deployables/ components/ interfaces/
├── decisions/ changes/ operations/ quality/
├── concepts/ patterns/ skills/ references/ synthesis/
├── index.md / hot.md
└── _meta/
```

同名目录与检索层的映射（`knowledge/README.md` 同步维护）：

| 编写层 | vault 类别 |
|--------|-----------|
| `knowledge/decisions/` | `decisions/` |
| `knowledge/patterns/` | `patterns/` |
| `knowledge/lessons/` | `quality/`（复盘、质量经验） |
| `knowledge/contracts/` | `interfaces/` |
| `knowledge/services/{id}/overview.md` | `systems/` 或 `components/` |
| `knowledge/services/{id}/api-endpoints.md` | `interfaces/` |
| `knowledge/domains/{d}/` | `domains/` |
| `knowledge/CONTEXT.md` 术语 | `terms/` |
| 缺陷复盘、根因模式 | `quality/` 或 `operations/` |

**入库流程:** 编写层产物经人校准后，用 `graph-wiki` 的 ingest/sync 编译进
vault；运行期查询只读 vault。没有入库的知识不会被语义检索命中，也不会出现
在 grill 的备选答案里。

机械部分可脚本化（不替代 graph-wiki 编译）：

```bash
python skills/sw-knowledge-agent/scripts/kb_ingest.py plan --json
python skills/sw-knowledge-agent/scripts/kb_ingest.py mark --all
```

`plan` 列出新增/修改/未变化并按类别映射；`mark` 在人工/Agent 完成编译后记录
哈希。清单在 `knowledge/.kb-ingest/`，不污染 vault。

### 查询优先级

1. `graph-wiki query --vault knowledge/base` — 语义检索；
2. 空结果或工具不可用 → 同一 vault 内 grep；
3. 需要精确证据时，由对应 Skill 直接读取编写层文件（例如 ADR 原文、契约
   原文），并在结论中注明这是文件证据而非检索命中。

vault 与服务级文件冲突时，以**编写层原文**为准，并触发一次入库修正；不得
把 vault 摘要当作最终事实。

## 初始化时机：两阶段

KB 目录结构的建立分两阶段，各自在不同时机触发：

### 第一阶段：手动创建骨架（项目搭建时，一次性）

在项目工作空间创建 `_context/` 配置的同时，创建空的 `knowledge/` 目录骨架：

```bash
mkdir -p services knowledge/{patterns,decisions,lessons,contracts}
mkdir -p knowledge/{domains,services}
mkdir -p knowledge/reviews
mkdir -p knowledge/pipeline
```

此阶段产物：工作流目录骨架 + **空的 vault**，没有任何知识内容。
`sw-setup` 的 `python package.py init` 默认完成两件事：缺 `graph-wiki` 时先
`pip install graph-wiki-skills`，再执行 `graph-wiki setup --vault knowledge/base
--agent none --knowledge-pack software-knowledge`。重复执行会复用已有 vault，
不会重写。只有显式传 `--no-knowledge-base` 才跳过，此时初始化报 `SKIPPED`。

### 第二阶段：自动生成内容（首次 `/sw-controller 初始化` 时）

当运行 `/sw-controller 初始化：发现 services/ 下的代码仓并建立注册表` 时，sw-knowledge-agent 自动执行服务发现：

**检测内容：**

| 检测维度 | 检测方式 | 生成产物 |
|---------|---------|---------|
| 技术栈 | 检测 `build.gradle`/`package.json`/`go.mod`/`pyproject.toml` 等 | `knowledge/service-registry.yaml` |
| API 端点 | 扫描 Controller/Route/Handler 文件中的路由注解 | `knowledge/services/{id}/api-endpoints.md` |
| 数据库 Schema | 扫描 Flyway migration / Prisma schema / SQLAlchemy model / GORM struct | `knowledge/services/{id}/db-schema.md` |
| 基础设施依赖 | 检测 redis/kafka/postgresql 等驱动依赖 | `knowledge/service-registry.yaml` |
| 跨服务依赖 | 扫描代码中对外部服务 URL 的引用 | `knowledge/service-registry.yaml` 依赖图 |
| 服务概览 | 综合以上信息 + README 摘要 | `knowledge/services/{id}/overview.md` |

此阶段产物：**每个服务的自动生成知识文件 + 服务注册表**。

> 服务信息从 `services/` 下的代码仓自动学习，而非人工配置。`knowledge/service-registry.yaml` 是生成的运行时索引，不是手写的输入。

### 两阶段对比

| | 第一阶段 | 第二阶段 |
|------|---------|---------|
| 触发 | 项目搭建时手动执行 | `/sw-controller 初始化` |
| 执行者 | 人 | sw-knowledge-agent（自动） |
| 产物 | 空目录骨架 | 服务级 KB 文件 + `knowledge/service-registry.yaml` |
| 频率 | 一次性 | 首次初始化 + 后续持续更新 |
| 前提条件 | `services/` 与 `knowledge/` 已创建 | services/ 下各仓库已放入、依赖已安装、基线测试通过 |

---

## 自动生成 vs 人工维护

| 内容 | 来源 | 维护方式 |
|------|------|---------|
| `knowledge/services/{id}/overview.md` | 自动检测 + README 提取 | 自动更新。职责描述如无法提取则标记 `NEEDS_MANUAL` |
| `knowledge/services/{id}/api-endpoints.md` | 自动扫描 Controller/Route | 任务完成后增量更新 |
| `knowledge/services/{id}/db-schema.md` | 自动扫描 Migration/Model | 任务完成后增量更新 |
| `knowledge/service-registry.yaml` | 自动扫描 `services/` 下所有仓库 | 全量或增量更新 |
| `knowledge/contracts/` | 设计阶段自动生成 + 人工审核 | sw-controller 写入，人审核确认 |
| `knowledge/decisions/` (ADR) | 设计阶段 sw-controller 自动写入 | 自动写入，重大决策需人工确认 |
| `knowledge/patterns/` | sw-knowledge-agent 自动沉淀 | 自动提取，可人工补充 |
| `knowledge/lessons/` | 开发完成后自动沉淀 | 自动写入，包含成功和失败经验 |
| `knowledge/domains/{domain}/` | 涉及多个代码仓的领域知识 | 自动分类 + 人工调整领域归属 |
| `knowledge/services/{id}/decisions/` | 服务级设计决策 | 自动写入，服务负责人可补充 |
| `knowledge/base/`（vault） | 经校准后可检索的知识页 | `graph-wiki` 导入/编译，人校准后生效 |
| `knowledge/test-cases/`、`knowledge/issues/` | 用例与缺陷注册表（工作流状态，不是知识） | `closed_loop trace` / `closed_loop issue` 维护 |

**基本原则：能从代码检测的，不手写。需要判断和决策的，Agent 自动生成初稿，人审核确认。**

---

## 更新策略

KB 不是一次生成就完事的——它随项目持续演进。三种更新触发方式：

### 1. 增量更新（任务级）

每个 worktree 任务完成后，自动触发增量更新：

- 如果任务修改了 Controller/Route 文件 → 重新扫描该服务的 API 端点
- 如果任务修改了 Migration/Model 文件 → 重新扫描该服务的数据库 Schema
- 如果任务修改了配置文件 → 重新检测基础设施依赖和跨服务依赖

**触发时机：** worktree-controller 报告 `DONE` → sw-controller 验证通过 → sw-knowledge-agent 增量更新

### 2. 全量更新（需求级）

每个需求的所有任务完成后，全量重新发现一次：

- 重新扫描所有服务的技术栈、API、Schema、依赖
- 重建 `knowledge/service-registry.yaml`
- 重建所有 `knowledge/services/{id}/*.md`
- 与上一版本对比，标记新增、修改、删除

**触发时机：** 需求进入 `merge → test` 阶段时

### 3. 手动触发

```
/sw-controller 重新发现服务           # 全量重新发现
/sw-controller 重新发现 {service-id}  # 仅重新发现指定服务
```

**使用场景：** 人工在服务仓库中做了较大改动、首次全量发现后新增了服务、发现检测结果有误需要重跑。

### 更新覆盖规则

| 字段 | 全量更新 | 增量更新 | 手动编辑 |
|------|---------|---------|---------|
| 自动检测字段（API、Schema、端口等） | 覆盖 | 覆盖 | **会被覆盖** |
| `NEEDS_MANUAL` 标记字段（职责描述等） | 保留 | 保留 | **手动填充后标记移除** |
| 知识沉淀（patterns、lessons、ADR） | 追加，不覆盖 | 追加，不覆盖 | **不会被覆盖** |

> 如果你在 `overview.md` 中手写了职责描述，请将 `NEEDS_MANUAL` 标记移除——后续自动更新会保留它。如果保留标记，下次全量更新可能重置为 `NEEDS_MANUAL`。

---

## KB 生命周期

知识条目具有生命周期状态，防止 KB 无限膨胀和过时：

### 条目状态

| 状态 | 含义 | 行为 |
|------|------|------|
| `active` | 当前有效，最新 | 正常使用 |
| `deprecated` | 已被新方案替代 | 查询时显示但标记"已过时"，指向替代条目 |
| `superseded` | 被指定条目取代 | 通过 `supersedes` 字段指向新条目 |
| `expired` | 超过有效期 | 仅存档显示，查询时过滤 |

### 置信度衰减

知识置信度随时间自动衰减（不同来源衰减速度不同）：

| 来源类型 | 衰减速度 | 说明 |
|---------|---------|------|
| `observed` | 每 60 天 -1 置信度 | 从代码/日志中观察到的事实，衰减最慢 |
| `inferred` | 每 30 天 -1 置信度 | 从模式中推断的知识，衰减较快 |
| `cross-model` | 每 30 天 -1 置信度 | 跨模型验证的知识，衰减较快 |
| `user-stated` | 不衰减 | 人类陈述的知识，视为稳定 |

### 过期阈值

| 阈值 | 条件 | 行为 |
|------|------|------|
| Stale（陈旧） | 超过 90 天 + effective confidence ≤ 5 | 触发审查提醒，标记但保留 |
| Expired（过期） | 超过 365 天 | 自动标记为 `expired`，查询时过滤 |

> 配置项：`_context/config.yaml` → `sw.kb.freshness.*`

---

## 维护命令

```bash
# KB 健康检查（增长、陈旧、缺口）
python scripts/kb-health.py

# 陈旧条目检测
python scripts/kb-index.py --check-staleness

# 置信度衰减计算
python scripts/kb-freshness.py

# 批量压缩 KB 条目（减少 token 消耗）
python scripts/kb-distill.py batch

# 重建全局索引
python scripts/kb-index.py --rebuild

# 预览服务发现（不写入文件）
python scripts/kb-service-discovery.py --probe --verbose

# 完整服务发现
python scripts/kb-service-discovery.py --verbose
```

建议在每个需求完成后运行一次 `kb-health.py`，在每周例行检查中运行 `kb-index.py --check-staleness`。

---

## 与开发流程的关系

```
ideation → design → decomposition → execution → merge → test → delivery
              ↑            ↑             ↑          ↑       ↑
              │            │             │          │       │
          查 KB      写 ADR/契约   增量更新KB   追加lessons  全量更新KB
```

| 阶段 | KB 操作 |
|------|---------|
| **ideation** | 查询 KB：有没有类似需求的经验和决策？ |
| **design** | 查询 KB（企业级目录 → domains → services）→ 写入 ADR 和契约 |
| **decomposition** | 无直接操作（依赖 task-decomposition 读取 tasks.yaml） |
| **execution** | 每个任务完成后增量更新 API/Schema 信息 |
| **merge** | 追加 lessons learned（成功和失败经验） |
| **test** | 更新 API 契约（如有变更） |
| **delivery** | 全量更新 KB，检查陈旧条目，运行 `kb-health.py` |

---

## 常见问题

### Q: KB 在工作空间根目录还是服务仓库里？

在工作空间根目录的 `knowledge/`。每个 `services/{id}/` 保持独立的 Git 仓库，知识和编排状态全部沉淀在工作空间层；`_context/` 只保存配置。

### Q: 新增一个服务后需要重新初始化吗？

不需要全量重新初始化。运行 `/sw-controller 重新发现 {new-service-id}` 即可增量添加，新服务的 KB 文件会自动生成。

### Q: 手动编辑的 KB 内容会被自动更新覆盖吗？

- 自动检测字段（API 端点、Schema、端口等）会被覆盖——这些应该从代码派生
- `NEEDS_MANUAL` 标记的字段不会被覆盖——填充后请移除标记
- 知识沉淀（patterns、lessons、ADR、contracts）只追加不覆盖

### Q: 多个代码仓有相似的 pattern 应该放哪里？

如果 pattern 只在一个代码仓内使用 → `knowledge/services/{id}/patterns/`。如果被 2+ 个代码仓使用 → 提取到 `knowledge/patterns/`。

### Q: 什么时候应该清理 KB？

每周运行 `kb-index.py --check-staleness` 检查陈旧条目，每个 delivery 阶段运行 `kb-health.py`。过期的条目自动标记并在查询时过滤——不需要手动删除，但需要定期审查。

---

## 下一步

| 我想… | 看这里 |
|-------|--------|
| 从零开始第一次使用 | [quickstart.md →](quickstart.md) |
| 了解核心设计理念 | [concepts.md →](concepts.md) |
| 查看全部 Agent 角色 | [agents.md →](agents.md) |
| 查看系统架构和记忆架构 | [architecture.md →](architecture.md) |
| 了解配置项和 KB 生命周期 | [configuration.md →](configuration.md) |
| 查看 KB 管理脚本 | `scripts/` 目录下 `kb-*.py` 文件 |
