# 六条模板规格

| 文件 | 模板 | 阶段 | 门禁 |
|---|---|---|---|
| [`01-design.pipeline.yaml`](01-design.pipeline.yaml) | `sw-design` | 需求 → 设计 + 任务 | G1 |
| [`02-development.pipeline.yaml`](02-development.pipeline.yaml) | `sw-develop` | 单任务开发 | G2 |
| [`03-integration-test.pipeline.yaml`](03-integration-test.pipeline.yaml) | `sw-verify` | 需求级集成测试 | G3 |
| [`04-issue-fix.pipeline.yaml`](04-issue-fix.pipeline.yaml) | `sw-fix` | 单 Issue 修复 | G4 |
| [`05-release.pipeline.yaml`](05-release.pipeline.yaml) | `sw-release` | 发布 | G5 |
| [`06-change.pipeline.yaml`](06-change.pipeline.yaml) | `sw-change` | 需求变更旁路 | CHANGE |

## 这是什么

这些文件是 **DSH pipeline 模板的源规格**，不是引擎存储格式。DSH 的模板存在
宿主 YAML 存储（`~/.dsh/sops/tpl-*.yaml`），只能通过
`sop_template`的 `preview` / `create` 写入。源规格进 git 的目的：

- 评审时能 diff；
- 模板行为变化有版本记录；
- 迁移/重建宿主时不用凭记忆重写；
- 可以把 `create` 的输入和本文件做一致性检查。

## 从规格到模板

模板源规格只写能力契约，例如
`{{capability:design.service@1}}`，不写具体实现名。能力实现由
[`../capabilities.yaml`](../capabilities.yaml) 定义契约、[`../bindings.yaml`](../bindings.yaml)
选择实现（当前绑定到 skill）。生成 DSH 模板时由导出器解析这些 token：

```bash
python3 pipeline/export_dsh_templates.py --root . --output pipeline/dsh-templates
```

导出器把 token 替换为当前绑定的具体实现，并把解析后的任务提示完整写入
`pipeline/dsh-templates/*.yaml`。源规格和 `policy.yaml` 不包含 skill 名。

1. 把 `metadata.name`、`metadata.description` 和 `spec.tasks` 转成
   `sop_template` 的 `name` / `description` / `tasks`。
2. `do` 里除能力 token 外的 `{{...}}` 只是规格可读性占位，**DSH 不会渲染**：
   - 运行参数一律从 `input.params.*` 读取；
   - 路径写成相对项目根的字面量；
   - `checks.run` 里禁止出现占位符，统一用
     `--context knowledge/pipeline/active/{stage}.json` 读取本阶段上下文。
3. `title`、`apiVersion`、`metadata`、`spec.params` 只用于本规格的可读性和
   参数说明；传给 `sop_template` 时只保留 `id`、`do`、`depends_on`、
   `output`、`checks`、`human`、`retry`、`owner` 等工具认识的字段。
4. `agent_preset` / `model` / `reasoning_effort` 是宿主能力；规格里的
   `defaults` 只是建议，创建时按宿主实际可用的 preset 调整。
5. `checks` 的 `run` 命令依赖 `closed_loop control`（见
   [`../commands.md`](../commands.md)）。
6. `create` 会要求人工在审阅卡片上确认；批准后记下 `template_id` 和
   `version`，写进 `knowledge/pipeline/runs/*.yaml`。

## 版本规则

| 变化 | 动作 |
|---|---|
| 换需求/任务/Issue/用例集 | 只换 `sop_run` 的 `params`，模板不动 |
| 加步骤、改依赖、改指令、改门禁 | 同一模板追加版本（`template_id` 不变） |
| 新增一个阶段/场景 | 新建模板 |
| 只改名字或描述 | `sop_template update`，保留 id |

## 公共约定

- 每个任务在新会话执行，`do` 必须自包含：路径、规则、禁止事项都写进去。
- 每个工作节点写结构化 YAML 结果，不写“已完成”这类无法校验的句子。
- 判定失败时必须非零退出/抛错；正常返回文本会被记为 done，不能靠
  “返回 BLOCKED”停线。
- 纯检查节点只有 `checks`、没有 `do`：`gate`、`fix-check`、
  `preflight-check`。检查节点的 `on_fail.target` / `causes[].target` 必须是
  它 `depends_on` 里的节点；检查节点之间不能互相依赖。
- 门禁优先用脚本/模型 `checks`，不要相信任务自报。
- `human: true` 只给四类硬门：需求歧义、变更批准、Issue 延期、发布推送。
- 重试只给幂等任务；重试是新会话，必须从 YAML 恢复状态。
- 模板不直接启动别的模板；动态 fan-out 由调度器读
  `dispatch-manifest.yaml` 后逐个 `start`。

## 实现状态

| 组件 | 状态 |
|---|---|
| 七类实体契约 | ✅ 本目录 |
| 六条模板规格 | ✅ 本目录 |
| 能力契约与绑定（capability tokens） | ✅ P3 |
| `closed_loop control`（ID、注册表、队列、门禁） | ✅ 已迁入框架 |
| 模板创建到 DSH 宿主（六条） | ⏳ 需在 DSH 宿主执行 |
| `CHG` 影响闭包与处置执行器 | ✅ 已迁入 `closed_loop change/control` |
| `sw-controller` 默认路由切换 | ⏳ P3 |
