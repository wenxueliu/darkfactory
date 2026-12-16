# 交付验收门禁

## 触发时机

交付检查清单全部 ✅ 后，最终部署前。

## 门禁清单

### G1: 质量门禁

- [ ] 所有 Reviewer Logic 发现: 0 P0, 0 P1
- [ ] 所有 Reviewer Security 发现: 0 P0, 0 P1
- [ ] 所有 Reviewer Performance 发现: 0 P0, 0 P1
- [ ] 单元测试 + API 测试: 100% PASS
- [ ] 集成测试: 100% PASS or SKIP (有理由)
- [ ] AI 代码 acceptance rate ≥ 70%

### G2: 文档门禁

- [ ] CHANGELOG/Release Notes 已编写（面向用户，非面向开发者）
- [ ] 知识库已更新（至少 1 条 pattern/decision/lesson）
- [ ] README/配置文档反映最新状态

### G3: 部署门禁

- [ ] 数据库迁移回滚已测试
- [ ] 监控/告警已配置
- [ ] 回滚方案已确认（回滚负责人 + 预估时间）
- [ ] 特性开关已就绪（如适用）

### G4: 合规门禁

- [ ] 无已知高危安全漏洞
- [ ] 敏感数据处理合规
- [ ] 依赖项许可证检查通过

### G5: 闭环门禁 (Traceability & Guard Closure)

**验证方式 — 用脚本，不靠目视：**

```bash
python3 -m closed_loop trace check --requirement {requirement_id} --max-age-days 7
python3 -m closed_loop trace orphans
python3 -m closed_loop issue check --requirement {requirement_id}
```

- [ ] `closed_loop trace check` 返回 `PASS`（AC 覆盖 / 执行结果 / 问题闭合 三项全绿）
- [ ] 每个 AC 至少被一个 active 用例覆盖；P0 AC 必须覆盖到执行层
- [ ] 每个 active 用例最近一次结果 PASS，且证据不超过 7 天
- [ ] `open_issues = 0`，或 `deferred` 已有人工签字并写入 Release Notes
- [ ] 每个 `closed` issue 都有 guard case 与 `fails_before/passes_after` 证据
- [ ] 无孤儿 AC、孤儿用例、孤儿守卫
- [ ] Release Notes 列出本轮逃逸缺陷、守卫位置、残留风险

**不可豁免：** 追溯与守卫缺口不能靠人工签字跳过；只能补用例/补守卫，
或先把问题降级为 `deferred` 并由人明确接受风险。

## 门禁输出

```
PASS: → 执行部署
FAIL: → 标记阻塞原因。最大重试 2 轮。
       P0/P1 安全问题 → 立即阻塞，不容许跳过
       G5 追溯/守卫缺口 → 立即阻塞，不容许人工跳过
       其他 FAIL → 可人工签字跳过（需记录理由）
```

## 输出文件

门禁结果写入 `{project-root}/knowledge/requirements/{requirement_id}/delivery-gate.md`
