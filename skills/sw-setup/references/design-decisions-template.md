# 架构决策记录索引 (ADR Index)

ADRs are managed by the `sw-knowledge-agent` skill (`kb-log.py decision`) —
do NOT write ADR content directly in this file. Load `sw-knowledge-agent` and
use its documented command; never reference another skill's script by path.

## 设计需求与 ADR 对照

| 设计需求 | ADR 列表 | 状态 |
|---------|---------|------|
| (尚无) | (尚无) | — |

## 查询

```text
Load sw-knowledge-agent and list decision entries.
Load sw-knowledge-agent and search decisions for "{关键词}" (max 10 results).
```

## 更新方式

每次设计阶段完成后，sw-controller 将新创建的 ADR 追加到上方对照表中。
