# 六条流程定义

| 文件 | Flow id | 阶段 | 门禁 |
|---|---|---|---|
| [`01-design.yaml`](01-design.yaml) | `sw-design` | 需求 → 设计 + 任务 | G1 |
| [`02-development.yaml`](02-development.yaml) | `sw-develop` | 单任务开发 | G2 |
| [`03-integration-test.yaml`](03-integration-test.yaml) | `sw-verify` | 需求级集成测试 | G3 |
| [`04-issue-fix.yaml`](04-issue-fix.yaml) | `sw-fix` | 单 Issue 修复 | G4 |
| [`05-release.yaml`](05-release.yaml) | `sw-release` | 发布 | G5 |
| [`06-change.yaml`](06-change.yaml) | `sw-change` | 需求变更旁路 | CHANGE |

## 这是什么

这是引擎无关的 Flow DSL（`apiVersion: closed_loop.flow/v1`），不是 DSH 模板。
定义里只有：

- 节点、`needs` 依赖、标题、能力契约声明（`capabilities`）；
- 节点的通用指令 `instruction`；
- 通用检查：`command`（运行命令）或 `judgment`（对照 rubric 判定）；
- `human`、`retry`、`max_returns`、`output` 等流程语义。

流程中不出现 `DSH`、`agent_preset`、模型名、skill 名或 DSH 字段。节点里的
`{{capability:id@version}}` 由适配器和 `pipeline/bindings.yaml` 解析为实现。
`instruction` 和 `checks` 是通用流程内容；具体引擎如何把它们执行成模型
prompt、脚本检查或人工门，由引擎适配器负责。

## 编译到 DSH

```bash
python3 pipeline/adapters/dsh.py --root . --output pipeline/dsh-templates
```

DSH 适配器把 `command` 检查包装成 DSH 可执行的 model 检查，把 `judgment` 映射为
DSH model 检查，并生成 `pipeline/dsh-templates/*.yaml` 的
`name` / `description` / `tasks` 草稿。DSH 宿主以 YAML 保存模板，文件位于
`~/.dsh/sops/tpl-*.yaml`；注册仍走 `sop_template preview` → `create`。

## 公共约定

- 每个任务在新会话执行，`instruction` 必须自包含：路径、规则、禁止事项都写进去。
- 每个工作节点写结构化 YAML 结果，不写“已完成”这类无法校验的句子。
- 判定失败时必须非零退出/抛错；正常返回文本不能被当作成功。
- 纯检查节点只有 `checks`、没有 `instruction`。
- `human: true` 只给四类硬门：需求歧义、变更批准、Issue 延期、发布推送。
- 重试只给幂等任务；重试是新会话，必须从 YAML 恢复状态。
- 模板之间不互相启动；动态 fan-out 由调度器负责。
