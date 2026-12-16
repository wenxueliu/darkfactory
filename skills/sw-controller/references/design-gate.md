# 设计门禁检查

## 触发时机

设计文档完成，进入任务拆分之前。

## 门禁清单

### G1: 完整性检查

- [ ] 所有必填章节完整（设计概述、用户旅程设计、页面设计（如涉及 UI）、技术决策、架构设计、API/接口设计、状态管理、错误处理、安全设计、性能设计、测试设计（三层验收循环））
- [ ] 用户旅程覆盖完整 happy path，每个步骤标注对应 AC 编号（如标注 N/A，需检查是否确实无用户交互）
- [ ] 页面设计（如涉及 UI）至少有: 页面清单 + 每页组件清单 + 交互细节表
- [ ] Stage 1 输出: 特性设计文档完整 (`knowledge/designs/{id}/feature-design.md`)
- [ ] Stage 1 `feature-design/default` 定义包的 validator/gate PASS
- [ ] Stage 2 输出: 所有受影响服务的 per-service 设计文档完整 (`knowledge/designs/{id}/services/{svc}/design.md` × N)
- [ ] Stage 2 每个服务类型定义包的 validator/gate PASS
- [ ] Stage 3 输出: E2E 测试设计文档和门禁报告完整 (`knowledge/designs/{id}/e2e/design.md` + `gate.md`)
- [ ] Stage 3 `e2e/default` 定义包的 validator/gate PASS
- [ ] UT 设计: 每个组件 ≥ 2 用例 (1 happy + 1 error/boundary)，每个组件 ≥ 1 edge 用例
- [ ] API 测试设计: 每个端点 ≥ 3 用例 (正常 ×1 + 异常 ×1 + 认证/权限 ×1)
- [ ] API 测试 JSON 文件已生成: `knowledge/designs/{requirement_id}/services/{service_id}/tests/collection.json` × N
- [ ] E2E 测试设计: 按 `e2e/default` 定义包模板中的场景启用矩阵覆盖
- [ ] 追溯由脚本生成: `knowledge/requirements/{id}/traceability.yaml` 新鲜（源哈希匹配），每个 AC 至少被一层用例覆盖，空缺有理由
- [ ] L3 用例已写入结构化 `e2e-cases.yaml` 并通过 `closed_loop trace validate`（设计文档表格只是人读摘要）
- [ ] 禁止手写追溯矩阵；门禁只认 `closed_loop trace` 的输出
- [ ] 每个技术决策有被拒绝的替代方案和拒绝理由
- [ ] API 端点定义了请求/响应 schema 和错误码
- [ ] 状态机覆盖了所有合法转换和非法转换的防护

### G2: 可实施性检查

- [ ] 每个组件有明确的输入/输出契约
- [ ] 交互状态矩阵（如涉及 UI）覆盖了每步骤的: 正常态、加载中、空状态、错误态、边界态
- [ ] 错误处理覆盖了至少 5 种异常场景
- [ ] 部署注意事项已填写（迁移、特性开关、回滚方案至少各一项）
- [ ] UT/API/E2E 的输入/输出均为具体值，无 `{占位符}` 残留
- [ ] 每条 UT 用例附带数据构造代码块（输入 + mock + 预期输出）
- [ ] 测试数据策略已填写（数据来源、隔离方式、敏感数据处理）
- [ ] UI 自动化要素（如涉及 UI）: 可交互元素已标注 `data-testid`，E2E 用例通过 `data-testid` 定位
- [ ] E2E 用例自包含: 每个用例的 GIVEN 有具体起始数据，CLEANUP 有具体恢复语句，用例间无隐式依赖
- [ ] E2E 自定义扩展（如配置）: 配置语法有效，自定义类别/场景/钩子路径可解析
- [ ] 测试金字塔约束: L1 用例数 > L2 用例数 > L3 用例数

### G3: 安全就绪检查

- [ ] 安全设计表至少覆盖：认证、授权、输入校验、数据保护
- [ ] 每个 API 端点标注了授权要求
- [ ] 敏感数据（PII、凭证、支付）的处理方式已明确
- [ ] 安全/功能/性能设计规则由 `design.security@1`、`design.functional@1`、`design.performance@1` 评估；检查结果与证据按 Rule Pack 规则 ID 记录

### G4: 知识沉淀检查

**验证方式 — 用脚本检查而非人工目视:**

```bash
# 验证 ADR 已正确写入并可检索
python scripts/kb-search.py "{requirement_id} {设计关键词}" --type decision --json
```

确认 `total_results >= 1`（返回的 JSON 中至少有一条 decision 类型的记录）。

- [ ] `kb-search.py --type decision` 返回 ≥ 1 条记录（验证 ADR 可检索，而非仅在文件系统中存在）
- [ ] `.kb-log.jsonl` 中有本次设计的 decision 类型记录（验证 ADR 通过脚本写入，而非手动创建）
- [ ] 设计文档中有设计决策表（≥ 2 个决策）
- [ ] 开放问题已记录（不能以 "TODO" 或 "待定" 结尾而无负责人）

## 门禁输出

```
PASS: → 进入任务拆分阶段
FAIL: → 标记阻塞原因，回到设计修订。最大重试 3 轮。
       3 轮后仍未 PASS → 升级到人工决策。
```

## 输出文件

门禁结果写入 `{project-root}/knowledge/designs/{requirement_id}/feature-design-gate.md`
