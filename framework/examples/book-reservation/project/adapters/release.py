#!/usr/bin/env python3
"""Demo adapter for release.manage@1.

Builds the release record and notes from the requirement, design and the
verify node's test evidence. Refuses to release when tests did not pass.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import emit, fail, read_payload, relative, workspace, write_text, write_yaml

VERSION = "0.1.0"


def _release_markdown(release: dict) -> str:
    lines = [
        f"# {release['id']} 发布说明",
        "",
        f"- 需求: {release['requirement_id']}",
        f"- 版本: {release['version']}",
        f"- 状态: {release['status']}",
        f"- 测试证据: `{release['evidence']['path']}`（{release['evidence']['tests_run']} 个用例通过）",
        "",
        "## 变更",
        "",
        *[f"- {item}" for item in release["changes"]],
        "",
        "## 验收标准",
        "",
        *[f"- {item['id']}: {item['status']}" for item in release["acceptance_criteria"]],
        "",
        "## 升级与回滚",
        "",
        "- 版本: 0.1.0（首个可运行版本）",
        "- 回滚: 恢复上一版本服务代码；本版本无数据迁移",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    payload = read_payload()
    params = payload.get("params") or {}
    upstream = payload.get("upstream") or {}
    requirement_id = str(params.get("requirement_id") or "")
    release_id = str(params.get("release_id") or "")
    if not release_id:
        fail("missing_release_id", "release.manage 需要 params.release_id")

    verify = upstream.get("verify") or {}
    if not verify.get("tests_passed"):
        fail(
            "release_blocked",
            "verify 节点没有通过测试，禁止生成发布记录",
        )

    root = workspace(payload)
    requirement_path = (
        root / "knowledge" / "requirements" / requirement_id / "requirement.yaml"
    )
    if not requirement_path.is_file():
        fail(
            "missing_requirement",
            f"找不到需求工件: knowledge/requirements/{requirement_id}/requirement.yaml",
        )
    requirement = yaml.safe_load(requirement_path.read_text(encoding="utf-8")) or {}
    criteria = requirement.get("acceptance_criteria") or []
    evidence_path = verify.get("evidence") or "knowledge/evidence/unittest.log"

    release = {
        "schema_version": 1,
        "artifact_type": "release",
        "id": release_id,
        "requirement_id": requirement_id,
        "version": VERSION,
        "status": "released",
        "summary": f"{requirement.get('title', requirement_id)} 首个可运行版本",
        "changes": [
            f"实现图书预约与取消服务，覆盖 {len(criteria)} 条验收标准",
            "新增进程内预约存储、错误码与单元测试",
        ],
        "evidence": {
            "kind": "test_log",
            "path": evidence_path,
            "tests_run": verify.get("tests_run", 0),
        },
        "acceptance_criteria": [
            {
                "id": ac["id"],
                "statement": ac.get("statement", ""),
                "status": "verified",
            }
            for ac in criteria
        ],
    }

    release_dir = root / "knowledge" / "releases"
    release_path = release_dir / f"{release_id}.yaml"
    notes_path = release_dir / f"{release_id}.md"
    write_yaml(release_path, release)
    write_text(notes_path, _release_markdown(release))

    emit(
        outputs={
            "release_id": release_id,
            "version": VERSION,
            "tests_passed": True,
            "tests_run": verify.get("tests_run", 0),
        },
        artifacts=[
            {"kind": "release_record", "path": relative(payload, release_path)},
            {"kind": "release_notes", "path": relative(payload, notes_path)},
        ],
        evidence=[
            {"kind": "release_record", "path": relative(payload, release_path)},
            {"kind": "release_notes", "path": relative(payload, notes_path)},
        ],
    )


if __name__ == "__main__":
    main()
