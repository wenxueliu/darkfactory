#!/usr/bin/env python3
"""Derive and enforce requirement -> AC -> test-case traceability.

Layout owned by this script (see ``references/test-case-schema.md``):

    knowledge/test-cases/TC-*.yaml          # L1/L2 case shards (authoritative)
    knowledge/requirements/{REQ}/e2e-cases.yaml  # L3 cases (authoritative)
    knowledge/test-cases/index.yaml         # derived aggregate
    knowledge/requirements/{REQ}/traceability.yaml + .md  # derived report

The derived files are never hand-edited: run ``derive`` (or ``check``) to
regenerate them from the authoritative sources.

Exit codes: 0 = pass, 1 = violations/gate failure, 2 = usage or IO error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

try:
    import yaml
except ImportError as exc:  # pragma: no cover - depends on install environment
    raise RuntimeError("closed_loop trace requires PyYAML >= 6.0") from exc


SCHEMA_VERSION = 1
LAYERS = ("L1_UT", "L2_API", "L3_UI")
LAYER_SEGMENT = {"L1": "L1_UT", "L2": "L2_API", "L3": "L3_UI"}
CASE_STATUSES = {"active", "quarantined", "superseded", "obsolete"}
RUN_RESULTS = {"pass", "fail", "skipped", "not_run", "partial"}
CLOSED_ISSUE_STATUSES = {"closed", "duplicate", "wontfix"}
GUARDED_ISSUE_STATUSES = {"guard_bound", "closed"}

CASE_ID_RE = re.compile(r"^TC-(?P<req>.+)-(?P<layer>L1|L2|L3)-(?P<seq>\d{3})$")
AC_ID_RE = re.compile(r"\bAC-\d+\b")
ISSUE_ID_RE = re.compile(r"^ISS-\d{8}-\d{3}$")

TEST_CASE_DIR = Path("knowledge/test-cases")
REQUIREMENTS_DIR = Path("knowledge/requirements")
ISSUE_DIR = Path("knowledge/issues")
TRACKER = Path("knowledge/requirements-tracker.yaml")

IGNORED_CASE_FILES = {"index.yaml"}


class TraceError(RuntimeError):
    """Raised for unusable inputs (as opposed to traceability violations)."""


# --------------------------------------------------------------------------- #
# basic helpers
# --------------------------------------------------------------------------- #


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise TraceError(f"cannot read YAML {path}: {exc}") from exc


def _write_yaml(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _finding(code: str, message: str, *, case_id: str | None = None,
             path: Path | None = None, severity: str = "error") -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "case_id": case_id,
        "path": str(path) if path else None,
    }


class Findings:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, code: str, message: str, **kwargs: Any) -> None:
        self.items.append(_finding(code, message, **kwargs))

    def extend(self, items: Iterable[dict[str, Any]]) -> None:
        self.items.extend(items)

    @property
    def errors(self) -> list[dict[str, Any]]:
        return [item for item in self.items if item["severity"] == "error"]

    @property
    def warnings(self) -> list[dict[str, Any]]:
        return [item for item in self.items if item["severity"] == "warning"]

    def passed(self) -> bool:
        return not self.errors


# --------------------------------------------------------------------------- #
# authoritative sources
# --------------------------------------------------------------------------- #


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


def _requirement_ac_text(project_root: Path, requirement_id: str) -> dict[str, str]:
    """Return AC id -> text from the requirement specification table."""
    path = project_root / REQUIREMENTS_DIR / requirement_id / "requirement.md"
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    acs: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        match = AC_ID_RE.fullmatch(cells[0])
        if not match:
            continue
        description = cells[2] if len(cells) > 2 else ""
        acs[cells[0]] = description
    if not acs:
        for match in AC_ID_RE.finditer(text):
            acs.setdefault(match.group(0), "")
    return dict(sorted(acs.items(), key=lambda item: int(item[0].split("-")[1])))


def _case_shards(project_root: Path) -> list[tuple[Path, dict[str, Any]]]:
    root = project_root / TEST_CASE_DIR
    if not root.is_dir():
        return []
    shards: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(root.glob("*.y*ml")):
        if path.name in IGNORED_CASE_FILES:
            continue
        data = _read_yaml(path)
        if data is None:
            continue
        if not isinstance(data, dict):
            raise TraceError(f"case shard must be a mapping: {path}")
        shards.append((path, data))
    return shards


def _e2e_documents(project_root: Path) -> list[tuple[Path, dict[str, Any]]]:
    root = project_root / REQUIREMENTS_DIR
    if not root.is_dir():
        return []
    documents: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(root.glob("*/e2e-cases.yaml")):
        data = _read_yaml(path)
        if data is None:
            continue
        if not isinstance(data, dict):
            raise TraceError(f"e2e-cases.yaml must be a mapping: {path}")
        documents.append((path, data))
    return documents


def _issue_records(project_root: Path) -> dict[str, dict[str, Any]]:
    root = project_root / ISSUE_DIR
    if not root.is_dir():
        return {}
    records: dict[str, dict[str, Any]] = {}
    for path in sorted(root.glob("*/issue.yaml")):
        data = _read_yaml(path)
        if isinstance(data, dict) and data.get("id"):
            data["_path"] = str(path)
            records[str(data["id"])] = data
    return records


# --------------------------------------------------------------------------- #
# case normalisation and validation
# --------------------------------------------------------------------------- #


def _normalise_case(raw: dict[str, Any], *, source: Path, layer: str) -> dict[str, Any]:
    case = dict(raw)
    case.setdefault("schema_version", SCHEMA_VERSION)
    case.setdefault("layer", layer)
    case.setdefault("status", "active")
    case.setdefault("guards", [])
    case.setdefault("legacy_ids", [])
    case.setdefault("last_run", {"at": None, "result": "not_run", "evidence": None})
    case["_source"] = str(source)
    return case


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _validate_case(case: dict[str, Any], *, known_requirements: set[str],
                   known_acs: dict[str, set[str]], known_issues: set[str],
                   findings: Findings) -> None:
    case_id = case.get("id")
    source = Path(case["_source"]) if case.get("_source") else None
    if not isinstance(case_id, str) or not case_id:
        findings.add("TC_ID_MISSING", "case is missing a stable id", path=source)
        return

    match = CASE_ID_RE.fullmatch(case_id)
    if not match:
        findings.add(
            "TC_ID_INVALID",
            f"{case_id} must match TC-{{REQ}}-{{L1|L2|L3}}-{{NNN}}",
            case_id=case_id, path=source,
        )
    else:
        if match.group("req") != case.get("requirement_id"):
            findings.add(
                "TC_ID_REQUIREMENT_MISMATCH",
                f"{case_id} embeds requirement {match.group('req')} but declares "
                f"{case.get('requirement_id')!r}",
                case_id=case_id, path=source,
            )
        expected_layer = LAYER_SEGMENT[match.group("layer")]
        if case.get("layer") != expected_layer:
            findings.add(
                "TC_ID_LAYER_MISMATCH",
                f"{case_id} embeds layer {expected_layer} but declares {case.get('layer')!r}",
                case_id=case_id, path=source,
            )

    requirement_id = case.get("requirement_id")
    if not isinstance(requirement_id, str) or not requirement_id:
        findings.add("TC_REQUIREMENT_MISSING", f"{case_id} has no requirement_id",
                     case_id=case_id, path=source)
    elif known_requirements and requirement_id not in known_requirements:
        findings.add(
            "TC_REQUIREMENT_UNKNOWN",
            f"{case_id} references unknown requirement {requirement_id}",
            case_id=case_id, path=source,
        )

    if case.get("layer") not in LAYERS:
        findings.add("TC_LAYER_INVALID", f"{case_id} has invalid layer {case.get('layer')!r}",
                     case_id=case_id, path=source)

    if case.get("status") not in CASE_STATUSES:
        findings.add("TC_STATUS_INVALID", f"{case_id} has invalid status {case.get('status')!r}",
                     case_id=case_id, path=source)

    if not case.get("title"):
        findings.add("TC_TITLE_MISSING", f"{case_id} has no title", case_id=case_id, path=source)

    if not case.get("service_id"):
        findings.add("TC_SERVICE_MISSING",
                     f"{case_id} must declare the owning service_id",
                     case_id=case_id, path=source)

    ac_ids = case.get("ac_ids")
    if not isinstance(ac_ids, list) or not ac_ids:
        findings.add("TC_AC_MISSING", f"{case_id} must declare at least one ac_ids entry",
                     case_id=case_id, path=source)
    else:
        expected = known_acs.get(str(requirement_id), set())
        for ac_id in ac_ids:
            if not isinstance(ac_id, str) or not AC_ID_RE.fullmatch(ac_id):
                findings.add("TC_AC_INVALID", f"{case_id} has invalid AC id {ac_id!r}",
                             case_id=case_id, path=source)
            elif expected and ac_id not in expected:
                findings.add(
                    "TC_AC_UNKNOWN",
                    f"{case_id} references {ac_id} which is not in {requirement_id}/requirement.md",
                    case_id=case_id, path=source,
                )

    layer = case.get("layer")
    if layer in ("L1_UT", "L2_API"):
        asset = case.get("asset")
        if not isinstance(asset, dict):
            findings.add("TC_ASSET_MISSING", f"{case_id} has no asset mapping",
                         case_id=case_id, path=source)
        elif layer == "L1_UT" and not (asset.get("test_file") and asset.get("test_method")):
            findings.add(
                "TC_ASSET_INCOMPLETE",
                f"{case_id} (L1) requires asset.test_file and asset.test_method",
                case_id=case_id, path=source,
            )
        elif layer == "L2_API" and not (asset.get("collection") or asset.get("request_name")):
            findings.add(
                "TC_ASSET_INCOMPLETE",
                f"{case_id} (L2) requires asset.collection or asset.request_name",
                case_id=case_id, path=source,
            )
    if layer == "L3_UI":
        for field in ("given", "when", "then", "cleanup"):
            if not isinstance(case.get(field), list) or not case.get(field):
                findings.add(
                    "TC_E2E_INCOMPLETE",
                    f"{case_id} (L3) requires non-empty {field}",
                    case_id=case_id, path=source,
                )

    last_run = case.get("last_run")
    if not isinstance(last_run, dict):
        findings.add("TC_RUN_INVALID", f"{case_id} last_run must be a mapping",
                     case_id=case_id, path=source)
    else:
        result = last_run.get("result")
        if result not in RUN_RESULTS:
            findings.add("TC_RUN_INVALID", f"{case_id} has invalid last_run.result {result!r}",
                         case_id=case_id, path=source)
        if result not in {"not_run", None} and _parse_timestamp(last_run.get("at")) is None:
            findings.add(
                "TC_RUN_INVALID",
                f"{case_id} has result {result!r} without a parseable last_run.at",
                case_id=case_id, path=source,
            )

    guards = case.get("guards") or []
    if not isinstance(guards, list):
        findings.add("TC_GUARD_INVALID", f"{case_id} guards must be a list", case_id=case_id,
                     path=source)
    else:
        for issue_id in guards:
            if not isinstance(issue_id, str) or not ISSUE_ID_RE.fullmatch(issue_id):
                findings.add("TC_GUARD_INVALID", f"{case_id} has invalid guard id {issue_id!r}",
                             case_id=case_id, path=source)
            elif known_issues and issue_id not in known_issues:
                findings.add(
                    "TC_GUARD_UNKNOWN",
                    f"{case_id} guards unknown issue {issue_id}",
                    case_id=case_id, path=source,
                )


def load_cases(project_root: Path, findings: Findings) -> dict[str, dict[str, Any]]:
    """Load and validate every authoritative case source."""
    known_requirements = set(_tracker_requirements(project_root))
    known_acs: dict[str, set[str]] = {}
    for requirement_id in sorted(known_requirements):
        acs = _requirement_ac_text(project_root, requirement_id)
        if acs:
            known_acs[requirement_id] = set(acs)
    known_issues = set(_issue_records(project_root))

    cases: dict[str, dict[str, Any]] = {}
    for path, raw in _case_shards(project_root):
        case = _normalise_case(raw, source=path, layer=str(raw.get("layer") or ""))
        case_id = str(case.get("id") or path.stem)
        if case_id in cases:
            findings.add("TC_DUPLICATE", f"duplicate case id {case_id}",
                         case_id=case_id, path=path)
            continue
        cases[case_id] = case
        if case.get("layer") == "L3_UI":
            findings.add(
                "TC_L3_SHARD",
                f"{case_id} is L3; declare E2E cases in "
                f"knowledge/requirements/{case.get('requirement_id')}/e2e-cases.yaml",
                case_id=case_id, path=path,
            )

    for path, document in _e2e_documents(project_root):
        if document.get("schema_version") != SCHEMA_VERSION:
            findings.add("E2E_SCHEMA", f"{path} requires schema_version {SCHEMA_VERSION}", path=path)
        file_requirement = document.get("requirement_id")
        raw_cases = document.get("cases")
        if not isinstance(raw_cases, list) or not raw_cases:
            findings.add("E2E_SCHEMA", f"{path} requires a non-empty cases list", path=path)
            continue
        for raw in raw_cases:
            if not isinstance(raw, dict):
                findings.add("E2E_SCHEMA", f"{path} cases entries must be mappings", path=path)
                continue
            case = _normalise_case(raw, source=path, layer="L3_UI")
            if file_requirement and case.get("requirement_id") != file_requirement:
                findings.add(
                    "E2E_REQUIREMENT_MISMATCH",
                    f"{case.get('id')!r} in {path} must declare requirement_id "
                    f"{file_requirement}",
                    case_id=str(case.get("id") or ""), path=path,
                )
            case_id = str(case.get("id") or "")
            if case_id in cases:
                findings.add("TC_DUPLICATE", f"duplicate case id {case_id}",
                             case_id=case_id, path=path)
                continue
            cases[case_id] = case

    for case in cases.values():
        _validate_case(case, known_requirements=known_requirements, known_acs=known_acs,
                       known_issues=known_issues, findings=findings)
    return cases


def _legacy_index(cases: dict[str, dict[str, Any]], findings: Findings) -> dict[str, str]:
    seen: dict[str, str] = {}
    for case_id, case in cases.items():
        for legacy in _as_list(case.get("legacy_ids")):
            if not isinstance(legacy, str) or not legacy:
                continue
            if legacy in seen:
                findings.add(
                    "TC_LEGACY_DUPLICATE",
                    f"legacy id {legacy} is claimed by both {seen[legacy]} and {case_id}",
                    case_id=case_id,
                )
            else:
                seen[legacy] = case_id
    return seen


# --------------------------------------------------------------------------- #
# traceability derivation
# --------------------------------------------------------------------------- #


def _is_fresh(last_run: dict[str, Any], max_age_days: int) -> bool:
    if last_run.get("result") != "pass":
        return False
    at = _parse_timestamp(last_run.get("at"))
    if at is None:
        return False
    age = datetime.now(timezone.utc) - at
    return age.total_seconds() <= max_age_days * 86400


def derive_requirement(project_root: Path, requirement_id: str,
                       cases: dict[str, dict[str, Any]],
                       issues: dict[str, dict[str, Any]],
                       *, max_age_days: int = 14) -> dict[str, Any]:
    requirement_cases = {
        case_id: case
        for case_id, case in cases.items()
        if case.get("requirement_id") == requirement_id
    }
    active = {
        case_id: case for case_id, case in requirement_cases.items()
        if case.get("status") == "active"
    }
    ac_text = _requirement_ac_text(project_root, requirement_id)
    requirement_doc = project_root / REQUIREMENTS_DIR / requirement_id / "requirement.md"
    ac_ids = sorted(ac_text, key=lambda item: int(item.split("-")[1])) if ac_text else sorted(
        {ac for case in active.values() for ac in case.get("ac_ids", [])}
    )

    ac_rows: list[dict[str, Any]] = []
    uncovered: list[str] = []
    for ac_id in ac_ids:
        layer_cases = {layer: [] for layer in LAYERS}
        for case_id, case in active.items():
            if ac_id in (case.get("ac_ids") or []):
                layer_cases[str(case.get("layer"))].append(case_id)
        covered = any(layer_cases[layer] for layer in LAYERS)
        if not covered:
            uncovered.append(ac_id)
        ac_rows.append({
            "id": ac_id,
            "text": ac_text.get(ac_id, ""),
            "cases": {layer: sorted(ids) for layer, ids in layer_cases.items()},
            "covered": covered,
        })

    execution_failures: list[dict[str, str]] = []
    for case_id, case in sorted(active.items()):
        if not _is_fresh(case.get("last_run") or {}, max_age_days):
            execution_failures.append({
                "case_id": case_id,
                "result": str((case.get("last_run") or {}).get("result")),
                "at": str((case.get("last_run") or {}).get("at") or ""),
            })

    requirement_issues = {
        issue_id: issue for issue_id, issue in issues.items()
        if issue.get("requirement_id") == requirement_id
    }
    open_issues = [
        issue_id for issue_id, issue in requirement_issues.items()
        if issue.get("status") not in CLOSED_ISSUE_STATUSES
    ]
    guard_gaps: list[str] = []
    evidence_gaps: list[str] = []
    for issue_id, issue in requirement_issues.items():
        if issue.get("status") in GUARDED_ISSUE_STATUSES and not (issue.get("guards") or []):
            guard_gaps.append(issue_id)
        if issue.get("status") == "closed":
            proof = issue.get("guard_proof") or {}
            if not all(
                proof.get(key) and (project_root / str(proof[key])).is_file()
                for key in ("fails_before", "passes_after")
            ):
                evidence_gaps.append(issue_id)
            entry = issue.get("knowledge_entry")
            if not entry or not (project_root / str(entry)).is_file():
                evidence_gaps.append(issue_id)

    coverage_passed = bool(ac_text) and bool(ac_ids) and not uncovered
    execution_passed = bool(active) and not execution_failures
    guards_passed = not open_issues and not guard_gaps and not evidence_gaps
    passed = coverage_passed and execution_passed and guards_passed

    return {
        "schema_version": SCHEMA_VERSION,
        "requirement_id": requirement_id,
        "generated_at": _now(),
        "sources": {
            "requirement": str(REQUIREMENTS_DIR / requirement_id / "requirement.md"),
            "requirement_sha256": _sha256(requirement_doc),
            "requirement_present": requirement_doc.is_file(),
            "acs_source": "requirement.md" if ac_text else "cases",
            "case_registry": str(TEST_CASE_DIR),
        },
        "summary": {
            "acs_source": "requirement.md" if ac_text else "cases",
            "requirement_present": requirement_doc.is_file(),
            "acs_total": len(ac_ids),
            "acs_covered": len(ac_ids) - len(uncovered),
            "cases_total": len(active),
            "cases_passing": len(active) - len(execution_failures),
            "open_issues": len(open_issues),
            "guard_gaps": len(guard_gaps),
            "evidence_gaps": len(set(evidence_gaps)),
        },
        "acs": ac_rows,
        "uncovered_acs": uncovered,
        "execution_failures": execution_failures,
        "issues": {
            "open": sorted(open_issues),
            "guard_gaps": sorted(guard_gaps),
            "evidence_gaps": sorted(set(evidence_gaps)),
            "total": len(requirement_issues),
        },
        "gates": {
            "ac_coverage": "PASS" if coverage_passed else "FAIL",
            "execution": "PASS" if execution_passed else "FAIL",
            "issue_closure": "PASS" if guards_passed else "FAIL",
            "passed": passed,
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    gates = report["gates"]
    lines = [
        f"# 追溯报告: {report['requirement_id']}",
        "",
        f"- 生成时间: `{report['generated_at']}`",
        f"- AC 覆盖: {summary['acs_covered']}/{summary['acs_total']}",
        f"- 用例通过: {summary['cases_passing']}/{summary['cases_total']}",
        f"- 未关闭问题: {summary['open_issues']}",
        f"- 门禁: AC 覆盖 `{gates['ac_coverage']}` / 执行 `{gates['execution']}` / "
        f"问题闭合 `{gates['issue_closure']}` → **{'PASS' if gates['passed'] else 'FAIL'}**",
        "",
        "## AC → 用例",
        "",
        "| AC | 描述 | L1 UT | L2 API | L3 UI | 覆盖 |",
        "|----|------|-------|--------|-------|------|",
    ]
    for row in report["acs"]:
        counts = " | ".join(
            str(len(row["cases"][layer])) for layer in ("L1_UT", "L2_API", "L3_UI")
        )
        lines.append(
            f"| {row['id']} | {row['text'][:60]} | {counts} | "
            f"{'✅' if row['covered'] else '❌'} |"
        )
    if report["uncovered_acs"]:
        lines += ["", "**未覆盖 AC:** " + ", ".join(report["uncovered_acs"])]
    if report["execution_failures"]:
        lines += ["", "**未通过/过期用例:**", ""]
        for item in report["execution_failures"]:
            lines.append(f"- `{item['case_id']}`: {item['result']} ({item['at'] or 'no timestamp'})")
    lines.append("")
    return "\n".join(lines)


def _write_derived(project_root: Path, requirement_id: str,
                   report: dict[str, Any]) -> None:
    target = project_root / REQUIREMENTS_DIR / requirement_id
    _write_yaml(target / "traceability.yaml", report)
    (target / "traceability.md").write_text(render_markdown(report), encoding="utf-8")


def write_index(project_root: Path, cases: dict[str, dict[str, Any]]) -> None:
    by_requirement: dict[str, int] = {}
    for case in cases.values():
        requirement_id = str(case.get("requirement_id"))
        by_requirement[requirement_id] = by_requirement.get(requirement_id, 0) + 1
    index = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "total": len(cases),
        "by_requirement": dict(sorted(by_requirement.items())),
        "cases": {
            case_id: {
                "requirement_id": case.get("requirement_id"),
                "ac_ids": case.get("ac_ids"),
                "layer": case.get("layer"),
                "status": case.get("status"),
                "title": case.get("title"),
                "guards": case.get("guards"),
                "last_run": case.get("last_run"),
                "source": case.get("_source"),
            }
            for case_id, case in sorted(cases.items())
        },
    }
    _write_yaml(project_root / TEST_CASE_DIR / "index.yaml", index)


def update_tracker(project_root: Path, requirement_id: str,
                   report: dict[str, Any]) -> None:
    path = project_root / TRACKER
    if not path.is_file():
        return
    tracker = _read_yaml(path) or {}
    raw = tracker.get("requirements")
    record: dict[str, Any] | None = None
    if isinstance(raw, dict):
        record = raw.get(requirement_id)
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("id") == requirement_id:
                record = item
                break
    if not isinstance(record, dict):
        return
    summary = report["summary"]
    record["verification"] = {
        "ac_coverage": {
            "covered": summary["acs_covered"],
            "total": summary["acs_total"],
        },
        "cases": {
            "total": summary["cases_total"],
            "passing": summary["cases_passing"],
        },
        "open_issues": summary["open_issues"],
        "guard_gaps": summary["guard_gaps"],
        "traceability": str(
            REQUIREMENTS_DIR / requirement_id / "traceability.yaml"
        ),
        "last_checked_at": report["generated_at"],
        "passed": report["gates"]["passed"],
    }
    tracker["updated_at"] = _now()
    _write_yaml(path, tracker)


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def cmd_validate(project_root: Path, requirement: str | None, as_json: bool) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    _legacy_index(cases, findings)
    if requirement:
        cases = {
            case_id: case for case_id, case in cases.items()
            if case.get("requirement_id") == requirement
        }
    if as_json:
        print(json.dumps({
            "requirement": requirement,
            "cases": len(cases),
            "passed": findings.passed(),
            "findings": findings.items,
        }, ensure_ascii=False, indent=2))
    else:
        for item in findings.items:
            print(f"[{item['severity']}] {item['code']}: {item['message']}")
        print(f"cases={len(cases)} passed={findings.passed()}")
    return 0 if findings.passed() else 1


def cmd_index(project_root: Path) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    if not findings.passed():
        for item in findings.items:
            print(f"[{item['severity']}] {item['code']}: {item['message']}", file=sys.stderr)
        return 1
    write_index(project_root, cases)
    print(f"indexed {len(cases)} cases")
    return 0


def cmd_derive(project_root: Path, requirement: str | None,
               update: bool) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    if not findings.passed():
        for item in findings.errors:
            print(f"[{item['severity']}] {item['code']}: {item['message']}", file=sys.stderr)
        return 1
    issues = _issue_records(project_root)
    requirements = sorted({
        str(case.get("requirement_id")) for case in cases.values()
        if case.get("requirement_id")
    } | ({requirement} if requirement else set()))
    if not requirements:
        print("no cases found", file=sys.stderr)
        return 2
    write_index(project_root, cases)
    exit_code = 0
    for requirement_id in requirements:
        report = derive_requirement(project_root, requirement_id, cases, issues)
        _write_derived(project_root, requirement_id, report)
        if update:
            update_tracker(project_root, requirement_id, report)
        print(
            f"{requirement_id}: acs={report['summary']['acs_covered']}/"
            f"{report['summary']['acs_total']} cases={report['summary']['cases_passing']}/"
            f"{report['summary']['cases_total']} open_issues="
            f"{report['summary']['open_issues']} passed={report['gates']['passed']}"
        )
        exit_code = max(exit_code, 0 if report["gates"]["passed"] else 1)
    return exit_code


def cmd_check(project_root: Path, requirement: str, max_age_days: int,
              update: bool, as_json: bool) -> int:
    tracker = _tracker_requirements(project_root)
    if not tracker:
        raise TraceError(
            "requirements-tracker.yaml is missing or empty; run sw-setup first"
        )
    if requirement not in tracker:
        raise TraceError(f"unknown requirement: {requirement}")
    findings = Findings()
    cases = load_cases(project_root, findings)
    issues = _issue_records(project_root)
    report = derive_requirement(project_root, requirement, cases, issues,
                                max_age_days=max_age_days)
    if findings.passed():
        _write_derived(project_root, requirement, report)
    if update:
        update_tracker(project_root, requirement, report)
    payload = {
        "requirement_id": requirement,
        "passed": report["gates"]["passed"] and findings.passed(),
        "gates": report["gates"],
        "summary": report["summary"],
        "uncovered_acs": report["uncovered_acs"],
        "execution_failures": report["execution_failures"],
        "findings": findings.items,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in findings.items:
            print(f"[{item['severity']}] {item['code']}: {item['message']}")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["passed"] else 1


def _find_case_source(project_root: Path, case_id: str) -> tuple[Path, dict[str, Any], Any]:
    """Return (file, case mapping, writable root).

    For shards the writable root is the case mapping itself. For E2E documents
    the writable root is the whole document so that the mutation survives the
    rewrite.
    """
    for path, raw in _case_shards(project_root):
        if raw.get("id") == case_id:
            return path, raw, raw
    for path, document in _e2e_documents(project_root):
        for raw in document.get("cases") or []:
            if isinstance(raw, dict) and raw.get("id") == case_id:
                return path, raw, document
    raise TraceError(f"case not found: {case_id}")


def record_case_result(project_root: Path, case_id: str, result: str,
                       evidence: str | None, run_id: str | None = None,
                       at: str | None = None) -> None:
    """Record one execution result on the authoritative case source."""
    if result not in RUN_RESULTS:
        raise TraceError(f"invalid result: {result}")
    path, raw, root = _find_case_source(project_root, case_id)
    raw["last_run"] = {
        "at": at or _now(),
        "result": result,
        "evidence": evidence,
        "run_id": run_id,
    }
    raw["updated_at"] = _now()
    _write_yaml(path, root)


def cmd_record_run(project_root: Path, case_id: str, result: str,
                   evidence: str | None, run_id: str | None) -> int:
    if result not in RUN_RESULTS:
        print(f"invalid result: {result}", file=sys.stderr)
        return 2
    record_case_result(project_root, case_id, result, evidence, run_id)
    print(f"recorded {case_id} -> {result}")
    return 0


# --------------------------------------------------------------------------- #
# result-file collection (JUnit XML / Newman JSON)
# --------------------------------------------------------------------------- #


def _case_match_index(cases: dict[str, dict[str, Any]], requirement: str
                      ) -> tuple[dict[str, list[dict[str, Any]]],
                                 dict[str, list[dict[str, Any]]]]:
    """Index requirement cases by test method (L1) and request name (L2)."""
    by_method: dict[str, list[dict[str, Any]]] = {}
    by_request: dict[str, list[dict[str, Any]]] = {}
    for case in cases.values():
        if case.get("requirement_id") != requirement:
            continue
        if case.get("status") != "active":
            continue
        asset = case.get("asset") or {}
        if case.get("layer") == "L1_UT" and asset.get("test_method"):
            by_method.setdefault(str(asset["test_method"]), []).append(case)
        elif case.get("layer") == "L2_API":
            key = asset.get("request_name") or asset.get("collection")
            if key:
                by_request.setdefault(str(key), []).append(case)
    return by_method, by_request


def _file_matches(case_file: str, hint: str) -> bool:
    if not hint:
        return True
    case_path = PurePosixPath(str(case_file).replace("\\", "/"))
    hint_path = PurePosixPath(str(hint).replace("\\", "/"))
    return (
        case_path == hint_path
        or str(case_path).endswith("/" + str(hint_path))
        or str(hint_path).endswith("/" + str(case_path))
        or case_path.name == hint_path.name
    )


def _pick_case(candidates: list[dict[str, Any]], *,
               file_hint: str = "", name_hint: str = "") -> tuple[dict[str, Any] | None, str]:
    if not candidates:
        return None, "no registered case"
    if len(candidates) == 1:
        return candidates[0], ""
    if file_hint:
        narrowed = [
            case for case in candidates
            if _file_matches(str((case.get("asset") or {}).get("test_file", "")), file_hint)
        ]
        if len(narrowed) == 1:
            return narrowed[0], ""
        candidates = narrowed or candidates
    if name_hint:
        narrowed = [
            case for case in candidates
            if name_hint in str((case.get("asset") or {}).get("request_name", ""))
            or str((case.get("asset") or {}).get("request_name", "")) in name_hint
        ]
        if len(narrowed) == 1:
            return narrowed[0], ""
        candidates = narrowed or candidates
    if len(candidates) == 1:
        return candidates[0], ""
    return None, "ambiguous: multiple cases match"


def _evidence_path(project_root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _junit_timestamp(root: ET.Element) -> str | None:
    raw = root.get("timestamp")
    if not raw:
        for suite in root.iter("testsuite"):
            raw = suite.get("timestamp")
            if raw:
                break
    return raw if _parse_timestamp(raw) else None


def collect_junit_file(project_root: Path, path: Path, requirement: str,
                       cases: dict[str, dict[str, Any]], *,
                       dry_run: bool) -> dict[str, Any]:
    by_method, _ = _case_match_index(cases, requirement)
    report: dict[str, Any] = {"file": _evidence_path(project_root, path),
                              "updated": [], "unmatched": [], "ambiguous": []}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise TraceError(f"cannot parse JUnit XML {path}: {exc}") from exc
    at = _junit_timestamp(root)
    for testcase in root.iter("testcase"):
        name = (testcase.get("name") or "").strip()
        method = re.sub(r"\[.*\]$", "", name)
        file_hint = testcase.get("file") or ""
        classname = testcase.get("classname") or ""
        candidates = by_method.get(method, [])
        if not candidates and classname:
            candidates = [
                case for key, items in by_method.items()
                if key == classname.rsplit(".", 1)[-1]
                for case in items
            ]
        case, reason = _pick_case(candidates, file_hint=file_hint, name_hint=name)
        if case is None:
            bucket = "ambiguous" if "ambiguous" in reason else "unmatched"
            report[bucket].append({"test": name, "file": file_hint, "reason": reason})
            continue
        tags = {child.tag.split("}")[-1] for child in testcase}
        if "failure" in tags or "error" in tags:
            result = "fail"
        elif "skipped" in tags:
            result = "skipped"
        else:
            result = "pass"
        report["updated"].append({
            "case_id": case["id"],
            "result": result,
            "test": name,
        })
        if not dry_run:
            record_case_result(
                project_root, str(case["id"]), result,
                _evidence_path(project_root, path), run_id=path.stem, at=at,
            )
    return report


def collect_newman_file(project_root: Path, path: Path, requirement: str,
                        cases: dict[str, dict[str, Any]], *,
                        dry_run: bool) -> dict[str, Any]:
    _, by_request = _case_match_index(cases, requirement)
    report: dict[str, Any] = {"file": _evidence_path(project_root, path),
                              "updated": [], "unmatched": [], "ambiguous": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TraceError(f"cannot parse Newman JSON {path}: {exc}") from exc
    run = payload.get("run") if isinstance(payload, dict) else None
    if not isinstance(run, dict):
        raise TraceError(f"Newman JSON has no run object: {path}")
    failed: set[str] = set()
    for failure in run.get("failures") or []:
        source = failure.get("source") or {}
        name = source.get("name") or source.get("id")
        if name:
            failed.add(str(name))
    executions = run.get("executions") or []
    if not executions:
        executions = [{"item": {"name": name}} for name in sorted(failed)]
    started = (run.get("timings") or {}).get("started")
    at = None
    if isinstance(started, (int, float)):
        at = datetime.fromtimestamp(started / 1000, tz=timezone.utc).isoformat(timespec="seconds")

    for execution in executions:
        item = execution.get("item") or {}
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        candidates = by_request.get(name, [])
        if not candidates:
            candidates = [
                case for key, items in by_request.items()
                if key in name or name in key
                for case in items
            ]
        case, reason = _pick_case(candidates, name_hint=name)
        if case is None:
            bucket = "ambiguous" if "ambiguous" in reason else "unmatched"
            report[bucket].append({"test": name, "reason": reason})
            continue
        result = "fail" if name in failed else "pass"
        report["updated"].append({"case_id": case["id"], "result": result, "test": name})
        if not dry_run:
            record_case_result(
                project_root, str(case["id"]), result,
                _evidence_path(project_root, path), run_id=path.stem, at=at,
            )
    return report


BROWSER_STATUS = {
    "passed": "pass",
    "failed": "fail",
    "skipped": "skipped",
    "blocked": "not_run",
}


def collect_browser_file(project_root: Path, path: Path, requirement: str,
                         cases: dict[str, dict[str, Any]], *,
                         dry_run: bool) -> dict[str, Any]:
    report: dict[str, Any] = {"file": _evidence_path(project_root, path),
                              "updated": [], "unmatched": [], "ambiguous": []}
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise TraceError(f"cannot parse browser results {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise TraceError(f"browser results must be a mapping: {path}")
    at = document.get("executed_at")
    for test in document.get("tests") or []:
        if not isinstance(test, dict):
            continue
        case_id = str(test.get("case_id") or test.get("id") or "")
        status = str(test.get("status") or "").lower()
        case = cases.get(case_id)
        if case is None or case.get("requirement_id") != requirement \
                or case.get("layer") != "L3_UI":
            report["unmatched"].append({"test": case_id, "reason": "no registered L3 case"})
            continue
        if status not in BROWSER_STATUS:
            report["unmatched"].append({"test": case_id, "reason": f"unknown status {status!r}"})
            continue
        result = BROWSER_STATUS[status]
        report["updated"].append({"case_id": case_id, "result": result, "test": status})
        if not dry_run:
            record_case_result(
                project_root, case_id, result,
                _evidence_path(project_root, path), run_id=path.stem, at=at,
            )
    return report


def cmd_collect(project_root: Path, requirement: str, source: str, target: str,
                strict: bool, dry_run: bool) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    if not findings.passed():
        for item in findings.errors:
            print(f"[{item['severity']}] {item['code']}: {item['message']}", file=sys.stderr)
        return 1
    path = project_root / target
    if not path.exists():
        raise TraceError(f"result path does not exist: {target}")
    if path.is_dir():
        patterns = {
            "junit": "*.xml",
            "newman": "*.json",
            "browser": "browser-e2e-results.yaml",
        }
        files = sorted(path.rglob(patterns[source]))
    else:
        files = [path]
    if not files:
        raise TraceError(f"no {source} result files under: {target}")

    reports = []
    errors: list[str] = []
    for file in files:
        try:
            if source == "junit":
                reports.append(collect_junit_file(project_root, file, requirement,
                                                  cases, dry_run=dry_run))
            elif source == "newman":
                reports.append(collect_newman_file(project_root, file, requirement,
                                                   cases, dry_run=dry_run))
            else:
                reports.append(collect_browser_file(project_root, file, requirement,
                                                    cases, dry_run=dry_run))
        except TraceError as exc:
            errors.append(str(exc))
    updated = sum(len(report["updated"]) for report in reports)
    unmatched = sum(len(report["unmatched"]) for report in reports)
    ambiguous = sum(len(report["ambiguous"]) for report in reports)
    failure_candidates = []
    for report in reports:
        for item in report["updated"]:
            if item["result"] != "fail":
                continue
            case = cases.get(item["case_id"]) or {}
            failure_candidates.append({
                "case_id": item["case_id"],
                "requirement_id": case.get("requirement_id"),
                "service_id": case.get("service_id"),
                "ac_ids": case.get("ac_ids") or [],
                "evidence": report["file"],
                "suggested_command": (
                    f"python3 -m closed_loop issue new --title ... --requirement {case.get('requirement_id')} "
                    f"--service {case.get('service_id')} --severity P1 "
                    f"--source iteration-test "
                    f"--case {item['case_id']} --evidence {report['file']}"
                ),
            })
    payload = {
        "source": source,
        "requirement_id": requirement,
        "dry_run": dry_run,
        "files": reports,
        "updated": updated,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "failure_candidates": failure_candidates,
        "errors": errors,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if errors:
        return 1
    if updated == 0:
        return 1
    if strict and (unmatched or ambiguous):
        return 1
    return 0


# --------------------------------------------------------------------------- #
# regression selection
# --------------------------------------------------------------------------- #


def _changed_services(changed_files: list[str]) -> set[str]:
    services: set[str] = set()
    for value in changed_files:
        parts = PurePosixPath(value.replace("\\", "/").lstrip("./")).parts
        if len(parts) >= 2 and parts[0] == "services":
            services.add(parts[1])
    return services


def _case_reasons(case: dict[str, Any], *, changed_files: list[str],
                  changed_services: set[str], services: set[str],
                  acs: set[str], layers: set[str]) -> list[str]:
    reasons: list[str] = []
    asset = case.get("asset") or {}
    if changed_files:
        test_file = str(asset.get("test_file") or "")
        if test_file and any(_file_matches(test_file, item) for item in changed_files):
            reasons.append("changed_test_file")
        collection = str(asset.get("collection") or "")
        if collection:
            parent = str(PurePosixPath(collection).parent)
            if any(_file_matches(collection, item) or item.startswith(parent)
                   for item in changed_files):
                reasons.append("changed_collection")
        if str(case.get("service_id")) in changed_services:
            reasons.append("changed_service")
        if case.get("layer") == "L3_UI" and any(
            item.endswith(f"requirements/{case.get('requirement_id')}/e2e-cases.yaml")
            for item in changed_files
        ):
            reasons.append("changed_e2e_design")
    if services and str(case.get("service_id")) in services:
        reasons.append("service")
    if acs and acs.intersection(case.get("ac_ids") or []):
        reasons.append("ac")
    if layers and case.get("layer") in layers:
        reasons.append("layer")
    return reasons


def _case_risk(case: dict[str, Any], issues: dict[str, dict[str, Any]]) -> tuple[int, list[str]]:
    score = 0
    factors: list[str] = []
    for issue in issues.values():
        if issue.get("requirement_id") != case.get("requirement_id"):
            continue
        if case["id"] in (issue.get("guards") or []):
            if issue.get("status") not in CLOSED_ISSUE_STATUSES:
                score += 5
                factors.append("open_issue_guard")
            elif issue.get("recurrence_of"):
                score += 4
                factors.append("recurrent_guard")
            else:
                score += 2
                factors.append("closed_issue_guard")
        elif (issue.get("status") not in CLOSED_ISSUE_STATUSES
              and issue.get("service_id") == case.get("service_id")
              and "service_open_issue" not in factors):
            score += 1
            factors.append("service_open_issue")
    last_result = (case.get("last_run") or {}).get("result")
    if last_result == "fail":
        score += 3
        factors.append("last_failed")
    elif last_result == "not_run":
        score += 1
        factors.append("never_run")
    return score, factors


def cmd_select(project_root: Path, requirement: str, *, changed_files: list[str],
               services: list[str], acs: list[str], layers: list[str],
               command_template: str | None, as_json: bool,
               risk_weighted: bool = False, top: int | None = None) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    if not findings.passed():
        for item in findings.errors:
            print(f"[{item['severity']}] {item['code']}: {item['message']}", file=sys.stderr)
        return 1
    issues = _issue_records(project_root)
    open_guards = {
        guard
        for issue in issues.values()
        if issue.get("requirement_id") == requirement
        and issue.get("status") not in CLOSED_ISSUE_STATUSES
        for guard in issue.get("guards") or []
    }

    changed_services = _changed_services(changed_files)
    service_filters = set(services)
    ac_filters = set(acs)
    layer_filters = set(layers)
    has_filter = bool(changed_files or service_filters or ac_filters or layer_filters)

    selected: list[dict[str, Any]] = []
    for case in cases.values():
        if case.get("requirement_id") != requirement or case.get("status") != "active":
            continue
        reasons = _case_reasons(
            case, changed_files=changed_files, changed_services=changed_services,
            services=service_filters, acs=ac_filters, layers=layer_filters,
        )
        if case["id"] in open_guards and "open_issue_guard" not in reasons:
            reasons.append("open_issue_guard")
        if has_filter and not reasons:
            continue
        asset = case.get("asset") or {}
        command = None
        if command_template:
            command = (
                command_template
                .replace("{file}", str(asset.get("test_file") or ""))
                .replace("{method}", str(asset.get("test_method") or ""))
                .replace("{collection}", str(asset.get("collection") or ""))
                .replace("{request}", str(asset.get("request_name") or ""))
                .replace("{case}", str(case["id"]))
                .replace("{service}", str(case.get("service_id") or ""))
                .replace("{case_file}", str(case.get("_source") or ""))
            )
        risk_score, risk_factors = _case_risk(case, issues)
        selected.append({
            "case_id": case["id"],
            "layer": case.get("layer"),
            "service_id": case.get("service_id"),
            "ac_ids": case.get("ac_ids") or [],
            "title": case.get("title"),
            "reasons": reasons,
            "risk_score": risk_score,
            "risk_factors": risk_factors,
            "asset": asset,
            "command": command,
        })
    if risk_weighted:
        selected.sort(key=lambda item: (-int(item["risk_score"]),
                                       str(item["layer"]), item["case_id"]))
    else:
        selected.sort(key=lambda item: (str(item["layer"]), item["case_id"]))
    if top:
        selected = selected[:top]
    payload = {
        "requirement_id": requirement,
        "filters": {
            "changed_files": changed_files,
            "services": sorted(service_filters),
            "acs": sorted(ac_filters),
            "layers": sorted(layer_filters),
        },
        "selected": selected,
        "count": len(selected),
        "risk_weighted": risk_weighted,
        "open_issue_guards": sorted(open_guards),
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in selected:
            reason = ",".join(item["reasons"]) or "all"
            print(f"{item['case_id']}\t{item['layer']}\t{item['service_id']}\t{reason}")
        print(f"selected={len(selected)}")
    return 0 if selected else 1


# --------------------------------------------------------------------------- #
# cross-requirement metrics
# --------------------------------------------------------------------------- #


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 2)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 2)


def _issue_age_days(issue: dict[str, Any]) -> float | None:
    created = _parse_timestamp(issue.get("created_at"))
    closed = _parse_timestamp(issue.get("closed_at"))
    if created is None or closed is None:
        return None
    return max(0.0, (closed - created).total_seconds() / 86400)


def compute_metrics(project_root: Path, max_age_days: int = 14) -> dict[str, Any]:
    requirements = _tracker_requirements(project_root)
    if not requirements:
        raise TraceError("requirements-tracker.yaml is missing or empty")
    findings = Findings()
    cases = load_cases(project_root, findings)
    issues = _issue_records(project_root)

    acs_total = acs_covered = 0
    cases_total = cases_passing = 0
    by_layer: dict[str, dict[str, int]] = {layer: {"total": 0, "passing": 0} for layer in LAYERS}
    failed_requirements: list[str] = []
    per_service: dict[str, dict[str, int]] = {}

    for requirement_id in sorted(requirements):
        report = derive_requirement(project_root, requirement_id, cases, issues,
                                    max_age_days=max_age_days)
        summary = report["summary"]
        acs_total += summary["acs_total"]
        acs_covered += summary["acs_covered"]
        cases_total += summary["cases_total"]
        cases_passing += summary["cases_passing"]
        if not report["gates"]["passed"]:
            failed_requirements.append(requirement_id)
        for case in cases.values():
            if case.get("requirement_id") != requirement_id or case.get("status") != "active":
                continue
            layer = str(case.get("layer"))
            bucket = by_layer.setdefault(layer, {"total": 0, "passing": 0})
            bucket["total"] += 1
            if _is_fresh(case.get("last_run") or {}, max_age_days):
                bucket["passing"] += 1
            service = str(case.get("service_id"))
            stats = per_service.setdefault(service, {"cases": 0, "passing": 0, "open_issues": 0})
            stats["cases"] += 1
            if _is_fresh(case.get("last_run") or {}, max_age_days):
                stats["passing"] += 1

    closed = [issue for issue in issues.values()
              if issue.get("status") in CLOSED_ISSUE_STATUSES]
    fixed = [issue for issue in issues.values() if issue.get("status") == "closed"]
    open_issues = [issue for issue in issues.values()
                   if issue.get("status") not in CLOSED_ISSUE_STATUSES]
    escaped = {layer: 0 for layer in ("design", "L1_UT", "L2_API", "L3_UI")}
    for issue in issues.values():
        layer = str(issue.get("escaped_from") or "unknown")
        if layer in escaped:
            escaped[layer] += 1
    guarded = [issue for issue in fixed if issue.get("guards")]
    recurrence = [issue for issue in issues.values() if issue.get("recurrence_of")]
    for issue in issues.values():
        service = str(issue.get("service_id"))
        stats = per_service.setdefault(service, {"cases": 0, "passing": 0, "open_issues": 0})
        if issue.get("status") not in CLOSED_ISSUE_STATUSES:
            stats["open_issues"] += 1

    ages = [age for age in (_issue_age_days(issue) for issue in closed) if age is not None]
    return {
        "generated_at": _now(),
        "requirements": {
            "total": len(requirements),
            "gate_passed": len(requirements) - len(failed_requirements),
            "failed": failed_requirements,
        },
        "acs": {
            "total": acs_total,
            "covered": acs_covered,
            "coverage": round(acs_covered / acs_total, 4) if acs_total else 0.0,
        },
        "cases": {
            "total": cases_total,
            "passing": cases_passing,
            "pass_rate": round(cases_passing / cases_total, 4) if cases_total else 0.0,
            "by_layer": by_layer,
        },
        "issues": {
            "total": len(issues),
            "open": len(open_issues),
            "closed": len(closed),
            "fixed": len(fixed),
            "escaped": escaped,
            "guard_binding": round(len(guarded) / len(fixed), 4) if fixed else 1.0,
            "recurrence": len(recurrence),
            "mttr_days": _median(ages),
        },
        "services": dict(sorted(per_service.items())),
        "findings": findings.items,
    }


def render_metrics_markdown(metrics: dict[str, Any]) -> str:
    requirements = metrics["requirements"]
    acs = metrics["acs"]
    cases = metrics["cases"]
    issues = metrics["issues"]
    lines = [
        "# 追溯与质量度量",
        "",
        f"- 生成时间: `{metrics['generated_at']}`",
        f"- 需求: {requirements['gate_passed']}/{requirements['total']} 通过门禁",
        f"- AC 覆盖: {acs['covered']}/{acs['total']} ({acs['coverage']:.1%})",
        f"- 用例通过: {cases['passing']}/{cases['total']} ({cases['pass_rate']:.1%})",
        f"- 未闭合问题: {issues['open']}",
        f"- 守卫绑定率: {issues['guard_binding']:.1%}",
        f"- 复发问题: {issues['recurrence']}",
    ]
    if issues["mttr_days"] is not None:
        lines.append(f"- 缺陷平均修复时长(中位数): {issues['mttr_days']} 天")
    lines += [
        "",
        "## 分层用例",
        "",
        "| 层 | 总数 | 通过 |",
        "|----|------|------|",
    ]
    for layer, stats in cases["by_layer"].items():
        lines.append(f"| {layer} | {stats['total']} | {stats['passing']} |")
    lines += [
        "",
        "## 漏测归因",
        "",
        "| 本应拦截层 | 数量 |",
        "|-----------|------|",
    ]
    for layer, count in issues["escaped"].items():
        lines.append(f"| {layer} | {count} |")
    lines += [
        "",
        "## 服务",
        "",
        "| 服务 | 用例 | 通过 | 未闭合问题 |",
        "|------|------|------|-----------|",
    ]
    for service, stats in metrics["services"].items():
        lines.append(
            f"| {service} | {stats['cases']} | {stats['passing']} | {stats['open_issues']} |"
        )
    if requirements["failed"]:
        lines += ["", "**门禁未通过的需求:** " + ", ".join(requirements["failed"])]
    lines.append("")
    return "\n".join(lines)


def cmd_metrics(project_root: Path, max_age_days: int, write: str | None,
                as_json: bool, check: bool, min_ac_coverage: float,
                max_open_issues: int, min_guard_binding: float) -> int:
    metrics = compute_metrics(project_root, max_age_days)
    errors = [item for item in metrics.get("findings", [])
              if item.get("severity") == "error"]
    if errors:
        for item in errors:
            print(f"[error] {item['code']}: {item['message']}", file=sys.stderr)
    if write:
        target = project_root / write
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_metrics_markdown(metrics), encoding="utf-8")
        metrics["written"] = str(write)
    if as_json:
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
    else:
        print(render_metrics_markdown(metrics))
    if errors:
        return 1
    if not check:
        return 0
    violations: list[str] = []
    if metrics["acs"]["coverage"] < min_ac_coverage:
        violations.append(
            f"AC coverage {metrics['acs']['coverage']:.1%} < {min_ac_coverage:.1%}"
        )
    if metrics["issues"]["open"] > max_open_issues:
        violations.append(
            f"open issues {metrics['issues']['open']} > {max_open_issues}"
        )
    if metrics["issues"]["guard_binding"] < min_guard_binding:
        violations.append(
            f"guard binding {metrics['issues']['guard_binding']:.1%} < {min_guard_binding:.1%}"
        )
    for violation in violations:
        print(f"metrics: {violation}", file=sys.stderr)
    return 1 if violations else 0


def cmd_orphans(project_root: Path) -> int:
    findings = Findings()
    cases = load_cases(project_root, findings)
    requirements = _tracker_requirements(project_root)
    issues = _issue_records(project_root)
    covered_acs: dict[str, set[str]] = {}
    for case in cases.values():
        if case.get("status") != "active":
            continue
        requirement_id = str(case.get("requirement_id"))
        covered_acs.setdefault(requirement_id, set()).update(case.get("ac_ids") or [])
    for requirement_id in sorted(requirements):
        for ac_id in sorted(_requirement_ac_text(project_root, requirement_id)):
            if ac_id not in covered_acs.get(requirement_id, set()):
                findings.add(
                    "ORPHAN_AC",
                    f"{requirement_id} {ac_id} has no active case",
                    severity="warning",
                )
    for issue_id, issue in sorted(issues.items()):
        if issue.get("status") in GUARDED_ISSUE_STATUSES and not issue.get("guards"):
            findings.add("ORPHAN_ISSUE", f"{issue_id} is {issue.get('status')} without a guard",
                         severity="warning")
        for guard in issue.get("guards") or []:
            if guard not in cases:
                findings.add("ORPHAN_GUARD", f"{issue_id} guards missing case {guard}")
    for item in findings.items:
        print(f"[{item['severity']}] {item['code']}: {item['message']}")
    print(f"orphans={len(findings.errors)}")
    return 0 if findings.passed() else 1


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop trace",
                                     description="Requirement ↔ AC ↔ case traceability")
    parser.add_argument("--project-root", type=Path, default=Path("."))
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="validate case shards and E2E documents")
    validate.add_argument("--requirement")
    validate.add_argument("--json", action="store_true")

    index = sub.add_parser("index", help="rebuild knowledge/test-cases/index.yaml")
    index.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    derive = sub.add_parser("derive", help="regenerate traceability reports")
    derive.add_argument("--requirement")
    derive.add_argument("--update-tracker", action="store_true")

    check = sub.add_parser("check", help="evaluate gates for one requirement")
    check.add_argument("--requirement", required=True)
    check.add_argument("--max-age-days", type=int, default=14)
    check.add_argument("--update-tracker", action="store_true")
    check.add_argument("--json", action="store_true")

    run = sub.add_parser("record-run", help="record one case execution result")
    run.add_argument("--case", required=True)
    run.add_argument("--result", required=True, choices=sorted(RUN_RESULTS))
    run.add_argument("--evidence")
    run.add_argument("--run-id")

    select = sub.add_parser("select", help="select a minimal regression set")
    select.add_argument("--requirement", required=True)
    select.add_argument("--changed-file", action="append", default=[])
    select.add_argument("--service", action="append", default=[])
    select.add_argument("--ac", action="append", default=[])
    select.add_argument("--layer", action="append", default=[],
                        choices=list(LAYERS))
    select.add_argument("--command-template")
    select.add_argument("--risk-weighted", action="store_true",
                        help="sort by issue history instead of layer")
    select.add_argument("--top", type=int)
    select.add_argument("--json", action="store_true")

    metrics = sub.add_parser("metrics", help="cross-requirement quality metrics")
    metrics.add_argument("--max-age-days", type=int, default=14)
    metrics.add_argument("--write", help="write the markdown report to this path")
    metrics.add_argument("--json", action="store_true")
    metrics.add_argument("--check", action="store_true")
    metrics.add_argument("--min-ac-coverage", type=float, default=1.0)
    metrics.add_argument("--max-open-issues", type=int, default=0)
    metrics.add_argument("--min-guard-binding", type=float, default=1.0)

    collect = sub.add_parser("collect", help="import JUnit XML / Newman JSON results")
    collect.add_argument("--requirement", required=True)
    collect.add_argument("--source", required=True,
                         choices=("junit", "newman", "browser"))
    collect.add_argument("--path", required=True)
    collect.add_argument("--strict", action="store_true",
                         help="fail when tests cannot be mapped to registered cases")
    collect.add_argument("--dry-run", action="store_true")

    sub.add_parser("orphans", help="report uncovered ACs and guard gaps")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    project_root = args.project_root.resolve()
    try:
        if args.command == "validate":
            return cmd_validate(project_root, args.requirement, args.json)
        if args.command == "index":
            return cmd_index(project_root)
        if args.command == "derive":
            return cmd_derive(project_root, args.requirement, args.update_tracker)
        if args.command == "check":
            return cmd_check(project_root, args.requirement, args.max_age_days,
                             args.update_tracker, args.json)
        if args.command == "record-run":
            return cmd_record_run(project_root, args.case, args.result,
                                  args.evidence, args.run_id)
        if args.command == "select":
            return cmd_select(project_root, args.requirement,
                              changed_files=args.changed_file,
                              services=args.service, acs=args.ac,
                              layers=args.layer,
                              command_template=args.command_template,
                              as_json=args.json,
                              risk_weighted=args.risk_weighted,
                              top=args.top)
        if args.command == "metrics":
            return cmd_metrics(project_root, args.max_age_days, args.write,
                               args.json, args.check, args.min_ac_coverage,
                               args.max_open_issues, args.min_guard_binding)
        if args.command == "collect":
            return cmd_collect(project_root, args.requirement, args.source,
                               args.path, args.strict, args.dry_run)
        if args.command == "orphans":
            return cmd_orphans(project_root)
    except TraceError as exc:
        print(f"trace: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
