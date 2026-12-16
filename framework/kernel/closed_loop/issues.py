#!/usr/bin/env python3
"""Manage the defect lifecycle and its guard binding.

Layout owned by this script (see ``references/issue-schema.md``):

    knowledge/issues/ISS-YYYYMMDD-NNN/issue.yaml        # authoritative record
    knowledge/issues/ISS-YYYYMMDD-NNN/issue.md          # generated human report
    knowledge/issues/ISS-YYYYMMDD-NNN/session-context.md # independent-session handoff
    knowledge/issues/ISS-YYYYMMDD-NNN/events.jsonl      # append-only transitions
    knowledge/issues/index.yaml                         # derived aggregate

Exit codes: 0 = ok/pass, 1 = violations, 2 = usage or IO error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover - depends on install environment
    raise RuntimeError("closed_loop issue requires PyYAML >= 6.0") from exc


SCHEMA_VERSION = 1
ISSUE_ID_RE = re.compile(r"^ISS-\d{8}-\d{3}$")
AC_ID_RE = re.compile(r"\bAC-\d+\b")
CASE_ID_RE = re.compile(r"^TC-(?P<req>.+)-(?P<layer>L1|L2|L3)-(?P<seq>\d{3})$")

SEVERITIES = ("P0", "P1", "P2", "P3")
SOURCES = ("iteration-test", "production", "review", "monitoring", "user-report", "design")
STATUSES = (
    "reported", "triaged", "rca_confirmed", "fix_verified", "guard_bound",
    "closed", "duplicate", "wontfix", "deferred",
)
CLOSED = {"closed", "duplicate", "wontfix"}
ESCAPE_LAYERS = ("none", "design", "L1_UT", "L2_API", "L3_UI")

ISSUE_DIR = Path("knowledge/issues")
REQUIREMENTS_DIR = Path("knowledge/requirements")
TEST_CASE_DIR = Path("knowledge/test-cases")
TRACKER = Path("knowledge/requirements-tracker.yaml")


class IssueError(RuntimeError):
    """Raised when an operation would break the defect contract."""


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise IssueError(f"cannot read YAML {path}: {exc}") from exc


def _write_yaml(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _require_file(project_root: Path, value: str, field: str) -> str:
    if not value:
        raise IssueError(f"{field} is required")
    path = (project_root / value).resolve()
    try:
        path.relative_to(project_root.resolve())
    except ValueError as exc:
        raise IssueError(f"{field} must stay inside the project: {value}") from exc
    if not path.exists():
        raise IssueError(f"{field} does not exist: {value}")
    return value


def _tracker_requirements(project_root: Path) -> dict[str, dict[str, Any]]:
    path = project_root / TRACKER
    if not path.is_file():
        return {}
    data = _read_yaml(path) or {}
    raw = data.get("requirements") if isinstance(data, dict) else None
    result: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(value, dict):
                result[str(value.get("id", key))] = value
    elif isinstance(raw, list):
        for value in raw:
            if isinstance(value, dict) and value.get("id"):
                result[str(value["id"])] = value
    return result


def _requirement_acs(project_root: Path, requirement_id: str) -> set[str]:
    path = project_root / REQUIREMENTS_DIR / requirement_id / "requirement.md"
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8", errors="replace")
    return {match.group(0) for match in AC_ID_RE.finditer(text)}


def _all_issues(project_root: Path) -> dict[str, dict[str, Any]]:
    root = project_root / ISSUE_DIR
    issues: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return issues
    for path in sorted(root.glob("*/issue.yaml")):
        data = _read_yaml(path)
        if isinstance(data, dict) and data.get("id"):
            data["_path"] = str(path)
            issues[str(data["id"])] = data
    return issues


def _issue_dir(project_root: Path, issue_id: str) -> Path:
    return project_root / ISSUE_DIR / issue_id


def _save_issue(project_root: Path, data: dict[str, Any]) -> Path:
    data.pop("_path", None)
    data["updated_at"] = _now()
    path = _issue_dir(project_root, str(data["id"])) / "issue.yaml"
    _write_yaml(path, data)
    directory = path.parent
    (directory / "issue.md").write_text(_render_issue_md(data), encoding="utf-8")
    (directory / "session-context.md").write_text(_render_session_context(data),
                                                  encoding="utf-8")
    return path


def _append_event(project_root: Path, issue_id: str, event: str,
                  detail: dict[str, Any] | None = None) -> None:
    directory = _issue_dir(project_root, issue_id)
    directory.mkdir(parents=True, exist_ok=True)
    line = json.dumps({
        "at": _now(),
        "event": event,
        "detail": detail or {},
    }, ensure_ascii=False)
    with (directory / "events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def _case_index(project_root: Path) -> dict[str, dict[str, Any]]:
    """Minimal case lookup (shards + E2E documents)."""
    cases: dict[str, dict[str, Any]] = {}
    root = project_root / TEST_CASE_DIR
    if root.is_dir():
        for path in sorted(root.glob("*.y*ml")):
            if path.name == "index.yaml":
                continue
            data = _read_yaml(path)
            if isinstance(data, dict) and data.get("id"):
                data["_source"] = str(path)
                cases[str(data["id"])] = data
    requirements = project_root / REQUIREMENTS_DIR
    if requirements.is_dir():
        for path in sorted(requirements.glob("*/e2e-cases.yaml")):
            document = _read_yaml(path)
            for case in (document or {}).get("cases") or []:
                if isinstance(case, dict) and case.get("id"):
                    case["_source"] = str(path)
                    cases[str(case["id"])] = case
    return cases


def _bind_guard(project_root: Path, case_id: str, issue_id: str) -> None:
    for path in sorted((project_root / TEST_CASE_DIR).glob("*.y*ml")):
        if path.name == "index.yaml":
            continue
        data = _read_yaml(path)
        if isinstance(data, dict) and data.get("id") == case_id:
            guards = data.setdefault("guards", [])
            if issue_id not in guards:
                guards.append(issue_id)
            data["updated_at"] = _now()
            _write_yaml(path, data)
            return
    for path in sorted((project_root / REQUIREMENTS_DIR).glob("*/e2e-cases.yaml")):
        document = _read_yaml(path)
        if not isinstance(document, dict):
            continue
        changed = False
        for case in document.get("cases") or []:
            if isinstance(case, dict) and case.get("id") == case_id:
                guards = case.setdefault("guards", [])
                if issue_id not in guards:
                    guards.append(issue_id)
                case["updated_at"] = _now()
                changed = True
        if changed:
            _write_yaml(path, document)
            return
    raise IssueError(f"case not found while binding guard: {case_id}")


def _fingerprint(service: str, component: str | None, error_class: str | None,
                 message: str | None, frame: str | None) -> str:
    normalized = " ".join((message or "").split()).lower()
    payload = "|".join([
        service.strip().lower(),
        (component or "").strip().lower(),
        (error_class or "").strip().lower(),
        normalized,
        (frame or "").strip(),
    ])
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _next_issue_id(project_root: Path) -> str:
    date = datetime.now(timezone.utc).strftime("%Y%m%d")
    existing = set(_all_issues(project_root))
    counter = 1
    while f"ISS-{date}-{counter:03d}" in existing:
        counter += 1
    return f"ISS-{date}-{counter:03d}"


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #


def _render_issue_md(issue: dict[str, Any]) -> str:
    detected = issue.get("detected_by") or {}
    fix = issue.get("fix") or {}
    rca = issue.get("rca") or {}
    guards = issue.get("guards") or []
    lines = [
        f"# {issue['id']}: {issue.get('title', '')}",
        "",
        "| 字段 | 值 |",
        "|------|----|",
        f"| 状态 | `{issue.get('status')}` |",
        f"| 严重级别 | `{issue.get('severity')}` |",
        f"| 来源 | `{issue.get('source')}` |",
        f"| 需求 | `{issue.get('requirement_id')}` |",
        f"| AC | {', '.join(issue.get('ac_ids') or []) or '—'} |",
        f"| 服务 | `{issue.get('service_id')}` |",
        f"| 漏测归因 | `{issue.get('escaped_from', 'unknown')}` |",
        f"| 指纹 | `{issue.get('fingerprint', '')}` |",
        "",
        "## 现象",
        "",
        issue.get("summary") or "(待补充)",
        "",
        "## 期望 vs 实际",
        "",
        f"- 期望: {issue.get('expected') or '(待补充)'}",
        f"- 实际: {issue.get('actual') or '(待补充)'}",
        "",
        "## 检出证据",
        "",
        f"- 用例: `{detected.get('case_id') or '—'}`",
        f"- 证据: {', '.join(f'`{item}`' for item in detected.get('evidence') or []) or '—'}",
        "",
        "## 根因",
        "",
        rca.get("summary") or "(未确认)",
        "",
        "## 修复",
        "",
        f"- 提交: `{fix.get('commit') or '—'}`",
        f"- 说明: {fix.get('summary') or '—'}",
        "",
        "## 守卫",
        "",
        f"- 用例: {', '.join(f'`{item}`' for item in guards) or '—'}",
        f"- 修前复现: `{(issue.get('guard_proof') or {}).get('fails_before') or '—'}`",
        f"- 修后通过: `{(issue.get('guard_proof') or {}).get('passes_after') or '—'}`",
        "",
        "## 知识沉淀",
        "",
        f"- {issue.get('knowledge_entry') or '(未写入)'}",
        "",
    ]
    return "\n".join(lines)


def _render_session_context(issue: dict[str, Any]) -> str:
    detected = issue.get("detected_by") or {}
    fix = issue.get("fix") or {}
    lines = [
        f"# 独立修复会话 — {issue['id']}",
        "",
        "> 本文件是修复会话的**唯一输入**。只依据本文件与仓库事实工作，不依赖原会话上下文。",
        "",
        "## 1. 身份",
        "",
        "```yaml",
        f"issue_id: {issue['id']}",
        f"requirement_id: {issue.get('requirement_id')}",
        f"ac_ids: {issue.get('ac_ids') or []}",
        f"service_id: {issue.get('service_id')}",
        f"severity: {issue.get('severity')}",
        f"fingerprint: {issue.get('fingerprint', '')}",
        f"escaped_from: {issue.get('escaped_from', 'unknown')}",
        "```",
        "",
        "## 2. 现象与证据",
        "",
        issue.get("summary") or "(待补充)",
        "",
        f"- 期望: {issue.get('expected') or '(待补充)'}",
        f"- 实际: {issue.get('actual') or '(待补充)'}",
        f"- 检出用例: `{detected.get('case_id') or '—'}`",
        f"- 证据路径: {', '.join(f'`{item}`' for item in detected.get('evidence') or []) or '—'}",
        "",
        "## 3. 确定性反馈环（必须先建立，再改代码）",
        "",
        "- 命令: `{待填写}`",
        "- 预期失败输出: `{待填写}`",
        "- 当前复现率: `{待填写}`",
        "",
        "## 4. 边界",
        "",
        "- 影响面: 仅限本 issue 声明的服务与行为；不顺手重构无关模块。",
        "- 契约: 不得修改对外 API/事件契约；确需修改时先走需求变更。",
        "- 数据: 测试数据必须可清理，不触碰生产数据。",
        "- 时间盒: 3 次假设失败后升级人工，不得无限试错。",
        "",
        "## 5. 完成定义（DoD）",
        "",
        "- [ ] 根因写入 `issue.yaml.rca`，附证据",
        "- [ ] 最小修复提交，附验证证据",
        "- [ ] 在能拦住它的最低层新增/修正守卫用例，并绑定本 issue",
        "- [ ] 提供 `fails_before`（修前红）与 `passes_after`（修后绿）证据",
        "- [ ] 登记/更新用例，执行 `python3 -m closed_loop trace record-run`",
        "- [ ] 写 1 条结构化知识（含 `guard_case` 与 `root_cause_class`）",
        "",
        "## 6. 禁止",
        "",
        "- 未定位根因就改代码、扩大改动面；",
        "- 删除断言、加 skip、降低验收标准；",
        "- 静默修改 AC/需求以“消除”问题；",
        "- 未绑定守卫就关闭 issue。",
        "",
        "## 7. 当前修复记录",
        "",
        f"- 提交: `{fix.get('commit') or '—'}`",
        f"- 说明: {fix.get('summary') or '—'}",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# derived index and tracker
# --------------------------------------------------------------------------- #


def _write_index(project_root: Path, issues: dict[str, dict[str, Any]]) -> None:
    index = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "total": len(issues),
        "open": sorted(
            issue_id for issue_id, issue in issues.items()
            if issue.get("status") not in CLOSED
        ),
        "by_requirement": {},
        "issues": {
            issue_id: {
                "title": issue.get("title"),
                "requirement_id": issue.get("requirement_id"),
                "ac_ids": issue.get("ac_ids"),
                "service_id": issue.get("service_id"),
                "severity": issue.get("severity"),
                "status": issue.get("status"),
                "escaped_from": issue.get("escaped_from"),
                "fingerprint": issue.get("fingerprint"),
                "guards": issue.get("guards"),
            }
            for issue_id, issue in sorted(issues.items())
        },
    }
    for issue in issues.values():
        requirement_id = str(issue.get("requirement_id"))
        index["by_requirement"][requirement_id] = (
            index["by_requirement"].get(requirement_id, 0) + 1
        )
    _write_yaml(project_root / ISSUE_DIR / "index.yaml", index)


def _update_tracker(project_root: Path) -> None:
    path = project_root / TRACKER
    if not path.is_file():
        return
    tracker = _read_yaml(path) or {}
    issues = _all_issues(project_root)
    open_by_requirement: dict[str, list[str]] = {}
    for issue_id, issue in issues.items():
        if issue.get("status") in CLOSED:
            continue
        open_by_requirement.setdefault(str(issue.get("requirement_id")), []).append(issue_id)

    raw = tracker.get("requirements")
    records: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        records = [value for value in raw.values() if isinstance(value, dict)]
    elif isinstance(raw, list):
        records = [value for value in raw if isinstance(value, dict)]
    for record in records:
        requirement_id = str(record.get("id"))
        verification = record.setdefault("verification", {})
        verification["open_issues"] = len(open_by_requirement.get(requirement_id, []))
        verification["open_issue_ids"] = sorted(open_by_requirement.get(requirement_id, []))
    tracker["updated_at"] = _now()
    _write_yaml(path, tracker)


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #


def _validate_issue(issue: dict[str, Any], issues: dict[str, dict[str, Any]],
                    case_ids: set[str], project_root: Path) -> list[str]:
    problems: list[str] = []
    issue_id = str(issue.get("id"))
    if not ISSUE_ID_RE.fullmatch(issue_id):
        problems.append(f"{issue_id}: invalid issue id")
    if issue.get("status") not in STATUSES:
        problems.append(f"{issue_id}: invalid status {issue.get('status')!r}")
    if issue.get("severity") not in SEVERITIES:
        problems.append(f"{issue_id}: invalid severity {issue.get('severity')!r}")
    if issue.get("source") not in SOURCES:
        problems.append(f"{issue_id}: invalid source {issue.get('source')!r}")
    if not issue.get("requirement_id"):
        problems.append(f"{issue_id}: missing requirement_id")
    if not issue.get("service_id"):
        problems.append(f"{issue_id}: missing service_id")
    if not issue.get("title"):
        problems.append(f"{issue_id}: missing title")

    status = issue.get("status")
    triaged_states = {"triaged", "rca_confirmed", "fix_verified", "guard_bound", "closed"}
    if status in triaged_states:
        if issue.get("escaped_from") not in ESCAPE_LAYERS or issue.get("escaped_from") == "unknown":
            problems.append(f"{issue_id}: {status} without a valid escaped_from")
        if not issue.get("fingerprint"):
            problems.append(f"{issue_id}: {status} without a fingerprint")
    if status in {"rca_confirmed", "fix_verified", "guard_bound", "closed"}:
        rca = issue.get("rca") or {}
        if not (rca.get("summary") and rca.get("evidence")):
            problems.append(f"{issue_id}: {status} without rca.summary and rca.evidence")
    if status in {"fix_verified", "guard_bound", "closed"}:
        fix = issue.get("fix") or {}
        if not (fix.get("commit") and fix.get("evidence")):
            problems.append(f"{issue_id}: {status} without fix.commit and fix.evidence")
    if status in {"guard_bound", "closed"}:
        if not issue.get("guards"):
            problems.append(f"{issue_id}: {status} without a guard case")
        proof = issue.get("guard_proof") or {}
        if not (proof.get("fails_before") and proof.get("passes_after")):
            problems.append(f"{issue_id}: {status} without fails_before/passes_after evidence")
        for case_id in issue.get("guards") or []:
            if case_id not in case_ids:
                problems.append(f"{issue_id}: guard case not found: {case_id}")
    if status == "closed" and not issue.get("knowledge_entry"):
        problems.append(f"{issue_id}: closed without knowledge_entry")
    for label, value in (
        ("rca.evidence", (issue.get("rca") or {}).get("evidence")),
        ("fix.evidence", (issue.get("fix") or {}).get("evidence")),
        ("guard_proof.fails_before", (issue.get("guard_proof") or {}).get("fails_before")),
        ("guard_proof.passes_after", (issue.get("guard_proof") or {}).get("passes_after")),
        ("knowledge_entry", issue.get("knowledge_entry")),
    ):
        if value and not (project_root / str(value)).exists():
            problems.append(f"{issue_id}: {label} file is missing: {value}")
    if status == "duplicate":
        target = issue.get("duplicate_of")
        if target not in issues:
            problems.append(f"{issue_id}: duplicate_of is missing or unknown")
    if status in {"deferred", "wontfix"}:
        approval = issue.get("approval") or {}
        if not (approval.get("by") and approval.get("reason")):
            problems.append(f"{issue_id}: {status} requires approval.by and approval.reason")
    return problems


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def cmd_new(project_root: Path, args: argparse.Namespace) -> int:
    requirements = _tracker_requirements(project_root)
    if not requirements:
        raise IssueError("requirements-tracker.yaml is missing or empty")
    if args.requirement not in requirements:
        raise IssueError(f"unknown requirement: {args.requirement}")
    acs = _requirement_acs(project_root, args.requirement)
    for ac_id in args.ac or []:
        if acs and ac_id not in acs:
            raise IssueError(
                f"{ac_id} is not defined in {args.requirement}/requirement.md; "
                "update the requirement before filing this issue"
            )
    cases = _case_index(project_root)
    if args.case:
        if args.case not in cases:
            raise IssueError(f"detected case not found in the case registry: {args.case}")
        if cases[args.case].get("requirement_id") != args.requirement:
            raise IssueError("detected case belongs to a different requirement")

    issue_id = _next_issue_id(project_root)
    evidence = [item for item in (args.evidence or []) if item]
    for item in evidence:
        _require_file(project_root, item, "evidence")
    issue = {
        "schema_version": SCHEMA_VERSION,
        "id": issue_id,
        "title": args.title,
        "summary": args.summary or "",
        "status": "reported",
        "severity": args.severity,
        "source": args.source,
        "requirement_id": args.requirement,
        "ac_ids": args.ac or [],
        "service_id": args.service,
        "component": args.component or "",
        "escaped_from": "unknown",
        "root_cause_class": "",
        "fingerprint": "",
        "detected_by": {
            "case_id": args.case,
            "evidence": evidence,
        },
        "expected": args.expected or "",
        "actual": args.actual or "",
        "rca": {},
        "fix": {},
        "guards": [],
        "guard_proof": {},
        "duplicate_of": None,
        "recurrence_of": None,
        "knowledge_entry": None,
        "approval": {},
        "created_at": _now(),
        "updated_at": _now(),
    }
    directory = _issue_dir(project_root, issue_id)
    (directory / "evidence").mkdir(parents=True, exist_ok=True)
    _save_issue(project_root, issue)
    _append_event(project_root, issue_id, "reported", {
        "source": args.source,
        "severity": args.severity,
    })
    _write_index(project_root, _all_issues(project_root))
    _update_tracker(project_root)
    print(issue_id)
    return 0


def _load(project_root: Path, issue_id: str) -> dict[str, Any]:
    path = _issue_dir(project_root, issue_id) / "issue.yaml"
    if not path.is_file():
        raise IssueError(f"issue not found: {issue_id}")
    data = _read_yaml(path)
    if not isinstance(data, dict):
        raise IssueError(f"issue record is not a mapping: {path}")
    return data


def _transition(issue: dict[str, Any], allowed: set[str], target: str) -> None:
    current = str(issue.get("status"))
    if current not in allowed:
        raise IssueError(f"cannot transition {issue.get('id')} from {current} to {target}")


def cmd_triage(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    _transition(issue, {"reported"}, "triaged")
    escaped = args.escaped_from
    if escaped not in ESCAPE_LAYERS:
        raise IssueError(f"invalid escaped_from: {escaped}")
    if not args.root_cause_class:
        raise IssueError("root_cause_class is required")
    if args.ac:
        acs = _requirement_acs(project_root, str(issue.get("requirement_id")))
        for ac_id in args.ac:
            if acs and ac_id not in acs:
                raise IssueError(f"unknown AC for this requirement: {ac_id}")
        issue["ac_ids"] = args.ac
    fingerprint = args.fingerprint or _fingerprint(
        str(issue.get("service_id")), args.component or issue.get("component"),
        args.error_class, args.message, args.frame,
    )
    duplicates = [
        other_id for other_id, other in _all_issues(project_root).items()
        if other_id != issue["id"] and other.get("fingerprint") == fingerprint
        and other.get("status") not in {"duplicate"}
    ]
    issue.update({
        "status": "triaged",
        "escaped_from": escaped,
        "root_cause_class": args.root_cause_class,
        "fingerprint": fingerprint,
        "recurrence_of": duplicates[0] if duplicates else issue.get("recurrence_of"),
    })
    if args.component:
        issue["component"] = args.component
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], "triaged", {
        "escaped_from": escaped,
        "fingerprint": fingerprint,
        "duplicates": duplicates,
    })
    _write_index(project_root, _all_issues(project_root))
    print(f"{issue['id']} triaged (fingerprint={fingerprint}"
          f"{', recurrence_of=' + duplicates[0] if duplicates else ''})")
    return 0


def cmd_rca(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    _transition(issue, {"triaged"}, "rca_confirmed")
    evidence = _require_file(project_root, args.evidence, "rca.evidence")
    if not args.summary.strip():
        raise IssueError("rca summary must not be empty")
    issue.update({"status": "rca_confirmed", "rca": {
        "summary": args.summary.strip(),
        "evidence": evidence,
        "confirmed_at": _now(),
    }})
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], "rca_confirmed", {"evidence": evidence})
    _write_index(project_root, _all_issues(project_root))
    print(f"{issue['id']} rca_confirmed")
    return 0


def cmd_fix(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    _transition(issue, {"rca_confirmed"}, "fix_verified")
    evidence = _require_file(project_root, args.evidence, "fix.evidence")
    if not args.commit.strip():
        raise IssueError("fix.commit is required")
    issue.update({"status": "fix_verified", "fix": {
        "commit": args.commit,
        "summary": args.summary or "",
        "evidence": evidence,
        "verified_at": _now(),
    }})
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], "fix_verified", {"commit": args.commit})
    _write_index(project_root, _all_issues(project_root))
    print(f"{issue['id']} fix_verified")
    return 0


def cmd_guard(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    _transition(issue, {"fix_verified"}, "guard_bound")
    cases = _case_index(project_root)
    if args.case not in cases:
        raise IssueError(f"guard case not found in the case registry: {args.case}")
    case = cases[args.case]
    if case.get("requirement_id") != issue.get("requirement_id"):
        raise IssueError("guard case must belong to the same requirement")
    if case.get("status") != "active":
        raise IssueError("guard case must be active")
    fails_before = getattr(args, "fails_before", None)
    passes_after = getattr(args, "passes_after", None)
    if getattr(args, "proof_json", None):
        try:
            proof = json.loads((project_root / args.proof_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise IssueError(f"cannot read proof JSON: {exc}") from exc
        if not isinstance(proof, dict) or not proof.get("verified"):
            raise IssueError("proof JSON is not verified")
        if proof.get("case_id") != args.case:
            raise IssueError("proof JSON belongs to a different case")
        paths = proof.get("guard_proof") or {}
        fails_before = paths.get("fails_before")
        passes_after = paths.get("passes_after")
    if not (fails_before and passes_after):
        raise IssueError("guard requires --fails-before and --passes-after, or --proof-json")
    fails_before = _require_file(project_root, fails_before, "guard_proof.fails_before")
    passes_after = _require_file(project_root, passes_after, "guard_proof.passes_after")
    _bind_guard(project_root, args.case, issue["id"])
    issue.update({
        "status": "guard_bound",
        "guards": sorted(set(issue.get("guards") or []) | {args.case}),
        "guard_proof": {
            "fails_before": fails_before,
            "passes_after": passes_after,
            "recorded_at": _now(),
        },
    })
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], "guard_bound", {"case": args.case})
    _write_index(project_root, _all_issues(project_root))
    print(f"{issue['id']} guard_bound -> {args.case}")
    return 0


def cmd_close(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    _transition(issue, {"guard_bound"}, "closed")
    cases = _case_index(project_root)
    for case_id in issue.get("guards") or []:
        case = cases.get(case_id)
        if case is None:
            raise IssueError(f"guard case not found: {case_id}")
        last_run = case.get("last_run") or {}
        if last_run.get("result") != "pass" or not last_run.get("evidence"):
            raise IssueError(
                f"guard {case_id} has no passing run with evidence; "
                "record it with closed_loop trace record-run or collect before closing"
            )
    knowledge = _require_file(project_root, args.knowledge, "knowledge_entry")
    issue.update({
        "status": "closed",
        "knowledge_entry": knowledge,
        "closed_at": _now(),
    })
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], "closed", {"knowledge": knowledge})
    _write_index(project_root, _all_issues(project_root))
    _update_tracker(project_root)
    print(f"{issue['id']} closed")
    return 0


def cmd_terminal(project_root: Path, args: argparse.Namespace, status: str) -> int:
    issue = _load(project_root, args.id)
    if issue.get("status") in CLOSED:
        raise IssueError(f"{issue['id']} is already {issue.get('status')}")
    if status == "duplicate":
        if args.of not in _all_issues(project_root):
            raise IssueError(f"duplicate target not found: {args.of}")
        issue["duplicate_of"] = args.of
    if status in {"deferred", "wontfix"}:
        if not (args.reason and args.approved_by):
            raise IssueError(f"{status} requires --reason and --approved-by")
        issue["approval"] = {
            "by": args.approved_by,
            "reason": args.reason,
            "at": _now(),
        }
    issue["status"] = status
    _save_issue(project_root, issue)
    _append_event(project_root, issue["id"], status,
                  {"detail": getattr(args, "reason", None) or getattr(args, "of", None) or ""})
    _write_index(project_root, _all_issues(project_root))
    _update_tracker(project_root)
    print(f"{issue['id']} -> {status}")
    return 0


def cmd_handoff(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    path = _issue_dir(project_root, args.id) / "session-context.md"
    path.write_text(_render_session_context(issue), encoding="utf-8")
    print(path)
    return 0


def cmd_status(project_root: Path, args: argparse.Namespace) -> int:
    issue = _load(project_root, args.id)
    print(json.dumps(issue, ensure_ascii=False, indent=2))
    return 0


def cmd_list(project_root: Path, args: argparse.Namespace) -> int:
    issues = _all_issues(project_root)
    rows = []
    for issue_id, issue in sorted(issues.items()):
        if args.requirement and issue.get("requirement_id") != args.requirement:
            continue
        if args.open and issue.get("status") in CLOSED:
            continue
        rows.append({
            "id": issue_id,
            "status": issue.get("status"),
            "severity": issue.get("severity"),
            "requirement_id": issue.get("requirement_id"),
            "service_id": issue.get("service_id"),
            "escaped_from": issue.get("escaped_from"),
            "title": issue.get("title"),
        })
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_check(project_root: Path, args: argparse.Namespace) -> int:
    issues = _all_issues(project_root)
    cases = _case_index(project_root)
    case_ids = set(cases)
    problems: list[str] = []
    for issue in issues.values():
        if args.requirement and issue.get("requirement_id") != args.requirement:
            continue
        problems.extend(_validate_issue(issue, issues, case_ids, project_root))
        for case_id in issue.get("guards") or []:
            case = cases.get(case_id)
            if case and case.get("requirement_id") != issue.get("requirement_id"):
                problems.append(
                    f"{issue['id']}: guard {case_id} belongs to "
                    f"{case.get('requirement_id')}, not {issue.get('requirement_id')}"
                )
            if issue.get("status") == "closed" and case:
                last_run = case.get("last_run") or {}
                if last_run.get("result") != "pass" or not last_run.get("evidence"):
                    problems.append(
                        f"{issue['id']}: closed guard {case_id} has no passing run"
                    )
    payload = {
        "total": len(issues),
        "open": sorted(
            issue_id for issue_id, issue in issues.items()
            if issue.get("status") not in CLOSED
        ),
        "passed": not problems,
        "problems": problems,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["passed"] else 1


def cmd_index(project_root: Path) -> int:
    issues = _all_issues(project_root)
    _write_index(project_root, issues)
    _update_tracker(project_root)
    print(f"indexed {len(issues)} issues")
    return 0


def cmd_fingerprint(args: argparse.Namespace) -> int:
    print(_fingerprint(args.service, args.component, args.error_class,
                       args.message, args.frame))
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop issue",
                                     description="Defect lifecycle and guard binding")
    parser.add_argument("--project-root", type=Path, default=Path("."))
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="file a new issue")
    new.add_argument("--title", required=True)
    new.add_argument("--requirement", required=True)
    new.add_argument("--service", required=True)
    new.add_argument("--severity", required=True, choices=SEVERITIES)
    new.add_argument("--source", required=True, choices=SOURCES)
    new.add_argument("--ac", action="append")
    new.add_argument("--case")
    new.add_argument("--evidence", action="append")
    new.add_argument("--summary")
    new.add_argument("--expected")
    new.add_argument("--actual")
    new.add_argument("--component")

    triage = sub.add_parser("triage", help="classify escape layer and fingerprint")
    triage.add_argument("--id", required=True)
    triage.add_argument("--escaped-from", required=True)
    triage.add_argument("--root-cause-class", required=True)
    triage.add_argument("--fingerprint")
    triage.add_argument("--component")
    triage.add_argument("--error-class")
    triage.add_argument("--message")
    triage.add_argument("--frame")
    triage.add_argument("--ac", action="append")

    rca = sub.add_parser("rca", help="record a confirmed root cause")
    rca.add_argument("--id", required=True)
    rca.add_argument("--summary", required=True)
    rca.add_argument("--evidence", required=True)

    fix = sub.add_parser("fix", help="record a verified fix")
    fix.add_argument("--id", required=True)
    fix.add_argument("--commit", required=True)
    fix.add_argument("--summary", required=True)
    fix.add_argument("--evidence", required=True)

    guard = sub.add_parser("guard", help="bind a guard case with proof")
    guard.add_argument("--id", required=True)
    guard.add_argument("--case", required=True)
    guard.add_argument("--fails-before")
    guard.add_argument("--passes-after")
    guard.add_argument("--proof-json", help="guard_proof.py --json output")

    close = sub.add_parser("close", help="close a guarded issue")
    close.add_argument("--id", required=True)
    close.add_argument("--knowledge", required=True)

    duplicate = sub.add_parser("duplicate", help="mark as duplicate")
    duplicate.add_argument("--id", required=True)
    duplicate.add_argument("--of", required=True)

    defer = sub.add_parser("defer", help="defer with human approval")
    defer.add_argument("--id", required=True)
    defer.add_argument("--reason", required=True)
    defer.add_argument("--approved-by", required=True)

    wontfix = sub.add_parser("wontfix", help="accept without a fix")
    wontfix.add_argument("--id", required=True)
    wontfix.add_argument("--reason", required=True)
    wontfix.add_argument("--approved-by", required=True)

    handoff = sub.add_parser("handoff", help="regenerate session-context.md")
    handoff.add_argument("--id", required=True)

    status = sub.add_parser("status", help="print one issue")
    status.add_argument("--id", required=True)

    listing = sub.add_parser("list", help="list issues")
    listing.add_argument("--requirement")
    listing.add_argument("--open", action="store_true")

    check = sub.add_parser("check", help="validate every issue record")
    check.add_argument("--requirement")

    sub.add_parser("index", help="rebuild knowledge/issues/index.yaml")

    fingerprint = sub.add_parser("fingerprint", help="compute a defect fingerprint")
    fingerprint.add_argument("--service", required=True)
    fingerprint.add_argument("--component")
    fingerprint.add_argument("--error-class")
    fingerprint.add_argument("--message")
    fingerprint.add_argument("--frame")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    project_root = args.project_root.resolve()
    try:
        if args.command == "new":
            return cmd_new(project_root, args)
        if args.command == "triage":
            return cmd_triage(project_root, args)
        if args.command == "rca":
            return cmd_rca(project_root, args)
        if args.command == "fix":
            return cmd_fix(project_root, args)
        if args.command == "guard":
            return cmd_guard(project_root, args)
        if args.command == "close":
            return cmd_close(project_root, args)
        if args.command == "duplicate":
            return cmd_terminal(project_root, args, "duplicate")
        if args.command == "defer":
            return cmd_terminal(project_root, args, "deferred")
        if args.command == "wontfix":
            return cmd_terminal(project_root, args, "wontfix")
        if args.command == "handoff":
            return cmd_handoff(project_root, args)
        if args.command == "status":
            return cmd_status(project_root, args)
        if args.command == "list":
            return cmd_list(project_root, args)
        if args.command == "check":
            return cmd_check(project_root, args)
        if args.command == "index":
            return cmd_index(project_root)
        if args.command == "fingerprint":
            return cmd_fingerprint(args)
    except IssueError as exc:
        print(f"issue: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
