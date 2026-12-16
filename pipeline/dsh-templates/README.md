# DSH/SOP 模板草稿

由 [`../export_dsh_templates.py`](../export_dsh_templates.py) 从
`pipeline/templates/*.pipeline.yaml` 生成。每个 YAML 是 `sop_template create` 的
`name` / `description` / `tasks` 参数，并已把能力 token 解析为当前绑定的具体实现。

DSH 宿主以 YAML 保存模板，文件位于 `~/.dsh/sops/tpl-*.yaml`；`sop_template`
负责维护 `id`、版本、`created_at` 和 `versions`。不要手工编辑宿主文件，修改源规格
后重新导出，再走 `sop_template preview` → `create` 的审批流程。
