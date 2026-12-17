#!/usr/bin/env python3
"""Demo adapter for design.service@1.

Reads requirement.yaml and writes the single-service design package:
design.yaml (structured, rule-checked) and design.md (reviewable document).
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import emit, fail, read_payload, relative, workspace, write_text, write_yaml

# The deterministic demo knows how to design the four criteria in intake.md.
# When you customize the scenario, extend these mappings or replace this
# adapter with a real design skill binding.
DESIGN_BY_AC = {
    "AC-1": {
        "section": "预约 API 与到期时间",
        "verification": "test_reserve_returns_active_reservation",
    },
    "AC-2": {
        "section": "重复预约拒绝",
        "verification": "test_reserve_rejects_already_reserved_book",
    },
    "AC-3": {
        "section": "取消与释放",
        "verification": "test_cancel_frees_book_for_another_user",
    },
    "AC-4": {
        "section": "不可借校验",
        "verification": "test_reserve_rejects_unavailable_book",
    },
}

TEST_COMMAND = "python3 -m unittest discover -s tests -t . -v"
ERROR_HANDLING = [
    {
        "code": "BOOK_UNAVAILABLE",
        "when": "图书不在可借集合中",
        "behavior": "拒绝预约，不创建预约记录",
    },
    {
        "code": "BOOK_ALREADY_RESERVED",
        "when": "图书已经存在有效预约",
        "behavior": "拒绝预约，不覆盖已有预约",
    },
    {
        "code": "RESERVATION_NOT_FOUND",
        "when": "取消不存在的预约",
        "behavior": "拒绝取消并返回错误码",
    },
]

TEST_CASES = [
    "test_reserve_returns_active_reservation",
    "test_reserve_rejects_already_reserved_book",
    "test_cancel_frees_book_for_another_user",
    "test_reserve_rejects_unavailable_book",
    "test_cancel_unknown_reservation_raises",
]


def _design_markdown(requirement: dict, mapping: list[dict]) -> str:
    rows = "\n".join(
        f"| {item['ac_id']} | {item['design_section']} | `{item['verification']}` |"
        for item in mapping
    )
    errors = "\n".join(
        f"| `{item['code']}` | {item['when']} | {item['behavior']} |"
        for item in ERROR_HANDLING
    )
    cases = "\n".join(f"- `{case}`" for case in TEST_CASES)
    return f"""# {requirement['title']} — 服务设计

- 需求: {requirement['id']}（revision {requirement['revision']}）
- 服务: reservation-service
- 方式: 单服务详细设计

## 1. 目标与范围

在单个 reservation-service 内提供图书预约与取消能力，覆盖需求中的
{len(requirement['acceptance_criteria'])} 条验收标准。第一期使用进程内存储，
验证 API 契约与验收行为，不实现持久化、通知和排队候补。

## 2. 验收标准与设计映射

| AC | 设计章节 | 验证方式 |
| --- | --- | --- |
{rows}

## 3. API 契约

```python
ReservationService(available_books, *, ttl=timedelta(days=3), clock=None)
reserve(book_id: str, user_id: str) -> Reservation
cancel(reservation_id: str) -> Reservation
active_reservation(book_id: str) -> Reservation | None
```

- `reserve` 在图书可借且没有有效预约时创建预约，返回 `Reservation`
  （`id`、`book_id`、`user_id`、`created_at`、`expires_at`）。
- `cancel` 删除有效预约并释放图书；不存在时抛出 `ReservationNotFoundError`。
- `active_reservation` 供查询，返回当前有效预约或 `None`。

## 4. 数据模型

```yaml
Reservation:
  id: str          # RES-0001，进程内递增
  book_id: str
  user_id: str
  created_at: datetime
  expires_at: datetime  # created_at + ttl
```

- 存储：`active_by_book`（book_id → Reservation）与 `active_by_id`。
- 时钟与 TTL 可注入，便于测试到期时间。

## 5. 错误处理

| 错误码 | 触发条件 | 处理方式 |
| --- | --- | --- |
{errors}

## 6. 关键决策

- **ADR-001：进程内存储。** 第一期只验证预约语义，不引入数据库；
  重启丢失数据，生产化时改为持久化存储 + 唯一约束。
- **ADR-002：单进程串行检查。** 同一本书的有效预约在 `reserve` 内串行创建；
  生产化时由数据库唯一约束或分布式锁兜底。
