# 路径解析与所有权 (Path Resolution and Ownership)

## 解析顺序

调用方传入的 `paths` 覆盖 → 项目 `_context/config.yaml` 的 `sw.paths` →
本 Skill 的 `references/path-defaults.yaml`。禁止从调用方名称推断路径。

## 权威源 vs 派生物

| 文件 | 性质 | 写入者 | 读取者 |
|------|------|--------|--------|
| `knowledge/test-cases/TC-*.yaml` | **权威源**（L1/L2 单个用例一个文件） | `sw-tdd-agent`、`sw-service-designer` | 本 Skill、门禁、`sw-delivery-manager` |
| `knowledge/requirements/{REQ}/e2e-cases.yaml` | **权威源**（L3 用例） | `sw-e2e-designer` | `sw-browser-tester`、本 Skill |
| `knowledge/requirements/{REQ}/requirement.md` | **权威源**（AC 定义） | `sw-requirements-clarifier` | 本 Skill、所有下游 |
| `knowledge/test-cases/index.yaml` | 派生（禁止手改） | `closed_loop trace index` / `derive` | 人、报告 |
| `knowledge/requirements/{REQ}/traceability.yaml` | 派生（禁止手改） | `closed_loop trace derive` / `check` | `sw-controller`、`sw-delivery-manager` |
| `knowledge/requirements/{REQ}/traceability.md` | 派生（禁止手改） | 同上 | 人 |
| `knowledge/requirements-tracker.yaml` | 权威源（阶段状态） | 各阶段 Agent | `sw-controller` |

**规则:** 任何手写的“追溯矩阵”都不被接受。设计文档中的矩阵只能是
`traceability.md` 的引用或渲染副本；门禁只认脚本生成的
`traceability.yaml`（含 `generated_at` 与源文件哈希）。

## 为什么一个用例一个文件

并行 worktree 会同时产出用例。单一聚合 YAML 会产生合并冲突；按
`TC-{REQ}-{layer}-{NNN}.yaml` 分片后，每个任务只新增自己的文件，
`index.yaml` 与矩阵由脚本重建。

## 为什么 L3 单独放

E2E 用例需要 `given/when/then/cleanup/selectors` 等执行细节，且由
`sw-browser-tester` 直接消费。把它们留在需求目录里，避免注册表膨胀，
也避免与设计文档双写：设计文档引用 case id，用例正文以
`e2e-cases.yaml` 为准。

## 缺失与降级

- 缺少 `requirements-tracker.yaml`：`validate` 仍可运行，但无法校验
  `requirement_id` 是否存在；`check` 返回 `2` 并提示先初始化工作区。
- 缺少 `requirement.md`：AC 只能从用例反推，`check` 的 `ac_coverage`
  判为 FAIL（AC 权威源缺失）。
- 缺少 `knowledge/issues/`：视为 0 个问题，不阻塞用例追溯。
