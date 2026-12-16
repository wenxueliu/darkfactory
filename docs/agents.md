# Agent 目录 (Agent Catalog)

> **需要背景？** 先看 [concepts.md](concepts.md) 了解核心设计理念。本文列出了当前 49 个 skill 目录中的 Agent、流程技能和辅助技能、角色及触发词。

---

## 核心编排 (Core Orchestration, 2 enhanced)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-controller` | Top-level orchestrator — Intent Gate + Phase Transition + delegation discipline. Routes to specialists, never executes phase work directly. Enhanced with Sisyphus DNA. | 黑灯工厂, orchestration, coordination |
| `sw-tdd-agent` | Autonomous TDD practitioner — RED→GREEN→REFACTOR with "Do NOT Ask" autonomy and TODO obsession. Enhanced with Hephaestus + Sisyphus-Junior DNA. | TDD, unit test, test-first |

## 需求层 (Ideation Layer, 3)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-requirements-clarifier` | Requirements clarifier — progressive clarification dialogue (frontier rounds), variant-driven ambiguity scan, generates spec document. Stops when Substantiality Threshold met. (NEW) | 需求澄清, requirements clarification, clarify requirements |
| `sw-value-judgment` | Requirements value assessor — 5-dimension scoring (Impact/Effort/Risk/Dependencies/Strategic Fit), ROI evaluation, priority ranking. (REVIVED: was collapsed into controller) | 需求价值, ROI评估, 优先级判断 |
| `sw-prd` | PRD engineer — generates a structured PRD from a natural-language description, clarifies gaps in an existing PRD, or extends one with new features while keeping terminology, numbering, and priority consistent; raw input is preserved verbatim in an Input History section. | 写 PRD, 产品需求文档, 需求文档, review PRD, PRD 加功能 |

## 规划层 (Planning Layer, 4 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-strategic-planner` | Execution planner — consumes a passed requirement/design bundle, clarifies execution constraints, researches implementation risks, and generates an executable work plan. Never makes feature/service design decisions or implements. Based on Prometheus. | execution planning, create work plan, 制定执行计划 |
| `sw-pre-planning-consultant` | Pre-planning analyst — classifies intent, detects ambiguities, identifies AI-slop risks. Based on Metis. | pre-planning, intent analysis, 预规划 |
| `sw-plan-reviewer` | Plan reviewer — blocker-finder, not perfectionist. Verifies plan executability. Based on Momus. | plan review, executability check, 计划审查 |
| `sw-plan-executor` | Plan execution orchestrator — delegates tasks in parallel waves with 4-phase verification. Never writes code. Based on Atlas. | plan execution, execute plan, 计划执行 |

## 设计层 (Design Layer, 4 — 3 existing + 1 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-brainstorming` | Pre-design exploration — Socratic questioning, alternative proposals, design document generation. HARD-GATE: no implementation without approved design. Based on Superpowers brainstorming. (NEW) | brainstorming, 头脑风暴, 设计讨论, idea exploration |
| `sw-feature-designer` | Cross-service system design only; routes one-service scope to `sw-service-designer` | cross-service feature design, 跨服务设计 |
| `sw-service-designer` | Complete one-service design, either directly from requirements or as cross-service Stage 2 detail | service design, single-service design, 服务设计 |
| `sw-e2e-designer` | Cross-service E2E integration test design | E2E design, 端到端测试设计 |

## 拆分层 (Decomposition Layer, 1 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-task-decomposer` | Task decomposer — 6-step process: service identification (4-level fallback) → DAG construction → test case assignment → wave batching → tasks.yaml → dependencies.json. No circular dependencies. Tasks 30min-3h. (NEW) | 任务拆分, task decomposition, 任务分解 |