- **ADR-003：stdlib unittest。** 示例不依赖第三方测试框架，测试命令保持可移植。

## 7. 验证计划

```bash
{TEST_COMMAND}
```

覆盖的用例：

{cases}

## 8. 后续工作

- 持久化与唯一约束（并发安全）
- 到期自动释放、通知与排队候补
- 认证、多租户与可借状态管理
"""


def main() -> None:
    payload = read_payload()
    params = payload.get("params") or {}
    requirement_id = str(params.get("requirement_id") or "")
    root = workspace(payload)
    requirement_path = root / "knowledge" / "requirements" / requirement_id / "requirement.yaml"
    if not requirement_path.is_file():
        fail(
            "missing_requirement",
            f"找不到需求工件: knowledge/requirements/{requirement_id}/requirement.yaml",
        )
    requirement = yaml.safe_load(requirement_path.read_text(encoding="utf-8")) or {}
    criteria = requirement.get("acceptance_criteria") or []
    unsupported = [ac["id"] for ac in criteria if ac.get("id") not in DESIGN_BY_AC]
    if unsupported:
        fail(
            "unsupported_acceptance_criteria",
            "演示设计适配器只覆盖 AC-1..AC-4；请扩展 design.py 的映射，"
            f"或改用真实的 skill 绑定。未覆盖: {', '.join(unsupported)}",
        )

    mapping = [
        {
            "ac_id": ac["id"],
            "acceptance": ac.get("statement", ""),
            "design_section": DESIGN_BY_AC[ac["id"]]["section"],
            "verification": DESIGN_BY_AC[ac["id"]]["verification"],
        }
        for ac in criteria
    ]
    design = {
        "schema_version": 1,
        "artifact_type": "design",
        "requirement_id": requirement.get("id", requirement_id),
        "requirement_revision": requirement.get("revision", 1),
        "title": f"{requirement.get('title', requirement_id)} — 服务设计",
        "service": "reservation-service",
        "summary": "进程内图书预约服务：预约、取消、错误码与单元测试映射",
        "acceptance_mapping": mapping,
        "api": [
            {
                "name": "reserve",
                "signature": "reserve(book_id: str, user_id: str) -> Reservation",
                "behavior": "图书可借且没有有效预约时创建预约，否则抛出错误码",
            },
            {
                "name": "cancel",
                "signature": "cancel(reservation_id: str) -> Reservation",
                "behavior": "删除有效预约并释放图书，找不到时抛出错误码",
            },
        ],
        "data_model": {
            "reservation": {
                "fields": ["id", "book_id", "user_id", "created_at", "expires_at"],
                "store": "active_by_book / active_by_id（进程内）",
            }
        },
        "error_handling": ERROR_HANDLING,
        "decisions": [
            {
                "id": "ADR-001",
                "decision": "第一期使用进程内存储",
                "consequence": "重启丢失数据，生产化需要持久化与唯一约束",
            },
            {
                "id": "ADR-002",
                "decision": "单服务、单进程串行检查",
                "consequence": "跨实例并发需要数据库唯一约束或分布式锁",
            },
            {
                "id": "ADR-003",
                "decision": "测试使用标准库 unittest",
                "consequence": "验证命令不依赖第三方测试框架",
            },
        ],
        "test_plan": {
            "framework": "unittest",
            "command": TEST_COMMAND,
            "cases": TEST_CASES,
        },
    }

    design_dir = root / "knowledge" / "requirements" / requirement_id / "design"
    design_yaml = design_dir / "design.yaml"
    design_md = design_dir / "design.md"
    write_yaml(design_yaml, design)
    write_text(design_md, _design_markdown(requirement, mapping))

    emit(
        outputs={
            "requirement_id": requirement.get("id", requirement_id),
            "acceptance_criteria_mapped": [item["ac_id"] for item in mapping],
            "error_codes": [item["code"] for item in ERROR_HANDLING],
            "test_command": TEST_COMMAND,
        },
        artifacts=[
            {"kind": "design", "path": relative(payload, design_yaml)},
            {"kind": "design_document", "path": relative(payload, design_md)},
        ],
        evidence=[{"kind": "design_document", "path": relative(payload, design_md)}],
    )


if __name__ == "__main__":
    main()
