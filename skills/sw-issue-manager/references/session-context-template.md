# 独立修复会话上下文模板 (Session Context Template)

`closed_loop issue` 在受理和每次状态转换时生成/刷新
`knowledge/issues/{issue_id}/session-context.md`。独立会话只读这一份文件，
不依赖上报会话的聊天记录。

## 模板

```markdown
# 独立修复会话 — ISS-YYYYMMDD-NNN

> 本文件是修复会话的唯一输入。只依据本文件与仓库事实工作，不依赖原会话上下文。

## 1. 身份

issue_id / requirement_id / ac_ids / service_id / severity /
fingerprint / escaped_from / root_cause_class

## 2. 现象与证据

{一句话现象}
- 期望: {...}
- 实际: {...}
- 检出用例: TC-...
- 证据路径: [日志/截图/网络/失败报告]

## 3. 确定性反馈环（必须先建立，再改代码）

- 命令: {一条可复现命令}
- 预期失败输出: {具体断言/异常}
- 当前复现率: {100% / 50% / 偶发}

无法建立反馈环时：列出已尝试方法，请求复现环境或抓取件；不得凭猜测改代码。

## 4. 边界

- 影响面: 仅限本 issue 的服务与行为
- 契约: 不改对外 API/事件；确需修改先走需求变更
- 数据: 测试数据可清理，不触碰生产数据
- 时间盒: 3 次假设失败后升级人工

## 5. 完成定义

- [ ] 根因写入 issue.yaml.rca，附证据
- [ ] 最小修复提交，附验证证据
- [ ] 最低层守卫用例，绑定本 issue
- [ ] fails_before（修前红）与 passes_after（修后绿）
- [ ] closed_loop trace record-run 记录执行结果
- [ ] 1 条结构化知识（含 root_cause_class 与 guard_case）

## 6. 禁止

- 未定位根因就改代码、扩大改动面
- 删除断言 / 加 skip / 降低验收标准
- 静默修改 AC 或需求以“消除”问题
- 未绑定守卫就关闭 issue
```

## 调用方式

```text
/sw-issue ISS-20261213-004
```

Controller 只传 issue id。修复会话的第一步是读取该文件并复现；复现失败
返回 `BLOCKED` 并记录缺失证据，而不是换一种方式猜测。