## 执行层 (Execution Layer, 7 — 5 existing, 2 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-worktree-controller` | Single-task coordinator — drives one task through TDD + review + quality gates | worktree execution, 任务开发 |
| `sw-reviewer-logic` | Logic reviewer — finds correctness bugs and edge cases | logic review, 逻辑审核 |
| `sw-reviewer-security` | Security reviewer — finds vulnerabilities and data exposure | security review, 安全审核 |
| `sw-reviewer-performance` | Performance reviewer — finds bottlenecks and scalability issues | performance review, 性能审核 |
| `sw-reviewer-context` | Context miner — searches git/GitHub/Slack/codebase for missed requirements and background knowledge. **4-way fan-out 中必选 (logic/security/performance/context)** (NEW) | context mining, 上下文挖掘 |
| `sw-lint-checker` | Cross-language standards checker — auto-detects languages from changed files, runs correct linters/formatters per language, auto-fixes where possible, re-checks until clean. Invoked inside TDD cycle. (NEW) | lint, 规范检查, style check, 代码规范 |
| `sw-receiving-review` | Review feedback processor — technical verification before implementation, no performative agreement, pushback protocol. Based on Superpowers receiving-code-review. (NEW) | receiving review, 接收审查, review feedback, 审查反馈 |

## 测试层 (Test Layer, 2 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-integration-tester` | Integration tester — env health check → smoke test → integration test execution → result analysis → `knowledge/requirements/{id}/test-results.yaml`. Connects to real backends. (NEW) | 集成测试, integration test, 测试执行 |
| `sw-browser-tester` | Browser E2E tester — executes approved E2E cases through Kimi WebBridge real browser sessions → screenshots/snapshots/network diagnostics/visual evidence → browser-e2e-results.yaml. (NEW) | 浏览器测试, 浏览器E2E, browser test, Kimi WebBridge, 前端自动化测试 |

## 交付层 (Delivery Layer, 2 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-delivery-manager` | Delivery manager — checklist verification (delivery-checklist.md) → release notes generation (release-notes-template.md) → delivery acceptance gate. (NEW) | 交付管理, delivery, release notes, 交付检查 |
| `sw-deployer` | Deployer — test/production environment deployment + health check + rollback. Receives deployment contract from `sw-delivery-manager`. (NEW) | 部署, deploy, deployment, rollback, rollout, 发布 |

## 咨询层 (Consultation Layer, 6)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-strategic-advisor` | Read-only strategic advisor — pragmatic minimalism, deep reasoning for complex decisions. Based on Oracle. | architecture advice, deep reasoning, 架构咨询 |
| `sw-codebase-explorer` | CodeGraph-backed internal codebase search specialist — intent analysis, symbol/call-graph/impact queries, and structured evidence. Requires an indexed CodeGraph project. | code search, call graph, impact analysis, 代码搜索 |
| `sw-external-researcher` | External documentation/OSS researcher — evidence with citations. Based on Librarian. | external search, library docs, 外部搜索 |
| `sw-multi-search` | Multi-source search orchestrator — fans out to codebase-explorer/external-researcher/media-interpreter in parallel, then aggregates and ranks. Use when source of truth is unknown. (NEW) | multi-source, comprehensive search, cross-reference, 多源搜索, 跨源检索 |
| `sw-media-interpreter` | Media file interpreter — PDFs, images, diagrams. Based on Multimodal Looker. | PDF解读, image analysis, 图表解读 |
| `sw-multi-agent-consultation` | Multi-AI peer-PK debate orchestrator — 3+ agents propose, critique each other, and converge under a capped round-trip budget; runs through Kimi WebBridge. Use when single-model bias is a real risk. | 三方评审, 多 AI 协作, multi-agent debate, peer PK, compare AIs |

## 闭环层 (Closed-Loop Layer, 2 NEW)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-traceability` | Requirement ↔ AC ↔ case registry and traceability gates — validates case shards, derives `traceability.yaml`, enforces AC coverage / execution freshness / issue closure. Never accepts a hand-written matrix. | 追溯, 追溯矩阵, 需求覆盖, 用例覆盖, traceability, AC coverage, 覆盖率, 孤儿用例 |
| `sw-issue-manager` | Defect lifecycle — intake, escape attribution, fingerprint recurrence, RCA, fix, guard binding (`fails_before`/`passes_after`), guarded closure, and the independent-session handoff. | 缺陷, 问题单, 漏测, 逃逸缺陷, issue, defect, bug, guard, 回归看护, 闭环 |

