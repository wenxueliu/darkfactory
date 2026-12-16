# 路径解析与所有权 (Path Resolution and Ownership)

## 解析顺序

调用方 `paths` 覆盖 → `_context/config.yaml` 的 `sw.paths` → 本 Skill 的
`references/path-defaults.yaml`。禁止从调用方名称推断路径。

## 文件所有权

| 文件 | 性质 | 写入者 | 读取者 |
|------|------|--------|--------|
| `knowledge/issues/{ISS}/issue.yaml` | **权威源** | `closed_loop issue` | 本 Skill、`sw-traceability`、交付门禁 |
| `knowledge/issues/{ISS}/issue.md` | 派生（人读） | `closed_loop issue`（每次转换重建） | 人 |
| `knowledge/issues/{ISS}/session-context.md` | 派生（会话输入） | `closed_loop issue` / `handoff` | 独立修复会话 |
| `knowledge/issues/{ISS}/events.jsonl` | 追加日志 | `closed_loop issue` | 审计、复盘 |
| `knowledge/issues/{ISS}/evidence/` | 证据 | 受理者 / 修复会话 | 复核 |
| `knowledge/issues/index.yaml` | 派生（禁止手改） | `closed_loop issue index` | 人、报告 |
| `knowledge/requirements-tracker.yaml` | 权威源 | `closed_loop issue` 只更新 `verification.open_issues` 与 `open_issue_ids` | `sw-controller` |
| `knowledge/test-cases/**` | 权威源 | `closed_loop issue guard` 只回写 `guards` 字段 | `sw-traceability` |

## 缺失与降级

- 缺 `requirements-tracker.yaml`：`new` 返回 `BLOCKED`；不能创建无需求归属
  的问题单。
- 缺 `requirement.md`：允许受理，但 `ac_ids` 无法校验，`triage` 时要求人工
  确认 AC 或先补需求。
- 缺用例注册表：`new --case` 与 `guard` 均拒绝；先登记用例。
- 缺 `knowledge/service-registry.yaml`：`service_id` 由受理人提供，不阻塞。

## 并发

一个问题单一个目录，`closed_loop issue` 的写操作只触及本 issue 目录与派生索引；
`guard` 会串行回写被绑定用例的 `guards` 字段，冲突概率低。不要手工批量
改 `issue.yaml`，始终通过 CLI 迁移状态。
