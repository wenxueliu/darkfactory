# DSH/SOP 模板草稿

由 [`../adapters/dsh.py`](../adapters/dsh.py) 从 `pipeline/flows/*.yaml` 编译生成。每个 YAML 是 `sop_template create` 的
`name` / `description` / `tasks` 参数，并已把能力 token 解析为当前绑定的具体实现。

运行时由 `DshEngine` 通过 host bridge 提交已编译模板；桥接命令负责
`sop_template preview/create` 和 `sop_run start/get`，内核用返回的
`engine_run_id` 轮询并维护运行注册表与服务锁。协议见
[`../adapters/README.md`](../adapters/README.md)。

DSH 宿主以 YAML 保存模板，文件位于 `~/.dsh/sops/tpl-*.yaml`；`sop_template`
负责维护 `id`、版本、`created_at` 和 `versions`。不要手工编辑宿主文件，修改流程定义
后重新编译，再走 `sop_template preview` → `create` 的审批流程。