## 基础设施层 (Infrastructure Layer, 11)

| Agent | Role | Trigger |
|-------|------|---------|
| `sw-setup` | Module installer — configures directories and memory structure | setup, 安装配置 |
| `sw-change-propagator` | CHG change manager — creates change requests, computes affected closure and dispositions, validates and records approval | requirement change, 需求变更, CHG, 影响分析, dispositions |
| `sw-knowledge-agent` | Knowledge base manager — query (knowledge-query.md), update (knowledge-update.md), index, service discovery. KB health checks, staleness detection, freshness decay. (REVIVED: was collapsed into controller) | knowledge query, 知识库, KB管理 |
| `sw-systematic-debugging` | Systematic debugging — root cause before fixes | debugging, 调试 |
| `sw-verification-before-completion` | Pre-completion verification gate | verification, 验证 |
| `sw-finishing-branch` | Branch completion — 4-option terminal state (merge/PR/keep/discard). Based on Superpowers finishing-a-development-branch. (NEW) | finish branch, 分支收尾, merge, 合并 |
| `sw-document-project` | Project documentation generator — brownfield scanning at 3 levels (quick/deep/exhaustive). Based on BMAD document-project. (NEW) | 项目文档生成, document project, brownfield documentation |
| `sw-writing-skills` | Meta-skill for skill authoring — TDD applied to process documentation. Based on Superpowers writing-skills. (NEW) | writing skills, 编写技能, create skill, skill authoring |
| `sw-grill-docs` | Documentation consistency griller — grills design/plan against `knowledge/CONTEXT.md` and ADRs, sharpens terminology, stress-tests with scenarios, updates docs inline. Used in both design and planning phases. (NEW) | 文档对照, grill docs, 文档质询, 术语审查, context consistency |
| `sw-adr-engineering` | ADR lifecycle — MADR 4.0 template, single-commit/history generation (GBK-aware), deterministic index, R1/R2 structure checks, and adr-drift R3/R4 code-drift gates. | ADR, MADR, 架构决策记录, 决策记录, decision record, history backfill |
| `using-harness` | Bootstrap skill — injected at session start | bootstrap, 初始化 |

---

## 辅助技能 (Auxiliary Skills, 5)

以下技能不承担 Agent 流水线角色，由用户直接调用，或作为其他技能的支撑组件：

| Skill | Role | Trigger |
|-------|------|---------|
| `humanizer` | 去 AI 味改写 — 识别并移除 AI 写作痕迹（对比句式、套话、三段式、夸大措辞），不改变原意。 | 去 AI 味, humanize, 改写, AI writing |
| `impl-validator` | 只读实现校验器 — 对照需求独立校验契约或实现，输出 JSON 结论，由 `works` 调用。 | 校验, 实现校验, validate, contract review |
| `planning-with-files` | 基于文件的持久化计划 — `task_plan.md` / `findings.md` / `progress.md` 落盘，抗上下文丢失与 `/clear`。 | 计划, multi-step plan, 持久化规划 |
| `tdd` | 独立 TDD 工作流 — red-green-refactor，适用于直接以测试驱动开发/修复的场景。 | TDD, test-first, red-green-refactor |
| `works` | 可配置多步骤 `/works` 流水线 — do/check 提示、人工反馈接入、断点恢复。 | /works, 多步骤流程, 持续执行 |

---

## 需求端到端流程 (E2E Requirements Flow)

一个需求从提出到交付，经过需求澄清、设计、可选执行计划、任务拆分、执行、合并、测试和交付等阶段；需求发生变化时，由
`sw-change-propagator` 负责创建和评估 CHG、计算影响闭包；批准后由控制器应用并验证受影响阶段。

