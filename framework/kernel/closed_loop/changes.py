#!/usr/bin/env python3
"""Create, assess, approve, and validate CHG change requests.

The authoritative record is ``knowledge/changes/{CHG}.yaml``.  This module owns
the change request lifecycle up to approval and the deterministic validation
of its impact closure.  Applying dispositions and closing a change remain in
``closed_loop.control`` (``apply-change`` / ``verify-change``).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .control import (
    PipelineError,
    _as_list,
    _change_path,
    _load_cases,
    _load_change,
    _load_issues,
    _load_requirement,
    _load_tasks,
    _now,
    _requirement_acs,
    _write_yaml,
)


CHANGE_TYPES = {
    "clarification",
    "scope_change",
    "design_change",
    "requirement_gap",
    "defect_gap",
    "environment",
}
CHANGE_STATUSES = {"proposed", "approved", "applying", "applied", "verified", "rejected", "withdrawn"}
DETECTED_IN = {
    "T1_design",
    "T2_develop",
    "T3_verify",
    "T4_fix",
    "T5_release",
    "T6_change",
    "manual",
}
ACTIVE_STATUSES = {"proposed", "approved", "applying", "applied", "verified"}
CHANGE_ID_RE = re.compile(r"^CHG-[0-9]{8}-[0-9]{3}$")
REQUIREMENT_ID_RE = re.compile(r"^REQ-[0-9]{8}-[0-9]{3}$")
AC_ID_RE = re.compile(r"^AC-[0-9]+$")
IMPACT_KEYS = {"affected", "dispositions", "new_acs", "retired_acs"}
TASK_ACTIONS = {"freeze", "pause", "invalidate", "refresh", "supersede", "cancel", "noop"}
CASE_ACTIONS = {"refresh", "retire", "invalidate", "supersede", "noop"}
DISPOSITION_FIELDS = {
    "entity_type", "entity_id", "action", "sequence", "status", "reason", "successor_id", "applied_at"
}
ENTITY_TYPES = {"task", "case", "issue", "design", "requirement", "run"}


class ChangeError(PipelineError):
    """Raised when a change request or impact closure is invalid."""


def _validate_change_id(value: str) -> None:
    if not CHANGE_ID_RE.match(value):
        raise ChangeError(f"invalid change id: {value}")


def _validate_requirement_id(value: str) -> None:
    if not REQUIREMENT_ID_RE.match(value):
        raise ChangeError(f"invalid requirement id: {value}")


def _next_change_id(root: Path) -> str:
    date = datetime.now(timezone.utc).strftime("%Y%m%d")
    directory = root / "knowledge" / "changes"
    existing: set[str] = set()
    if directory.is_dir():
        existing = {path.stem for path in directory.glob(f"CHG-{date}-*.yaml")}
    counter = 1
    while f"CHG-{date}-{counter:03d}" in existing:
        counter += 1
    return f"CHG-{date}-{counter:03d}"


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ChangeError(f"{label} must be a mapping")
    return value


def _string_list(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise ChangeError(f"{label} must be a list of non-empty strings")
    return [item.strip() for item in value]


def _normalise_affected(value: Any) -> dict[str, list[str]]:
    if value is None:
        return {}
    affected = _require_mapping(value, "affected")
    normalised: dict[str, list[str]] = {}
    for key, items in affected.items():
        if not isinstance(key, str) or not key.strip():
            raise ChangeError("affected keys must be non-empty strings")
        normalised[key] = _string_list(items, f"affected.{key}")
    return normalised


def _entity_index(entities: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(entity.get("id")): entity for entity in entities if entity.get("id")}


def _validate_dispositions(
    root: Path,
    change: Mapping[str, Any],
    *,
    require_coverage: bool,
) -> list[str]:
    errors: list[str] = []
    tasks = _entity_index(_load_tasks(root))
    cases = _entity_index(_load_cases(root))
    issues = _entity_index(_load_issues(root))
    requirement_id = str(change.get("requirement_id") or "")
    dispositions = _as_list(change.get("dispositions"))
    covered: set[tuple[str, str]] = set()
    for index, disposition in enumerate(dispositions):
        if not isinstance(disposition, Mapping):
            errors.append(f"dispositions[{index}] must be a mapping")
            continue
        unknown = set(disposition) - DISPOSITION_FIELDS
        if unknown:
            errors.append(f"dispositions[{index}] has unsupported fields: {sorted(unknown)}")
        entity_type = str(disposition.get("entity_type") or "")
        entity_id = str(disposition.get("entity_id") or "")
        action = str(disposition.get("action") or "")
        if entity_type not in ENTITY_TYPES:
            errors.append(f"dispositions[{index}] has unsupported entity_type: {entity_type}")
            continue
        if not entity_id:
            errors.append(f"dispositions[{index}] has no entity_id")
            continue
        covered.add((entity_type, entity_id))
        if entity_type == "task":
            if action not in TASK_ACTIONS:
                errors.append(f"unsupported task action: {action}")
            entity = tasks.get(entity_id)
            if entity is None:
                errors.append(f"task not found: {entity_id}")
            elif entity.get("requirement_id") and str(entity.get("requirement_id")) != requirement_id:
                errors.append(f"task {entity_id} belongs to {entity.get('requirement_id')}")
        elif entity_type == "case":
            if action not in CASE_ACTIONS:
                errors.append(f"unsupported case action: {action}")
            entity = cases.get(entity_id)
            if entity is None:
                errors.append(f"case not found: {entity_id}")
            elif entity.get("requirement_id") and str(entity.get("requirement_id")) != requirement_id:
                errors.append(f"case {entity_id} belongs to {entity.get('requirement_id')}")
        elif entity_type == "issue":
            entity = issues.get(entity_id)
            if entity is None:
                errors.append(f"issue not found: {entity_id}")
            elif entity.get("requirement_id") and str(entity.get("requirement_id")) != requirement_id:
                errors.append(f"issue {entity_id} belongs to {entity.get('requirement_id')}")
        status = disposition.get("status")
        allowed_statuses: set[str | None]
        if change.get("status") in {"applying", "applied", "verified"}:
            allowed_statuses = {None, "pending", "failed", "in_progress", "done"}
        else:
            allowed_statuses = {None, "pending", "failed"}
        if status not in allowed_statuses:
            errors.append(
                f"dispositions[{index}] status {status!r} is not valid for "
                f"change status {change.get('status')!r}"
            )
    if require_coverage:
        affected = change.get("affected") or {}
        if isinstance(affected, Mapping):
            for key, entity_type in (("tasks", "task"), ("cases", "case"), ("issues", "issue")):
                for entity_id in _as_list(affected.get(key)):
                    if (entity_type, str(entity_id)) not in covered:
                        errors.append(
                            f"affected {entity_type} {entity_id} has no disposition"
                        )
    return errors


def _validate_affected_references(root: Path, change: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    requirement_id = str(change.get("requirement_id") or "")
    try:
        requirement = _load_requirement(root, requirement_id)
    except PipelineError as exc:
        return [str(exc)]
    acs = set(_requirement_acs(requirement, root, requirement_id))
    new_acs = {
        str(raw.get("id"))
        for raw in _as_list(change.get("new_acs"))
        if isinstance(raw, Mapping) and raw.get("id")
    }
    affected = change.get("affected") or {}
    if not isinstance(affected, Mapping):
        return ["affected must be a mapping"]
    for ac_id in _as_list(affected.get("acs")):
        if str(ac_id) not in acs | new_acs:
            errors.append(f"AC not found in requirement {requirement_id}: {ac_id}")
    tasks = _entity_index(_load_tasks(root, requirement_id))
    cases = _entity_index(_load_cases(root, requirement_id))
    issues = _entity_index(_load_issues(root, requirement_id))
    for key, index in (("tasks", tasks), ("cases", cases), ("issues", issues)):
        for entity_id in _as_list(affected.get(key)):
            if str(entity_id) not in index:
                errors.append(f"affected {key[:-1]} not found for {requirement_id}: {entity_id}")
    for key in ("designs", "services"):
        try:
            _string_list(affected.get(key), f"affected.{key}")
        except ChangeError as exc:
            errors.append(str(exc))
    return errors


def _validate_change_basic(change: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    required = (
        "schema_version",
        "id",
        "requirement_id",
        "type",
        "status",
        "detected_in",
        "summary",
        "ownership",
        "workload",
        "affected",
        "dispositions",
        "created_at",
        "updated_at",
    )
    for key in required:
        if key not in change:
            errors.append(f"missing required field: {key}")
    if change.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if not isinstance(change.get("id"), str) or not CHANGE_ID_RE.match(str(change.get("id"))):
        errors.append("id must match CHG-YYYYMMDD-NNN")
    if not isinstance(change.get("requirement_id"), str) or not REQUIREMENT_ID_RE.match(
        str(change.get("requirement_id"))
    ):
        errors.append("requirement_id must match REQ-YYYYMMDD-NNN")
    if change.get("type") not in CHANGE_TYPES:
        errors.append(f"unsupported change type: {change.get('type')}")
    if change.get("status") not in CHANGE_STATUSES:
        errors.append(f"unsupported change status: {change.get('status')}")
    if change.get("detected_in") not in DETECTED_IN:
        errors.append(f"unsupported detected_in: {change.get('detected_in')}")
    if not isinstance(change.get("summary"), str) or not change.get("summary", "").strip():
        errors.append("summary must be non-empty")
    ownership = change.get("ownership")
    if not isinstance(ownership, Mapping):
        errors.append("ownership must be a mapping")
    else:
        for role in ("creator", "owner", "executor"):
            actor = ownership.get(role)
            if not isinstance(actor, Mapping) or not actor.get("kind") or not actor.get("id"):
                errors.append(f"ownership.{role} must be a non-empty actor")
    workload = change.get("workload")
    if not isinstance(workload, Mapping):
        errors.append("workload must be a mapping")
    else:
        estimate = workload.get("estimate_hours")
        if isinstance(estimate, bool) or not isinstance(estimate, (int, float)) or estimate < 0:
            errors.append("workload.estimate_hours must be a non-negative number")
    if not isinstance(change.get("affected"), Mapping):
        errors.append("affected must be a mapping")
    if not isinstance(change.get("dispositions"), list):
        errors.append("dispositions must be a list")
    if change.get("status") in {"approved", "applying", "applied", "verified"}:
        approvals = [
            item for item in _as_list(change.get("approvals"))
            if isinstance(item, Mapping) and item.get("decision") == "approved"
        ]
        if not approvals:
            errors.append("approved or later change needs an approval record")
    if change.get("status") == "verified":
        if not change.get("verified_at"):
            errors.append("verified change needs verified_at")
        if change.get("revision_after") is None:
            errors.append("verified change needs revision_after")
    if change.get("status") in ACTIVE_STATUSES and not _as_list(change.get("evidence")):
        errors.append("change needs at least one evidence item")
    return errors


def _validate_change(
    root: Path,
    change: Mapping[str, Any],
    *,
    require_coverage: bool,
) -> list[str]:
    errors = _validate_change_basic(change)
    errors.extend(_validate_affected_references(root, change))
    errors.extend(_validate_dispositions(root, change, require_coverage=require_coverage))
    return errors


def _persist(root: Path, change: Mapping[str, Any]) -> Path:
    change_id = str(change.get("id"))
    _validate_change_id(change_id)
    data = {key: value for key, value in change.items() if not key.startswith("_")}
    path = _change_path(root, change_id)
    _write_yaml(path, data)
    return path


def _normalise_impact(impact: Mapping[str, Any]) -> dict[str, Any]:
    unknown = set(impact) - IMPACT_KEYS
    if unknown:
        raise ChangeError(f"impact file has unsupported keys: {sorted(unknown)}")
    result: dict[str, Any] = {}
    if "affected" in impact:
        result["affected"] = _normalise_affected(impact.get("affected"))
    if "dispositions" in impact:
        raw_dispositions = impact.get("dispositions")
        if not isinstance(raw_dispositions, list):
            raise ChangeError("impact dispositions must be a list")
        dispositions: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_dispositions):
            disposition = _require_mapping(raw, f"dispositions[{index}]")
            unknown_fields = set(disposition) - DISPOSITION_FIELDS
            if unknown_fields:
                raise ChangeError(
                    f"dispositions[{index}] has unsupported fields: {sorted(unknown_fields)}"
                )
            disposition = dict(disposition)
            disposition.setdefault("sequence", index + 1)
            disposition.setdefault("status", "pending")
            dispositions.append(disposition)
        result["dispositions"] = dispositions
    if "new_acs" in impact:
        raw_new = impact.get("new_acs")
        if not isinstance(raw_new, list):
            raise ChangeError("impact new_acs must be a list")
        new_acs: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, raw in enumerate(raw_new):
            ac = _require_mapping(raw, f"new_acs[{index}]")
            ac_id = str(ac.get("id") or "")
            if not AC_ID_RE.match(ac_id) or ac_id in seen:
                raise ChangeError(f"new_acs[{index}] has an invalid or duplicate id: {ac_id}")
            if not isinstance(ac.get("text"), str) or not ac["text"].strip():
                raise ChangeError(f"new_acs[{index}] requires non-empty text")
            if ac.get("priority") not in {"P0", "P1", "P2", "P3"}:
                raise ChangeError(f"new_acs[{index}] has an invalid priority")
            layers = ac.get("layers")
            if not isinstance(layers, list) or not layers or any(
                layer not in {"L1_UT", "L2_API", "L3_UI"} for layer in layers
            ):
                raise ChangeError(f"new_acs[{index}] has invalid layers")
            seen.add(ac_id)
            new_acs.append(
                {
                    "id": ac_id,
                    "text": ac["text"].strip(),
                    "priority": ac["priority"],
                    "layers": list(layers),
                }
            )
        result["new_acs"] = new_acs
    if "retired_acs" in impact:
        retired = _string_list(impact.get("retired_acs"), "impact.retired_acs")
        if any(not AC_ID_RE.match(item) for item in retired):
            raise ChangeError("impact retired_acs entries must match AC-N")
        result["retired_acs"] = retired
    if not result:
        raise ChangeError("impact file is empty")
    return result


def new_change(
    project_root: Path,
    *,
    requirement_id: str,
    change_type: str,
    summary: str,
    evidence: Iterable[str],
    detected_in: str = "manual",
    owner: str | None = None,
    estimate_hours: float = 1.0,
    change_id: str | None = None,
    affected: Mapping[str, Iterable[str]] | None = None,
) -> Path:
    """Create a proposed CHG without applying anything to the requirement."""
    root = Path(project_root).resolve()
    _validate_requirement_id(requirement_id)
    if change_type not in CHANGE_TYPES:
        raise ChangeError(f"unsupported change type: {change_type}")
    if detected_in not in DETECTED_IN:
        raise ChangeError(f"unsupported detected_in: {detected_in}")
    if not isinstance(summary, str) or not summary.strip():
        raise ChangeError("change summary cannot be empty")
    if estimate_hours < 0:
        raise ChangeError("estimate_hours must be non-negative")
    evidence_items = [str(item).strip() for item in evidence if str(item).strip()]
    if not evidence_items:
        raise ChangeError("at least one evidence path is required")

    requirement = _load_requirement(root, requirement_id)
    if not requirement:
        raise ChangeError(f"requirement not found: {requirement_id}")
    change_id = change_id or _next_change_id(root)
    _validate_change_id(change_id)
    path = _change_path(root, change_id)
    if path.exists():
        raise ChangeError(f"change already exists: {change_id}")

    ownership = copy.deepcopy(requirement.get("ownership")) if isinstance(
        requirement.get("ownership"), Mapping
    ) else {}
    if owner:
        ownership["owner"] = {"kind": "human", "id": owner}
    owner_actor = ownership.get("owner")
    if not isinstance(owner_actor, Mapping):
        raise ChangeError("requirement has no ownership.owner; pass --owner")
    for role in ("creator", "executor"):
        if not isinstance(ownership.get(role), Mapping):
            ownership[role] = copy.deepcopy(owner_actor)
    if not isinstance(ownership.get("creator"), Mapping) or not isinstance(
        ownership.get("executor"), Mapping
    ):
        raise ChangeError("ownership must have creator, owner, and executor")

    affected_map = _normalise_affected(affected or {})
    change: dict[str, Any] = {
        "schema_version": 1,
        "id": change_id,
        "requirement_id": requirement_id,
        "type": change_type,
        "status": "proposed",
        "revision_before": int(requirement.get("revision") or 1),
        "detected_in": detected_in,
        "summary": summary.strip(),
        "evidence": [{"path": item} for item in evidence_items],
        "ownership": ownership,
        "workload": {"estimate_hours": float(estimate_hours)},
        "affected": affected_map,
        "dispositions": [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    _persist(root, change)
    return path


def record_approval(
    project_root: Path,
    change_id: str,
    *,
    by: str,
    reason: str = "",
    reject: bool = False,
) -> dict[str, Any]:
    """Record a human approval or rejection for a proposed CHG."""
    root = Path(project_root).resolve()
    change = _load_change(root, change_id)
    if change.get("status") != "proposed":
        raise ChangeError(
            f"change {change_id} is {change.get('status')}; only proposed changes can be decided"
        )
    if not by.strip():
        raise ChangeError("approval requires --by")
    if reject and not reason.strip():
        raise ChangeError("rejection requires --reason")
    if not reject:
        errors = _validate_change(root, change, require_coverage=True)
        if errors:
            raise ChangeError("change is not ready for approval: " + "; ".join(errors))
    decision = "rejected" if reject else "approved"
    approvals = list(_as_list(change.get("approvals")))
    approvals.append(
        {
            "by": by.strip(),
            "decision": decision,
            "reason": reason.strip(),
            "at": _now(),
        }
    )
    change["approvals"] = approvals
    change["status"] = "rejected" if reject else "approved"
    change["updated_at"] = _now()
    _persist(root, change)
    return {"change_id": change_id, "status": change["status"], "approvals": approvals}


def assess_change(
    project_root: Path,
    change_id: str,
    impact_path: Path,
) -> dict[str, Any]:
    """Merge an impact closure file into a proposed/approved CHG and validate it."""
    root = Path(project_root).resolve()
    change = _load_change(root, change_id)
    if change.get("status") not in {"proposed", "approved"}:
        raise ChangeError(
            f"change {change_id} is {change.get('status')}; impact can only be updated before apply"
        )
    try:
        impact = yaml.safe_load(Path(impact_path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ChangeError(f"cannot read impact file {impact_path}: {exc}") from exc
    if not isinstance(impact, Mapping):
        raise ChangeError("impact file must contain a mapping")
    normalised = _normalise_impact(impact)

    for key in ("affected", "dispositions", "new_acs", "retired_acs"):
        if key in normalised:
            change[key] = normalised[key]
    if "new_acs" in normalised:
        existing = {
            str(raw.get("id")) for raw in _as_list(
                _load_requirement(root, str(change["requirement_id"])).get("acs")
            ) if isinstance(raw, Mapping)
        }
        for ac in normalised["new_acs"]:
            if ac["id"] in existing:
                raise ChangeError(f"new AC already exists in requirement: {ac['id']}")
    if "retired_acs" in normalised:
        requirement = _load_requirement(root, str(change["requirement_id"]))
        existing_acs = {
            str(raw.get("id")) for raw in _as_list(requirement.get("acs"))
            if isinstance(raw, Mapping)
        } | {str(raw.get("id")) for raw in _as_list(change.get("new_acs"))}
        for ac_id in normalised["retired_acs"]:
            if ac_id not in existing_acs:
                raise ChangeError(f"retired AC not found in requirement: {ac_id}")

    errors = _validate_change(root, change, require_coverage=True)
    if errors:
        raise ChangeError("impact closure is invalid: " + "; ".join(errors))
    change["updated_at"] = _now()
    _persist(root, change)
    return {
        "change_id": change_id,
        "status": change["status"],
        "affected": change.get("affected") or {},
        "dispositions": len(_as_list(change.get("dispositions"))),
    }


def check_change(project_root: Path, change_id: str) -> dict[str, Any]:
    root = Path(project_root).resolve()
    change = _load_change(root, change_id)
    errors = _validate_change(root, change, require_coverage=True)
    return {"change_id": change_id, "passed": not errors, "errors": errors}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m closed_loop change",
        description="Create, assess, approve, and validate CHG change requests",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="create a proposed change request")
    new.add_argument("--project-root", type=Path, default=Path("."))
    new.add_argument("--requirement", required=True)
    new.add_argument("--type", dest="change_type", required=True, choices=sorted(CHANGE_TYPES))
    new.add_argument("--summary", required=True)
    new.add_argument("--detected-in", default="manual", choices=sorted(DETECTED_IN))
    new.add_argument("--evidence", action="append", required=True)
    new.add_argument("--owner")
    new.add_argument("--estimate-hours", type=float, default=1.0)
    new.add_argument("--change-id")
    new.add_argument("--ac", action="append", default=[])
    new.add_argument("--task", action="append", default=[])
    new.add_argument("--case", action="append", default=[])
    new.add_argument("--issue", action="append", default=[])
    new.add_argument("--design", action="append", default=[])
    new.add_argument("--service", action="append", default=[])
    new.set_defaults(handler="new")

    approve = sub.add_parser("approve", help="record human approval or rejection")
    approve.add_argument("--project-root", type=Path, default=Path("."))
    approve.add_argument("--change", required=True)
    approve.add_argument("--by", required=True)
    approve.add_argument("--reason", default="")
    approve.add_argument("--reject", action="store_true")
    approve.set_defaults(handler="approve")

    assess = sub.add_parser("assess", help="merge and validate an impact closure file")
    assess.add_argument("--project-root", type=Path, default=Path("."))
    assess.add_argument("--change", required=True)
    assess.add_argument("--impact", type=Path, required=True)
    assess.set_defaults(handler="assess")

    check = sub.add_parser("check", help="validate a change request and its closure")
    check.add_argument("--project-root", type=Path, default=Path("."))
    check.add_argument("--change", required=True)
    check.set_defaults(handler="check")
    return parser


def _print_json(payload: Mapping[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.project_root.resolve()
    try:
        if args.handler == "new":
            affected: dict[str, list[str]] = {}
            for key, values in (
                ("acs", args.ac),
                ("tasks", args.task),
                ("cases", args.case),
                ("issues", args.issue),
                ("designs", args.design),
                ("services", args.service),
            ):
                if values:
                    affected[key] = values
            path = new_change(
                root,
                requirement_id=args.requirement,
                change_type=args.change_type,
                summary=args.summary,
                evidence=args.evidence,
                detected_in=args.detected_in,
                owner=args.owner,
                estimate_hours=args.estimate_hours,
                change_id=args.change_id,
                affected=affected,
            )
            _print_json(
                {
                    "ok": True,
                    "change_id": path.stem,
                    "path": str(path.relative_to(root)),
                    "status": "proposed",
                }
            )
            return 0
        if args.handler == "approve":
            result = record_approval(
                root,
                args.change,
                by=args.by,
                reason=args.reason,
                reject=args.reject,
            )
            _print_json({"ok": True, **result})
            return 0
        if args.handler == "assess":
            result = assess_change(root, args.change, args.impact)
            _print_json({"ok": True, **result})
            return 0
        if args.handler == "check":
            result = check_change(root, args.change)
            _print_json({"ok": result["passed"], **result})
            return 0 if result["passed"] else 1
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
