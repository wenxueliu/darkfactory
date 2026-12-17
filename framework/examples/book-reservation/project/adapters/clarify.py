#!/usr/bin/env python3
"""Demo adapter for discovery.clarify@1.

Turns knowledge/requirements/<REQ>/intake.md into the structured requirement
artifacts. The intake format understood here is intentionally small; a real
binding replaces this script with sw-requirements-clarifier.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import emit, fail, read_payload, relative, workspace, write_text, write_yaml

AC_LINE = re.compile(r"^- (AC-\d+) \((P[0-3]), ([^)]+)\):\s*(.+)$")
REQUIREMENT_ID = re.compile(r"^REQ-\d{8}-\d{3}$")


def _sections(markdown: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(lines).strip()
            current = line[3:].strip()
            lines = []
        elif current is not None:
            lines.append(line)
    if current is not None:
        sections[current] = "\n".join(lines).strip()
    return sections


def _bullets(text: str) -> list[str]:
    return [
        line[2:].strip()
        for line in text.splitlines()
        if line.startswith("- ") and line[2:].strip()
    ]


def _acceptance_criteria(text: str) -> list[dict]:
    criteria: list[dict] = []
    for line in text.splitlines():
        match = AC_LINE.match(line.strip())
        if not match:
            continue
        layers = [
            item.strip()
            for item in match.group(3).split(",")
            if item.strip()
        ]
        criteria.append(
            {
                "id": match.group(1),
                "priority": match.group(2),
                "verification_layers": layers,
                "statement": match.group(4).strip(),
            }
        )
    return criteria


def _requirement_markdown(requirement: dict) -> str:
    lines = [
        f"# {requirement['title']}",
        "",
        f"- 需求 ID: {requirement['id']}",
        f"- 版本: {requirement['revision']}",
        f"- 状态: {requirement['status']}",
        f"- 来源: {requirement['source']}",
        "",
        "## 验收标准",
        "",
        "| AC | 优先级 | 验证层 | 标准 |",
        "| --- | --- | --- | --- |",
    ]
    for ac in requirement["acceptance_criteria"]:
        layers = ", ".join(ac["verification_layers"])
        lines.append(
            f"| {ac['id']} | {ac['priority']} | {layers} | {ac['statement']} |"
        )
    lines += ["", "## 非目标", ""]
    lines += [f"- {item}" for item in requirement["non_goals"]]
    lines += ["", "## 并发与一致性", "", requirement["concurrency_policy"] or "不适用"]
    lines += ["", "## 服务范围", ""]
    lines += [f"- {service}" for service in requirement["services"]]
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    payload = read_payload()
    params = payload.get("params") or {}
    requirement_id = str(params.get("requirement_id") or "")
    if not REQUIREMENT_ID.match(requirement_id):
        fail(
            "invalid_requirement_id",
            f"requirement_id 不符合 REQ-YYYYMMDD-NNN: {requirement_id!r}",
        )

    root = workspace(payload)
    requirement_dir = root / "knowledge" / "requirements" / requirement_id
    intake_path = requirement_dir / "intake.md"
    if not intake_path.is_file():
        fail(
            "missing_intake",
            f"缺少原始需求文件: knowledge/requirements/{requirement_id}/intake.md",
        )

    markdown = intake_path.read_text(encoding="utf-8")
    title = next(
        (line[2:].strip() for line in markdown.splitlines() if line.startswith("# ")),
        requirement_id,
    )
    sections = _sections(markdown)
    criteria = _acceptance_criteria(sections.get("验收标准", ""))
    if not criteria:
        fail(
            "missing_acceptance_criteria",
            "验收标准为空或格式不符合 '- AC-N (P0, L1_UT): 描述'",
        )

    non_goals = _bullets(sections.get("非目标", ""))
    services = _bullets(sections.get("服务范围", "")) or ["unspecified-service"]
    concurrency_policy = sections.get("并发与一致性", "").strip()
    requirement = {
        "schema_version": 1,
        "artifact_type": "requirement",
        "id": requirement_id,
        "title": title,
        "revision": 1,
        "status": "clarified",
        "priority": "P1",
        "services": services,
        "multi_service": len(services) > 1,
        "concurrency": bool(concurrency_policy),
        "concurrency_policy": concurrency_policy,
        "acceptance_criteria": criteria,
        "non_goals": non_goals,
        "source": relative(payload, intake_path),
    }

    requirement_yaml = requirement_dir / "requirement.yaml"
    requirement_md = requirement_dir / "requirement.md"
    write_yaml(requirement_yaml, requirement)
    write_text(requirement_md, _requirement_markdown(requirement))

    emit(
        outputs={
            "requirement_id": requirement_id,
            "title": title,
            "revision": requirement["revision"],
            "ac_ids": [ac["id"] for ac in criteria],
            "services": services,
        },
        artifacts=[
            {"kind": "requirement", "path": relative(payload, requirement_yaml)},
            {"kind": "requirement_markdown", "path": relative(payload, requirement_md)},
        ],
        evidence=[
            {"kind": "requirement_document", "path": relative(payload, requirement_md)}
        ],
    )


if __name__ == "__main__":
    main()