> **统一原则：** 先按受影响服务数量路由设计，再按执行复杂度决定是否需要战略执行计划。单服务直接进入 `sw-service-designer`；跨服务走 `sw-feature-designer` → `sw-service-designer` × N → `sw-e2e-designer`。设计门禁通过后，复杂/多步骤工作才进入 `sw-strategic-planner`；规划层不替代设计。

```
用户需求
  │
  ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 1: ideation (需求澄清)                                          │
│                                                                      │
│   sw-controller 委托给专门 Agent:                                     │
│   ├── sw-requirements-clarifier → progressive dialogue rounds       │
│   │     └── requirements/{variant} definition → requirements/{id}/  │
│   │           requirement.md                                        │
│   ├── sw-value-judgment → requirements/{id}/value-assessment.md     │
│   └── sw-knowledge-agent → KB pre-query (ADR/patterns/lessons)      │
│                                                                      │
│   sw-controller: 执行解析后的 requirements gate/validator            │
│   Output: requirements/{id}/requirement.md + value-assessment.md    │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ Requirements gate PASS
                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 2: design (设计)                                                │
│                                                                      │
│   Pre-design:                                                        │
│     sw-brainstorming → Socratic questioning + alternatives          │
│     sw-codebase-explorer + sw-external-researcher (并行研究)         │
│                                                                      │
│   Topology-based design routing:                                     │
│     one service: sw-service-designer(single_service)                │
│     multiple services:                                               │
│       Stage 1 sw-feature-designer → feature-design.md               │
│       Stage 2 sw-service-designer × N → per-service design           │
│       Stage 3 sw-e2e-designer → e2e/design.md                       │
│                                                                      │
│   Consultation: sw-strategic-advisor (只读深度推理)                  │
│                                                                      │
│   sw-grill-docs → grill design against knowledge/CONTEXT.md + ADRs  │
│                                                                      │
│   sw-controller: 聚合各设计定义包的 gate/validator 结果              │
│   Output: designs/*.md, ADR documents (adr-template.md)             │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ Design gate PASS
                   ▼
         ┌─────────────────┐
         │ 设计通过后，执行复杂度？ │
         └────────┬────────┘
                  │
       ┌──────────┴──────────┐
       ▼                     ▼
┌─────────────────┐  ┌─────────────────────────────────────────────────┐
│ 简单: Phase 3    │  │ 复杂: 规划层 (Planning) → 执行计划               │
│ decomposition   │  │                                                 │
│ (走任务拆分 ↓)   │  │   sw-strategic-planner (执行约束 → 研究 → 生成计划) │
│                 │  │     ├── sw-pre-planning-consultant               │
│                 │  │     │   (意图分类 + AI-slop 检测)                 │
│                 │  │     ├── sw-plan-reviewer                         │
│                 │  │     │   (可执行性审查 + 阻断器发现)               │
│                 │  │     ├── sw-grill-docs                             │
│                 │  │     │   (文档一致性质询 — knowledge/CONTEXT.md)   │
│                 │  │     └── sw-codebase-explorer +                   │
│                 │  │         sw-external-researcher (并行研究)         │
│                 │  │                                                 │
│                 │  │   Gate: plan review PASS + grill docs PASS       │
│                 │  │   Output: 结构化执行计划 (含任务拆分 + 并行策略)   │
└────────┬────────┘  └──────────────────────┬──────────────────────────┘
         │                                  │
         ▼                                  │
┌──────────────────────────────────────────┼──────────────────────────────┐
│ Phase 3: decomposition (任务拆分)          │                            │
│                                          │ (规划层计划先经任务规范化)    │
│   sw-task-decomposer:                    ▼                            │
│   ├── 6-step process: 服务识别→DAG→Wave→最小执行计划+tasks.yaml+dependencies.json │
│   └── 能力校验: 语言匹配+路径存在+能力覆盖                              │
│                                                                        │
│   sw-controller: 检查 dependency check (无循环依赖 + 每任务有 AC)       │
│   Output: minimal plan + tasks.yaml + dependencies.json                │
└──────────────────────┬─────────────────────────────────────────────────┘
                       │ ✅ Dependency check PASS (or plan review OK)
                       ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 4: execution (执行)                                             │
│                                                                      │
│   sw-plan-executor (编排层)                                          │
│     └── sw-worktree-controller × N (每任务一个 worktree，并行)       │
│           └── sw-tdd-agent (RED → GREEN → REFACTOR)                 │
│                 ├── sw-lint-checker (跨语言规范检查)                  │
│                 ├── sw-reviewer-logic (P0/P1 correctness bugs)      │
│                 ├── sw-reviewer-security (vulnerabilities)          │
│                 ├── sw-reviewer-performance (bottlenecks)           │
│                 └── sw-reviewer-context (missed requirements)       │
│                                                                      │
│   Feedback loop: sw-receiving-review → pushback protocol            │
│   Debug:   sw-systematic-debugging (根因优先于修复)                  │
│   Verify:  sw-verification-before-completion                         │
│                                                                      │
│   sw-plan-executor: 检查 P0/P1/P2 gate (0 P0, 0 P1)                 │
│   Output: 通过审查的代码变更 (各 worktree)                            │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ All worktrees DONE
                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 5: merge (合并)                                                 │
│                                                                      │
│   sw-finishing-branch → 4-option terminal state                     │
│     (merge / create PR / keep branch / discard)                     │
│                                                                      │
│   Gate: conflict-free merge                                          │
│   Output: 合并后的 feature 分支                                       │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ Merge complete
                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 6: test (测试)                                                  │
│                                                                      │
│   sw-integration-tester (L2 API/集成测试):                            │
│   ├── 集成环境健康检查 (test-environment.md)                          │
│   ├── 集成测试执行 (requirements/{id}/integration-test-plan.md)       │
│   └── API 测试 (api-test-postman-schema.md)                          │
│                                                                      │
│   sw-browser-tester (L3 浏览器 E2E 测试):                             │
│   ├── 通过 Kimi WebBridge 真实浏览器会话执行 E2E 用例                │
│   ├── 执行浏览器 E2E (功能 + 非功能 + 兼容性 + 视觉回归)             │
│   └── 控制台错误 + 网络故障 + 性能指标采集                            │
│                                                                      │
│   Gate: all integration tests PASS + all browser E2E tests PASS      │
│   Output: requirements/{id}/test-results.yaml                        │
│           + requirements/{id}/browser-e2e-results.yaml               │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ All IT PASS
                   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Phase 7: delivery (交付)                                              │
│                                                                      │
│   sw-delivery-manager:                                               │
│   ├── 交付检查清单 (delivery-checklist.md)                            │
│   └── Release Notes (release-notes-template.md)                     │
│                                                                      │
│   sw-knowledge-agent → KB 全量更新 (knowledge-update.md)             │
│                                                                      │
│   sw-controller: 检查 delivery-acceptance-gate.md 结果                │
│   Output: 发布就绪代码 + Release Notes + 更新后的知识库              │
└──────────────────┬───────────────────────────────────────────────────┘
                   │ ✅ Delivery gate PASS
                   ▼
               🚀 交付完成
```

### 阶段-Agent 映射

| Phase | Owner | Active Agents | Key References | Gate |
|-------|-------|---------------|----------------|------|
| **ideation** | sw-requirements-clarifier | sw-value-judgment, sw-knowledge-agent | requirement-clarification.md, `requirements/{variant}` definition package | resolved gate/validator |
| **design** | sw-controller topology router | sw-feature-designer (cross-service), sw-service-designer (single/cross detail), sw-e2e-designer (cross-service), sw-brainstorming, sw-grill-docs, sw-strategic-advisor, sw-codebase-explorer, sw-external-researcher | design-coordination.md, ADR | applicable definition gates/validators |
| **planning** (复杂/多步骤) | sw-strategic-planner | sw-pre-planning-consultant, sw-plan-reviewer, sw-grill-docs, sw-codebase-explorer, sw-external-researcher | approved design → execution constraints → research → plan gen → review → grill docs | design gate PASS + plan review PASS + grill docs PASS |
| **decomposition** | sw-task-decomposer | — | task-decomposition.md, parallel-execution.md | dependency check |
| **execution** | sw-plan-executor | sw-worktree-controller, sw-tdd-agent, sw-reviewer-logic, sw-reviewer-security, sw-reviewer-performance, sw-reviewer-context, sw-receiving-review, sw-lint-checker, sw-verification-before-completion, sw-systematic-debugging | worktree-management.md, quality-gates.md | P0/P1/P2 gate |
| **merge** | sw-finishing-branch | — | merge-management.md | conflict-free |
| **test** | sw-integration-tester | sw-browser-tester | `requirements/{id}/integration-test-plan.md`, `test-environment.md`, `api-test-postman-schema.md`, webbridge-test-template.md, webbridge-evidence-strategy.md, webbridge-visual-evidence.md | all IT PASS + all browser E2E PASS |
| **delivery** | sw-delivery-manager | sw-knowledge-agent | delivery-checklist.md, release-notes-template.md | delivery-acceptance-gate.md |

> 详细阶段转换规则（含每阶段的具体检查项和失败处理）见 `skills/sw-controller/SKILL.md` → Phase Transition Rules。

### 需求变更路由

需求变更统一走 CHG（Change Request）：

```text
sw-change-propagator → 创建 CHG，计算受影响 AC/用例/任务/Issue 闭包与 dispositions
人工审批             → 记录批准或拒绝
control apply-change → 应用 revision、任务与用例处置
受影响阶段复跑       → control verify-change 关闭并清除 change_open
```

新用户结果或应独立发布的范围变化应新建需求，不要用一条 CHG 承载无关结果。
完成的任务保持冻结，用 successor task 承接增量；用例 retire 而不删除。

### 水平支撑 (贯穿全流程)

以下 Agent 不绑定特定阶段，由 sw-controller 按需在任意阶段水平调用：

| Agent | 调用时机 |
|-------|---------|
| `sw-codebase-explorer` | 需要搜索代码库时（设计前、实现时、调试时）；先检查 CodeGraph 索引，索引不可用则返回 `BLOCKED` |
| `sw-external-researcher` | 需要查外部文档/OSS 时，与 codebase-explorer 并行 |
| `sw-strategic-advisor` | 复杂架构决策、3+ 次连续失败后的深度推理 |
| `sw-media-interpreter` | 需要解读 PDF/图片/图表时 |
| `sw-multi-agent-consultation` | 需要多 AI 同行评审、单一模型偏见风险高时（Kimi WebBridge + 10–30 分钟） |

### CodeGraph 代码证据约定

`sw-codebase-explorer` 使用 `codegraph` 作为当前代码结构、符号、调用关系和影响
分析的唯一搜索后端。调用前必须执行 `codegraph status --json {project_root}`；
项目没有可读索引时，explorer 返回 `BLOCKED`，不会静默退回 grep、LSP 或其他本地
搜索。索引维护由 setup 或项目维护者负责。

explorer 的结果必须携带 CodeGraph 状态、实际查询、节点/边证据、绝对路径以及索引
覆盖或结果截断缺口，供 feature/service designer、strategic planner、task
decomposer 和 E2E designer 消费。历史演化问题可以额外使用 git，但必须单独标记为
git 证据。

---

## 下一步

| 我想… | 看这里 |
|-------|--------|
| 了解系统架构和阶段门禁 | [architecture.md →](architecture.md) |
| 查看配置项详情 | [configuration.md →](configuration.md) |
| 了解 Agent 编写规范 | [multi-platform.md →](multi-platform.md) |
