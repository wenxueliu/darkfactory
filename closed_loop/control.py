#!/usr/bin/env python3
"""Deterministic control-plane CLI for the closed-loop kernel.

Commands implemented here:

    check-preconditions       validate a stage entry before work starts
    gate                      evaluate one gate (and optional check class)
    apply-change              apply an approved CHG to the control plane
    dispatch                  compute ready tasks and per-service queues
    check-release-readiness   T5 preflight wrapper (read-only)
    check-change-apply        T6 apply wrapper (read-only)

The CLI only reads/writes YAML/JSON and never calls an LLM. Paths are relative
to the project root. Exit codes: 0 = pass, 1 = violations, 2 = usage/IO error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml
except ImportError as exc:  # pragma: no cover - depends on install env
    raise RuntimeError("closed_loop control requires PyYAML >= 6.0") from exc


SCHEMA_VERSION = 1
DONE_TASK_STATUSES = {"done"}
CLOSED_ISSUE_STATUSES = {"closed", "duplicate", "wontfix"}
ACTIVE_CASE_STATUSES = {"active", "passing", "failing"}
PASS_RESULTS = {"pass"}
RETIRED_TASK_STATUSES = {"cancelled", "superseded"}
PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
STAGES = {"design", "dev", "verify", "fix", "release", "change"}
GATE_CLASSES = {
    "G1": {"design", "tasks"},
    "G2": {"quality", "trace"},
    "G3": {"coverage", "failures", "freshness"},
    "G4": {"detected", "guard", "closure"},
    "G5": {"readiness", "approval", "artifacts"},
    "CHANGE": {"closure"},
}
AC_IN_MD = re.compile(r"^\s*\|\s*(AC-\d+)\s*\|")


class PipelineError(RuntimeError):
    """Unusable input (as opposed to a gate violation)."""


# --------------------------------------------------------------------------- #
# basic helpers
# --------------------------------------------------------------------------- #


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _root(value: str | os.PathLike[str]) -> Path:
    return Path(value).expanduser().resolve()


def _read_yaml(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PipelineError(f"cannot read YAML {path}: {exc}") from exc
    return default if data is None else data


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"cannot read JSON {path}: {exc}") from exc


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _write_yaml(path: Path, data: Any) -> None:
    _atomic_write(
        path,
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000),
    )


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _fail(failures: list[dict[str, Any]], code: str, message: str,
          *, entity: str | None = None, evidence: str | None = None) -> None:
    failures.append({
        "code": code,
        "message": message,
        "entity": entity,
        "evidence": evidence,
    })


def _payload(ok: bool, **extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"passed": ok, "checked_at": _now()}
    result.update(extra)
    return result


def _print_payload(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    status = "PASS" if payload.get("passed") else "FAIL"
    print(f"{status} {payload.get('gate') or payload.get('stage') or payload.get('command', '')}".strip())
    for item in payload.get("failures") or payload.get("blockers") or []:
        code = item.get("code") or "FAIL"
        entity = item.get("entity")
        suffix = f" [{entity}]" if entity else ""
        print(f"  - {code}{suffix}: {item.get('message', '')}")
    if payload.get("detail"):
        print(payload["detail"])


# --------------------------------------------------------------------------- #
# entity loading
# --------------------------------------------------------------------------- #


def _requirement_path(root: Path, requirement_id: str) -> Path:
    return root / "knowledge" / "requirements" / requirement_id / "requirement.yaml"


def _load_requirement(root: Path, requirement_id: str) -> dict[str, Any]:
    data = _read_yaml(_requirement_path(root, requirement_id))
    if not isinstance(data, dict):
        raise PipelineError(f"requirement not found: {requirement_id}")
    data.setdefault("id", requirement_id)
    return data


def _requirement_acs(requirement: dict[str, Any], root: Path, requirement_id: str) -> dict[str, dict[str, Any]]:
    """AC definitions from requirement.yaml, falling back to requirement.md."""
    result: dict[str, dict[str, Any]] = {}
    for raw in _as_list(requirement.get("acs")):
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        ac_id = str(raw["id"])
        result[ac_id] = {
            "id": ac_id,
            "text": _text(raw.get("text")),
            "revision": int(raw.get("revision") or 1),
            "layers": list(raw.get("layers") or []),
            "status": str(raw.get("status") or "active"),
        }
    if not result:
        path = root / "knowledge" / "requirements" / requirement_id / "requirement.md"
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                match = AC_IN_MD.match(line)
                if not match:
                    continue
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                text = cells[2] if len(cells) > 2 else ""
                result[match.group(1)] = {
                    "id": match.group(1),
                    "text": text,
                    "revision": 1,
                    "layers": [],
                    "status": "active",
                }
    return result


def _task_files(root: Path) -> list[Path]:
    directory = root / "knowledge" / "tasks"
    if not directory.is_dir():
        return []
    return [
        path for path in sorted(directory.glob("*.yaml"))
        if path.name != "index.yaml" and path.parent == directory
    ]


def _load_tasks(root: Path, requirement_id: str | None = None) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for path in _task_files(root):
        data = _read_yaml(path)
        if not isinstance(data, dict) or not data.get("id"):
            continue
        if requirement_id and data.get("requirement_id") != requirement_id:
            continue
        data["_path"] = path
        tasks.append(data)
    tasks.sort(key=lambda item: str(item.get("id")))
    return tasks


def _normalise_deps(task: dict[str, Any]) -> list[str]:
    deps: list[str] = []
    for raw in _as_list(task.get("depends_on")):
        if isinstance(raw, dict):
            value = raw.get("task_id") or raw.get("id")
        else:
            value = raw
        if value:
            deps.append(str(value))
    return deps


def _task_complete(task: dict[str, Any], by_id: dict[str, dict[str, Any]],
                   seen: set[str] | None = None) -> bool:
    """done/cancelled are terminal; superseded follows its successor."""
    task_id = str(task.get("id"))
    seen = set() if seen is None else seen
    if task_id in seen:
        return False
    seen.add(task_id)
    status = str(task.get("status") or "")
    if status in {"done", "cancelled"}:
        return True
    if status == "superseded":
        successor_id = str((task.get("links") or {}).get("superseded_by") or "")
        successor = by_id.get(successor_id)
        return bool(successor and _task_complete(successor, by_id, seen))
    return False


def _task_priority(task: dict[str, Any]) -> int:
    return PRIORITY_ORDER.get(str(task.get("priority") or "P3"), 9)


def _case_files(root: Path) -> Iterable[tuple[dict[str, Any], Path, dict[str, Any]]]:
    directory = root / "knowledge" / "test-cases"
    if directory.is_dir():
        for path in sorted(directory.glob("*.yaml")):
            if path.name == "index.yaml":
                continue
            data = _read_yaml(path)
            if isinstance(data, dict) and data.get("id"):
                yield data, path, data
    requirements = root / "knowledge" / "requirements"
    if requirements.is_dir():
        for path in sorted(requirements.glob("*/e2e-cases.yaml")):
            document = _read_yaml(path)
            if not isinstance(document, dict):
                continue
            for case in _as_list(document.get("cases")):
                if isinstance(case, dict) and case.get("id"):
                    yield case, path, document


def _load_cases(root: Path, requirement_id: str | None = None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for case, path, document in _case_files(root):
        if requirement_id and case.get("requirement_id") != requirement_id:
            continue
        case = dict(case)
        case["_path"] = path
        case["_document"] = document
        cases.append(case)
    cases.sort(key=lambda item: str(item.get("id")))
    return cases


def _case_status(case: dict[str, Any]) -> str:
    return str(case.get("status") or "active")


def _case_is_active(case: dict[str, Any]) -> bool:
    return _case_status(case) in ACTIVE_CASE_STATUSES


def _issue_files(root: Path) -> Iterable[Path]:
    directory = root / "knowledge" / "issues"
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*/issue.yaml"))


def _load_issues(root: Path, requirement_id: str | None = None) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for path in _issue_files(root):
        data = _read_yaml(path)
        if not isinstance(data, dict) or not data.get("id"):
            continue
        if requirement_id and data.get("requirement_id") != requirement_id:
            continue
        data["_path"] = path
        issues.append(data)
    return issues


def _change_path(root: Path, change_id: str) -> Path:
    return root / "knowledge" / "changes" / f"{change_id}.yaml"


def _load_change(root: Path, change_id: str) -> dict[str, Any]:
    data = _read_yaml(_change_path(root, change_id))
    if not isinstance(data, dict):
        raise PipelineError(f"change not found: {change_id}")
    data.setdefault("id", change_id)
    data["_path"] = _change_path(root, change_id)
    return data


def _release_path(root: Path, release_id: str) -> Path:
    return root / "knowledge" / "releases" / f"{release_id}.yaml"


def _load_release(root: Path, release_id: str) -> dict[str, Any]:
    data = _read_yaml(_release_path(root, release_id))
    if not isinstance(data, dict):
        raise PipelineError(f"release not found: {release_id}")
    data.setdefault("id", release_id)
    return data


def _read_locks(root: Path) -> dict[str, Any]:
    data = _read_yaml(root / "knowledge" / "pipeline" / "locks.yaml", {})
    return data if isinstance(data, dict) else {}


def _lock_is_active(lock: Any) -> bool:
    if not isinstance(lock, dict):
        return False
    expires = _parse_time(lock.get("expires_at"))
    return expires is None or expires > datetime.now(timezone.utc)


def _service_lock(root: Path, service_id: str) -> dict[str, Any] | None:
    locks = _read_locks(root).get("services") or {}
    lock = locks.get(service_id)
    return lock if _lock_is_active(lock) else None


# --------------------------------------------------------------------------- #
# context
# --------------------------------------------------------------------------- #


def _context_path(root: Path, value: str | os.PathLike[str]) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


def _load_context(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise PipelineError(f"context file not found: {path}")
    if path.suffix.lower() in {".yaml", ".yml"}:
        data = _read_yaml(path)
    else:
        data = _read_json(path)
    if not isinstance(data, dict):
        raise PipelineError(f"context must be an object: {path}")
    return data


# --------------------------------------------------------------------------- #
# check-preconditions
# --------------------------------------------------------------------------- #


def _check_design(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id = _text(ctx.get("requirement_id"))
    requirement = _load_requirement(root, requirement_id)
    if requirement.get("status") == "cancelled":
        _fail(failures, "REQUIREMENT_CANCELLED", "requirement is cancelled", entity=requirement_id)
    change_id = _text(ctx.get("change_id"))
    if change_id:
        change = _load_change(root, change_id)
        if change.get("status") not in {"approved", "applied", "verified"}:
            _fail(failures, "CHANGE_NOT_APPROVED",
                  f"change {change_id} status is {change.get('status')}, "
                  "expected approved/applied/verified", entity=change_id)
        if change.get("requirement_id") != requirement_id:
            _fail(failures, "CHANGE_REQUIREMENT_MISMATCH",
                  "change belongs to a different requirement", entity=change_id)
    revision = ctx.get("requirement_revision")
    if revision is not None and int(revision) != int(requirement.get("revision") or 1):
        _fail(failures, "REVISION_MISMATCH",
              f"context revision {revision} != requirement revision {requirement.get('revision')}",
              entity=requirement_id)


def _check_dev(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id = _text(ctx.get("requirement_id"))
    task_id = _text(ctx.get("task_id"))
    tasks = _load_tasks(root, requirement_id)
    task = next((item for item in tasks if item.get("id") == task_id), None)
    if task is None:
        _fail(failures, "TASK_NOT_FOUND", f"task not found: {task_id}", entity=task_id)
        return
    if task.get("status") not in {"ready", "paused"}:
        _fail(failures, "TASK_NOT_READY",
              f"task status is {task.get('status')}, expected ready/paused", entity=task_id)
    if task.get("validity") not in {None, "valid"}:
        _fail(failures, "TASK_NOT_VALID",
              f"task validity is {task.get('validity')}", entity=task_id)
    requirement = _load_requirement(root, requirement_id)
    if requirement.get("status") in {"cancelled", "released"}:
        _fail(failures, "REQUIREMENT_STATE",
              f"requirement status is {requirement.get('status')}", entity=requirement_id)
    by_id = {str(item.get("id")): item for item in tasks}
    for dep in _normalise_deps(task):
        dependency = by_id.get(dep)
        if dependency is None:
            _fail(failures, "TASK_DEP_UNKNOWN", f"dependency not found: {dep}", entity=task_id)
        elif not _task_complete(dependency, by_id):
            _fail(failures, "TASK_BLOCKED",
                  f"dependency {dep} is not complete", entity=task_id)
    revision = ctx.get("requirement_revision")
    if revision is not None and int(revision) != int(requirement.get("revision") or 1):
        _fail(failures, "REVISION_MISMATCH",
              f"context revision {revision} != requirement revision {requirement.get('revision')}",
              entity=requirement_id)
    service_id = _text(task.get("service_id"))
    lock = _service_lock(root, service_id)
    if lock and lock.get("instance_id") not in {None, ctx.get("instance_id")} \
            and lock.get("task_id") != task_id:
        _fail(failures, "SERVICE_LOCKED",
              f"{service_id} is held by {lock.get('instance_id')}", entity=service_id)


def _check_verify(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id = _text(ctx.get("requirement_id"))
    _load_requirement(root, requirement_id)
    if _as_list(ctx.get("case_ids")):
        return
    tasks = _load_tasks(root, requirement_id)
    if not tasks:
        _fail(failures, "NO_TASKS", "requirement has no tasks", entity=requirement_id)
        return
    by_id = {str(task.get("id")): task for task in tasks}
    unfinished = [
        str(task.get("id")) for task in tasks
        if not _task_complete(task, by_id)
    ]
    if unfinished:
        _fail(failures, "TASKS_UNFINISHED",
              f"{len(unfinished)} development task(s) not done: {', '.join(unfinished[:5])}",
              entity=requirement_id)


def _check_fix(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    issue_id = _text(ctx.get("issue_id"))
    issues = {str(item.get("id")): item for item in _load_issues(root)}
    issue = issues.get(issue_id)
    if issue is None:
        _fail(failures, "ISSUE_NOT_FOUND", f"issue not found: {issue_id}", entity=issue_id)
        return
    if issue.get("status") in CLOSED_ISSUE_STATUSES:
        _fail(failures, "ISSUE_CLOSED", f"issue {issue_id} is already closed", entity=issue_id)
    if not _as_list(issue.get("ac_ids")):
        _fail(failures, "ISSUE_WITHOUT_AC",
              "issue has no AC; open a CHG before fixing", entity=issue_id)
    case_id = _text((issue.get("detected_by") or {}).get("case_id"))
    if not case_id:
        _fail(failures, "NO_DETECTED_CASE",
              "issue has no detected_by.case_id", entity=issue_id)
        return
    cases = {str(case.get("id")): case for case in _load_cases(root)}
    if case_id not in cases:
        _fail(failures, "DETECTED_CASE_NOT_FOUND",
              f"detected case not found: {case_id}", entity=issue_id)
    service_id = _text(issue.get("service_id"))
    lock = _service_lock(root, service_id)
    if lock and lock.get("instance_id") not in {None, ctx.get("instance_id")} \
            and lock.get("issue_id") != issue_id:
        _fail(failures, "SERVICE_LOCKED",
              f"{service_id} is held by {lock.get('instance_id')}", entity=service_id)


def _check_change(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    change_id = _text(ctx.get("change_id"))
    change = _load_change(root, change_id)
    if change.get("status") not in {"proposed", "approved"}:
        _fail(failures, "CHANGE_STATE",
              f"change status is {change.get('status')}, expected proposed/approved",
              entity=change_id)
    affected = change.get("affected") or {}
    if not any(_as_list(affected.get(key)) for key in ("acs", "tasks", "cases", "issues", "designs")):
        _fail(failures, "CHANGE_WITHOUT_AFFECTED",
              "change has no affected entities", entity=change_id)
    if not _as_list(change.get("evidence")):
        _fail(failures, "CHANGE_WITHOUT_EVIDENCE",
              "change has no evidence", entity=change_id)


def _check_release(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    release_id = _text(ctx.get("release_id"))
    release = _load_release(root, release_id)
    if release.get("status") == "released":
        _fail(failures, "RELEASE_ALREADY_DONE", f"release {release_id} is already released",
              entity=release_id)


def cmd_check_preconditions(root: Path, stage: str, context_path: Path,
                            as_json: bool) -> int:
    if stage not in STAGES:
        raise PipelineError(f"unknown stage: {stage}")
    context = _load_context(context_path)
    failures: list[dict[str, Any]] = []
    handlers = {
        "design": _check_design,
        "dev": _check_dev,
        "verify": _check_verify,
        "fix": _check_fix,
        "change": _check_change,
        "release": _check_release,
    }
    try:
        handlers[stage](root, context, failures)
    except PipelineError as exc:
        _fail(failures, "ENTITY_ERROR", str(exc))
    payload = _payload(
        not failures,
        command="check-preconditions",
        stage=stage,
        instance_id=context.get("instance_id"),
        failures=failures,
        blockers=failures,
    )
    _print_payload(payload, as_json)
    return 0 if not failures else 1


# --------------------------------------------------------------------------- #
# gate
# --------------------------------------------------------------------------- #


def _load_requirement_context(root: Path, ctx: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    requirement_id = _text(ctx.get("requirement_id"))
    if not requirement_id:
        raise PipelineError("context has no requirement_id")
    return requirement_id, _load_requirement(root, requirement_id)


def _coverage(root: Path, requirement_id: str,
              *, active_only: bool = True) -> tuple[dict[str, dict[str, Any]], list[str]]:
    requirement = _load_requirement(root, requirement_id)
    acs = {
        ac_id: info for ac_id, info in _requirement_acs(requirement, root, requirement_id).items()
        if info.get("status") != "retired"
    }
    if active_only:
        cases = [case for case in _load_cases(root, requirement_id) if _case_is_active(case)]
    else:
        cases = [
            case for case in _load_cases(root, requirement_id)
            if _case_status(case) not in {"retired", "obsolete", "superseded", "quarantined"}
        ]
    covered: set[str] = set()
    for case in cases:
        covered.update(str(ac) for ac in _as_list(case.get("ac_ids")))
    return acs, [ac for ac in acs if ac not in covered]


def _gate_design(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, requirement = _load_requirement_context(root, ctx)
    acs, uncovered = _coverage(root, requirement_id, active_only=False)
    if uncovered:
        _fail(failures, "AC_UNCOVERED",
              f"{len(uncovered)} AC(s) have no planned case: {', '.join(uncovered[:8])}",
              entity=requirement_id)
    cases = [
        case for case in _load_cases(root, requirement_id)
        if _case_status(case) not in {"retired", "obsolete", "superseded", "quarantined"}
    ]
    for ac_id, info in acs.items():
        for layer in _as_list(info.get("layers")):
            if not any(
                ac_id in [str(item) for item in _as_list(case.get("ac_ids"))]
                and case.get("layer") == layer
                for case in cases
            ):
                _fail(failures, "AC_LAYER_UNCOVERED",
                      f"{ac_id} has no planned case for {layer}", entity=requirement_id)
    for question in _as_list(requirement.get("open_questions")):
        if isinstance(question, dict) and question.get("blocking") and question.get("status") == "open":
            _fail(failures, "BLOCKING_QUESTION",
                  f"blocking question {question.get('id')} is still open", entity=requirement_id)


def _gate_tasks(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    tasks = _load_tasks(root, requirement_id)
    if not tasks:
        _fail(failures, "NO_TASKS", "requirement has no tasks", entity=requirement_id)
        return
    by_id = {str(task.get("id")): task for task in tasks}
    requirement = _load_requirement(root, requirement_id)
    known_acs = {
        ac_id for ac_id, info in _requirement_acs(requirement, root, requirement_id).items()
        if info.get("status") != "retired"
    }
    service_scope = {str(item) for item in _as_list(requirement.get("service_scope"))}
    for task in tasks:
        task_id = str(task.get("id"))
        if not task.get("service_id"):
            _fail(failures, "TASK_WITHOUT_SERVICE", "task has no service_id", entity=task_id)
        elif service_scope and str(task.get("service_id")) not in service_scope:
            _fail(failures, "TASK_SERVICE_OUT_OF_SCOPE",
                  f"service {task.get('service_id')} is not in requirement scope", entity=task_id)
        if not _as_list(task.get("ac_ids")):
            _fail(failures, "TASK_WITHOUT_AC", "task has no AC", entity=task_id)
        else:
            for ac_id in _as_list(task.get("ac_ids")):
                if known_acs and str(ac_id) not in known_acs:
                    _fail(failures, "TASK_UNKNOWN_AC", f"AC not found: {ac_id}", entity=task_id)
        ownership = task.get("ownership") or {}
        for role in ("creator", "owner", "executor"):
            if not (ownership.get(role) or {}).get("id"):
                _fail(failures, "TASK_OWNERSHIP", f"task missing ownership.{role}", entity=task_id)
        if not (task.get("workload") or {}).get("estimate_hours"):
            _fail(failures, "TASK_ESTIMATE", "task has no estimate_hours", entity=task_id)
        if not _as_list(task.get("definition_of_done")):
            _fail(failures, "TASK_DOD", "task has no definition_of_done", entity=task_id)
        deps = _normalise_deps(task)
        for dep in deps:
            if dep not in by_id:
                _fail(failures, "TASK_DEP_UNKNOWN", f"unknown dependency {dep}", entity=task_id)
            if dep == task_id:
                _fail(failures, "TASK_SELF_DEP", "task depends on itself", entity=task_id)
        confidence = str((task.get("workload") or {}).get("estimate_confidence") or "medium")
        estimate = float((task.get("workload") or {}).get("estimate_hours") or 0)
        if confidence == "low" and estimate > 4:
            _fail(failures, "TASK_LOW_CONFIDENCE",
                  "low-confidence estimate over 4h must be split", entity=task_id)
    # service_order must be unique inside one service; otherwise the FIFO head
    # is ambiguous and two tasks can run concurrently.
    seen_order: dict[tuple[str, Any], str] = {}
    for task in tasks:
        key = (str(task.get("service_id")), task.get("service_order"))
        if key in seen_order:
            _fail(failures, "SERVICE_ORDER_DUPLICATE",
                  f"service_order {key[1]} duplicated with {seen_order[key]}",
                  entity=str(task.get("id")))
        seen_order[key] = str(task.get("id"))
    # cycle
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in done:
            return
        if task_id in visiting:
            _fail(failures, "TASK_CYCLE", "dependency cycle", entity=task_id)
            return
        visiting.add(task_id)
        for dep in _normalise_deps(by_id[task_id]):
            if dep in by_id:
                visit(dep)
        visiting.discard(task_id)
        done.add(task_id)

    for task_id in by_id:
        visit(task_id)


def _evidence_exists(root: Path, value: Any) -> bool:
    if not value:
        return True
    return (root / str(value)).is_file()


def _gate_quality(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    task_id = _text(ctx.get("task_id"))
    tasks = {str(task.get("id")): task for task in _load_tasks(root, requirement_id)}
    task = tasks.get(task_id)
    if task is None:
        _fail(failures, "TASK_NOT_FOUND", f"task not found: {task_id}", entity=task_id)
        return
    if task.get("status") not in {"review", "done"}:
        _fail(failures, "TASK_NOT_REVIEWED",
              f"task status is {task.get('status')}, expected review/done", entity=task_id)
    if not _as_list(task.get("commits")):
        _fail(failures, "TASK_NO_COMMIT", "task has no commit", entity=task_id)
    if (task.get("workload") or {}).get("actual_hours") is None:
        _fail(failures, "TASK_NO_ACTUAL", "task has no actual_hours", entity=task_id)
    instance_id = _text(ctx.get("instance_id"))
    summary_path = root / "knowledge" / "pipeline" / "runs" / instance_id / "review" / "summary.yaml"
    summary = _read_yaml(summary_path)
    if not isinstance(summary, dict):
        _fail(failures, "REVIEW_MISSING", "review summary is missing", entity=task_id,
              evidence=str(summary_path.relative_to(root)))
    else:
        for key in ("p0", "p1", "p2"):
            if int(summary.get(key) or 0) > 0:
                _fail(failures, "REVIEW_" + key.upper(),
                      f"{key} findings remain: {summary.get(key)}", entity=task_id,
                      evidence=str(summary_path.relative_to(root)))


def _gate_trace(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    task_id = _text(ctx.get("task_id"))
    tasks = {str(task.get("id")): task for task in _load_tasks(root, requirement_id)}
    task = tasks.get(task_id)
    if task is None:
        _fail(failures, "TASK_NOT_FOUND", f"task not found: {task_id}", entity=task_id)
        return
    cases = {str(case.get("id")): case for case in _load_cases(root, requirement_id)}
    bindings = task.get("test_bindings") or {}
    if not isinstance(bindings, dict):
        _fail(failures, "TASK_BINDINGS_INVALID", "test_bindings must be a mapping", entity=task_id)
        bindings = {}
    bound = [str(item) for group in ("ut", "api", "ui") for item in _as_list(bindings.get(group))]
    if not bound:
        _fail(failures, "TASK_NO_TESTS", "task has no test bindings", entity=task_id)
    for case_id in bound:
        case = cases.get(case_id)
        if case is None:
            _fail(failures, "CASE_NOT_FOUND", f"bound case not found: {case_id}", entity=task_id)
            continue
        if case.get("requirement_id") != requirement_id:
            _fail(failures, "CASE_REQUIREMENT_MISMATCH",
                  f"{case_id} belongs to {case.get('requirement_id')}", entity=task_id)
        if (case.get("last_run") or {}).get("result") in {"fail", "not_run", None}:
            _fail(failures, "CASE_NOT_PASSING",
                  f"{case_id} result is {(case.get('last_run') or {}).get('result')}",
                  entity=task_id)
    allowed = [str(item) for item in _as_list(task.get("allowed_paths"))]
    changed = [str(item) for item in _as_list(task.get("changed_files"))]
    if allowed and changed:
        for path in changed:
            if not any(path == prefix or path.startswith(prefix.rstrip("/") + "/") for prefix in allowed):
                _fail(failures, "CHANGED_FILE_OUTSIDE_SCOPE",
                      f"{path} is outside allowed_paths", entity=task_id)
    requirement = _load_requirement(root, requirement_id)
    acs = _requirement_acs(requirement, root, requirement_id)
    max_age, require_revision, require_commit = _freshness_policy(root)
    integration_commit = _text(ctx.get("integration_commit"))
    for case_id in bound:
        case = cases.get(case_id)
        if case is None:
            continue
        fresh, reason = _case_is_fresh(
            root, case, acs, max_age, require_ac_revision=require_revision,
            require_commit=require_commit, integration_commit=integration_commit,
        )
        if not fresh:
            _fail(failures, "CASE_NOT_FRESH", f"{case_id}: {reason}", entity=task_id)
    instance_id = _text(ctx.get("instance_id"))
    if instance_id and instance_id not in _as_list(task.get("instance_ids")):
        _fail(failures, "TASK_INSTANCE_MISSING",
              f"task does not record instance {instance_id}", entity=task_id)


def _freshness_policy(root: Path) -> tuple[int, bool, bool]:
    data = _read_yaml(root / "pipeline" / "policy.yaml", {}) or {}
    cfg = data.get("freshness") if isinstance(data, dict) else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    return (
        int(cfg.get("case_result_max_age_days") or 7),
        bool(cfg.get("require_ac_revision_match", True)),
        bool(cfg.get("require_commit_match", True)),
    )


def _case_is_fresh(root: Path, case: dict[str, Any], acs: dict[str, dict[str, Any]],
                   max_age_days: int = 7, *,
                   require_ac_revision: bool = True,
                   require_commit: bool = False,
                   integration_commit: str | None = None) -> tuple[bool, str]:
    last = case.get("last_run") or {}
    result = last.get("result")
    if result not in PASS_RESULTS:
        return False, f"result={result or 'not_run'}"
    at = _parse_time(last.get("at"))
    if at is None:
        return False, "no last_run.at"
    age = (datetime.now(timezone.utc) - at).total_seconds() / 86400
    if age > max_age_days:
        return False, f"stale by {age:.1f}d"
    evidence = last.get("evidence")
    if evidence and not _evidence_exists(root, evidence):
        return False, f"evidence missing: {evidence}"
    expectations: dict[str, int] = {}
    if isinstance(last.get("ac_revisions"), dict):
        expectations = {str(k): int(v) for k, v in last["ac_revisions"].items()}
    elif last.get("ac_revision") is not None:
        for ac_id in _as_list(case.get("ac_ids")):
            expectations[str(ac_id)] = int(last["ac_revision"])
    if require_ac_revision and not expectations:
        changed = [ac_id for ac_id, info in acs.items() if int(info.get("revision") or 1) > 1]
        if changed:
            return False, f"no ac_revision recorded for changed AC: {', '.join(changed[:5])}"
    for ac_id, revision in expectations.items():
        current = acs.get(ac_id)
        if current and int(current.get("revision") or 1) != revision:
            return False, f"AC {ac_id} revision {revision} != {current.get('revision')}"
    if require_commit and integration_commit and last.get("commit"):
        if str(last.get("commit")) != str(integration_commit):
            return False, f"commit {last.get('commit')} != integration {integration_commit}"
    return True, ""


def _gate_coverage(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    acs, uncovered = _coverage(root, requirement_id)
    if uncovered:
        _fail(failures, "AC_UNCOVERED",
              f"{len(uncovered)} AC(s) have no active case: {', '.join(uncovered[:8])}",
              entity=requirement_id)


def _gate_failures(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    cases = _load_cases(root, requirement_id)
    issues = _load_issues(root, requirement_id)
    changes = [
        _load_change(root, path.stem)
        for path in sorted((root / "knowledge" / "changes").glob("*.yaml"))
    ] if (root / "knowledge" / "changes").is_dir() else []
    issue_cases = {
        str((issue.get("detected_by") or {}).get("case_id"))
        for issue in issues if (issue.get("detected_by") or {}).get("case_id")
    }
    issue_cases.update(
        case_id for issue in issues for case_id in _as_list(issue.get("guards"))
    )
    change_cases = {
        case_id for change in changes for case_id in _as_list((change.get("affected") or {}).get("cases"))
    }
    for case in cases:
        if not _case_is_active(case):
            continue
        if (case.get("last_run") or {}).get("result") != "fail":
            continue
        case_id = str(case.get("id"))
        trace = case.get("trace") or {}
        if case_id not in issue_cases and case_id not in change_cases and not _as_list(trace.get("issue_ids")):
            _fail(failures, "FAILURE_UNCLASSIFIED",
                  f"failing case {case_id} has no issue/change", entity=case_id)


def _gate_freshness(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_id, _ = _load_requirement_context(root, ctx)
    requirement = _load_requirement(root, requirement_id)
    acs = _requirement_acs(requirement, root, requirement_id)
    max_age, require_revision, require_commit = _freshness_policy(root)
    integration_commit = _text(ctx.get("integration_commit"))
    for case in _load_cases(root, requirement_id):
        if not _case_is_active(case):
            continue
        ok, reason = _case_is_fresh(
            root, case, acs, max_age, require_ac_revision=require_revision,
            require_commit=require_commit, integration_commit=integration_commit,
        )
        if not ok:
            _fail(failures, "CASE_NOT_FRESH",
                  f"{case.get('id')}: {reason}", entity=str(case.get("id")),
                  evidence=(case.get("last_run") or {}).get("evidence"))


def _gate_detected(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    issue_id = _text(ctx.get("issue_id"))
    issues = {str(issue.get("id")): issue for issue in _load_issues(root)}
    issue = issues.get(issue_id)
    if issue is None:
        _fail(failures, "ISSUE_NOT_FOUND", f"issue not found: {issue_id}", entity=issue_id)
        return
    case_id = _text((issue.get("detected_by") or {}).get("case_id"))
    if not case_id:
        _fail(failures, "NO_DETECTED_CASE", "issue has no detected case", entity=issue_id)
        return
    cases = {str(case.get("id")): case for case in _load_cases(root)}
    case = cases.get(case_id)
    if case is None:
        _fail(failures, "DETECTED_CASE_NOT_FOUND", f"case not found: {case_id}", entity=issue_id)
        return
    last = case.get("last_run") or {}
    if last.get("result") != "pass":
        _fail(failures, "DETECTED_CASE_FAILING",
              f"detected case {case_id} result is {last.get('result')}", entity=issue_id,
              evidence=last.get("evidence"))


def _gate_guard(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    issue_id = _text(ctx.get("issue_id"))
    issues = {str(issue.get("id")): issue for issue in _load_issues(root)}
    issue = issues.get(issue_id)
    if issue is None:
        _fail(failures, "ISSUE_NOT_FOUND", f"issue not found: {issue_id}", entity=issue_id)
        return
    cases = {str(case.get("id")): case for case in _load_cases(root)}
    guards = [str(item) for item in _as_list(issue.get("guards"))]
    if not guards:
        _fail(failures, "NO_GUARD", "issue has no guard case", entity=issue_id)
    for case_id in guards:
        case = cases.get(case_id)
        if case is None:
            _fail(failures, "GUARD_NOT_FOUND", f"guard case not found: {case_id}", entity=issue_id)
            continue
        if case.get("requirement_id") != issue.get("requirement_id"):
            _fail(failures, "GUARD_REQUIREMENT_MISMATCH",
                  f"{case_id} belongs to {case.get('requirement_id')}", entity=issue_id)
        if _case_status(case) != "active":
            _fail(failures, "GUARD_NOT_ACTIVE", f"{case_id} status is {_case_status(case)}",
                  entity=issue_id)
    proof = issue.get("guard_proof") or {}
    for key in ("fails_before", "passes_after"):
        value = proof.get(key)
        if not value:
            _fail(failures, "GUARD_PROOF_MISSING", f"guard_proof.{key} is missing", entity=issue_id)
        elif not _evidence_exists(root, value):
            _fail(failures, "GUARD_PROOF_MISSING", f"guard_proof.{key} file is missing",
                  entity=issue_id, evidence=str(value))


def _gate_closure(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    issue_id = _text(ctx.get("issue_id"))
    issues = {str(issue.get("id")): issue for issue in _load_issues(root)}
    issue = issues.get(issue_id)
    if issue is None:
        _fail(failures, "ISSUE_NOT_FOUND", f"issue not found: {issue_id}", entity=issue_id)
        return
    if issue.get("status") != "closed":
        _fail(failures, "ISSUE_NOT_CLOSED",
              f"issue status is {issue.get('status')}, expected closed", entity=issue_id)
    fix = issue.get("fix") or {}
    if not fix.get("commit"):
        _fail(failures, "ISSUE_NO_FIX", "issue has no fix commit", entity=issue_id)
    if not issue.get("knowledge_entry"):
        _fail(failures, "ISSUE_NO_KNOWLEDGE", "issue has no knowledge entry", entity=issue_id)
    if not _as_list(issue.get("guards")):
        _fail(failures, "ISSUE_NO_GUARD", "issue has no guard case", entity=issue_id)
    regression = root / "knowledge" / "issues" / issue_id / "evidence" / "regression.yaml"
    data = _read_yaml(regression)
    if not isinstance(data, dict):
        _fail(failures, "REGRESSION_MISSING", "regression evidence is missing",
              entity=issue_id, evidence=str(regression.relative_to(root)))
    elif data.get("passed") is False or int(data.get("failed") or 0) > 0:
        _fail(failures, "REGRESSION_FAILED", "regression has failing cases",
              entity=issue_id, evidence=str(regression.relative_to(root)))


def _open_issue_blocking(issue: dict[str, Any]) -> bool:
    status = issue.get("status")
    if status in CLOSED_ISSUE_STATUSES:
        return False
    if status == "deferred" and (issue.get("approval") or {}).get("by"):
        return False
    return str(issue.get("severity") or "P2") in {"P0", "P1", "P2"}


def _gate_readiness(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    requirement_ids = [str(item) for item in _as_list(ctx.get("requirement_ids"))]
    if not requirement_ids:
        requirement_ids = [_text(ctx.get("requirement_id"))]
    if not any(requirement_ids):
        _fail(failures, "NO_REQUIREMENT", "context has no requirement")
        return
    for requirement_id in requirement_ids:
        if not requirement_id:
            continue
        requirement = _load_requirement(root, requirement_id)
        tasks = _load_tasks(root, requirement_id)
        if not tasks:
            _fail(failures, "NO_TASKS", f"{requirement_id}: no tasks", entity=requirement_id)
        by_id = {str(task.get("id")): task for task in tasks}
        unfinished = [str(task.get("id")) for task in tasks if not _task_complete(task, by_id)]
        if unfinished:
            _fail(failures, "TASKS_UNFINISHED",
                  f"{requirement_id}: {len(unfinished)} task(s) not done", entity=requirement_id)
        for issue in _load_issues(root, requirement_id):
            if _open_issue_blocking(issue):
                _fail(failures, "OPEN_ISSUE",
                      f"{issue.get('id')} is {issue.get('status')} ({issue.get('severity')})",
                      entity=str(issue.get("id")))
        acs = _requirement_acs(requirement, root, requirement_id)
        max_age, require_revision, require_commit = _freshness_policy(root)
        integration_commit = _text(ctx.get("integration_commit"))
        for case in _load_cases(root, requirement_id):
            if not _case_is_active(case):
                continue
            ok, reason = _case_is_fresh(
                root, case, acs, max_age, require_ac_revision=require_revision,
                require_commit=require_commit, integration_commit=integration_commit,
            )
            if not ok:
                _fail(failures, "CASE_NOT_FRESH", f"{case.get('id')}: {reason}",
                      entity=str(case.get("id")))
        if requirement.get("change_open"):
            _fail(failures, "CHANGE_OPEN", "requirement has an open change", entity=requirement_id)
        if requirement.get("status") != "release_ready":
            _fail(failures, "REQUIREMENT_NOT_READY",
                  f"requirement status is {requirement.get('status')}", entity=requirement_id)
        changes = [
            _load_change(root, path.stem)
            for path in sorted((root / "knowledge" / "changes").glob("*.yaml"))
        ] if (root / "knowledge" / "changes").is_dir() else []
        for change in changes:
            if change.get("requirement_id") != requirement_id:
                continue
            if change.get("status") in {"rejected", "superseded", "cancelled", "withdrawn"}:
                continue
            if change.get("status") != "verified":
                _fail(failures, "CHANGE_NOT_VERIFIED",
                      f"{change.get('id')} status is {change.get('status')}",
                      entity=str(change.get("id")))
        _, uncovered = _coverage(root, requirement_id)
        if uncovered:
            _fail(failures, "AC_UNCOVERED",
                  f"{requirement_id}: AC(s) without active case: {', '.join(uncovered[:8])}",
                  entity=requirement_id)


def _gate_approval(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    release = _load_release(root, _text(ctx.get("release_id")))
    approval = release.get("approval") or {}
    if not approval.get("by"):
        _fail(failures, "RELEASE_NOT_APPROVED", "release has no approval.by",
              entity=str(release.get("id")))
    if not release.get("version"):
        _fail(failures, "RELEASE_NO_VERSION", "release has no version", entity=str(release.get("id")))


def _gate_artifacts(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    release = _load_release(root, _text(ctx.get("release_id")))
    artifacts = release.get("artifacts") or {}
    if not artifacts.get("tag") and not _as_list(artifacts.get("repositories")):
        _fail(failures, "RELEASE_NO_TAG", "release has no tag/repositories",
              entity=str(release.get("id")))
    rollback = release.get("rollback") or {}
    if not rollback.get("plan"):
        _fail(failures, "RELEASE_NO_ROLLBACK", "release has no rollback plan",
              entity=str(release.get("id")))
    if not release.get("version"):
        _fail(failures, "RELEASE_NO_VERSION", "release has no version", entity=str(release.get("id")))


def _gate_change_closure(root: Path, ctx: dict[str, Any], failures: list[dict[str, Any]]) -> None:
    change_id = _text(ctx.get("change_id"))
    change = _load_change(root, change_id)
    if change.get("status") != "verified":
        _fail(failures, "CHANGE_NOT_VERIFIED",
              f"change status is {change.get('status')}, expected verified", entity=change_id)
    if not change.get("verified_at"):
        _fail(failures, "CHANGE_NO_VERIFIED_AT", "change has no verified_at", entity=change_id)
    for disposition in _as_list(change.get("dispositions")):
        if not isinstance(disposition, dict):
            continue
        if disposition.get("status") != "done":
            _fail(failures, "CHANGE_DISPOSITION_PENDING",
                  f"{disposition.get('entity_type')} {disposition.get('entity_id')} "
                  f"is {disposition.get('status')}", entity=change_id)
    requirement = None
    requirement_id = _text(change.get("requirement_id"))
    if requirement_id:
        requirement = _load_requirement(root, requirement_id)
        if requirement.get("change_open"):
            _fail(failures, "CHANGE_STILL_OPEN", "requirement.change_open is true",
                  entity=requirement_id)
        after = change.get("revision_after")
        if after is not None and int(requirement.get("revision") or 1) < int(after):
            _fail(failures, "REVISION_NOT_APPLIED",
                  f"requirement revision {requirement.get('revision')} < {after}",
                  entity=requirement_id)


GATE_HANDLERS = {
    "G1": {"design": _gate_design, "tasks": _gate_tasks},
    "G2": {"quality": _gate_quality, "trace": _gate_trace},
    "G3": {"coverage": _gate_coverage, "failures": _gate_failures, "freshness": _gate_freshness},
    "G4": {"detected": _gate_detected, "guard": _gate_guard, "closure": _gate_closure},
    "G5": {"readiness": _gate_readiness, "approval": _gate_approval, "artifacts": _gate_artifacts},
    "CHANGE": {"closure": _gate_change_closure},
}


def cmd_gate(root: Path, gate: str, only: str | None, context_path: Path,
             as_json: bool) -> int:
    if gate not in GATE_HANDLERS:
        raise PipelineError(f"unknown gate: {gate}")
    classes = GATE_CLASSES[gate]
    if only and only not in classes:
        raise PipelineError(f"unknown class for {gate}: {only}")
    context = _load_context(context_path)
    selected = [only] if only else sorted(classes)
    failures: list[dict[str, Any]] = []
    for name in selected:
        try:
            GATE_HANDLERS[gate][name](root, context, failures)
        except PipelineError as exc:
            _fail(failures, "ENTITY_ERROR", str(exc))
    instance_id = _text(context.get("instance_id")) or "unknown"
    # One file per check class. A later --only PASS must never overwrite an
    # earlier --only FAIL; the full-gate invocation writes the aggregate file.
    if only:
        gate_file = root / "knowledge" / "pipeline" / "runs" / f"{instance_id}.{gate}.{only}.gate.yaml"
    else:
        gate_file = root / "knowledge" / "pipeline" / "runs" / f"{instance_id}.gate.yaml"
    _write_yaml(gate_file, {
        "schema_version": SCHEMA_VERSION,
        "gate": gate,
        "status": "PASS" if not failures else "FAIL",
        "checked_at": _now(),
        "instance_id": instance_id,
        "classes": selected,
        "failures": failures,
    })
    payload = _payload(
        not failures,
        command="gate",
        gate=gate,
        only=only,
        instance_id=instance_id,
        classes=selected,
        failures=failures,
        gate_file=str(gate_file.relative_to(root)),
    )
    _print_payload(payload, as_json)
    return 0 if not failures else 1


# --------------------------------------------------------------------------- #
# apply-change
# --------------------------------------------------------------------------- #


def _next_task_id(existing: list[dict[str, Any]], requirement_id: str) -> str:
    prefix = f"TASK-{requirement_id}-"
    used: set[int] = set()
    for task in existing:
        task_id = str(task.get("id"))
        if task_id.startswith(prefix):
            try:
                used.add(int(task_id.rsplit("-", 1)[1]))
            except ValueError:
                pass
    number = 1
    while number in used:
        number += 1
    return f"{prefix}{number:03d}"


def _find_successor(tasks: list[dict[str, Any]], old_id: str) -> dict[str, Any] | None:
    for task in tasks:
        if (task.get("links") or {}).get("supersedes") == old_id:
            return task
    return None


def _successor_task(task: dict[str, Any], new_id: str, change_id: str) -> dict[str, Any]:
    clone = {
        key: value for key, value in task.items()
        if not key.startswith("_")
    }
    clone.update({
        "id": new_id,
        "revision": int(task.get("revision") or 1) + 1,
        "status": "proposed",
        "validity": "valid",
        "change_id": change_id,
        "commits": [],
        "instance_ids": [],
        "created_at": _now(),
        "updated_at": _now(),
        "pause_reason": None,
        "blocked_reason": None,
        "links": {
            "supersedes": task.get("id"),
            "superseded_by": None,
            "abort_reason": None,
        },
    })
    return clone


def _apply_task_disposition(root: Path, change: dict[str, Any],
                            disposition: dict[str, Any],
                            tasks: list[dict[str, Any]]) -> str | None:
    task_id = str(disposition.get("entity_id"))
    action = str(disposition.get("action"))
    task = next((item for item in tasks if item.get("id") == task_id), None)
    if task is None:
        raise PipelineError(f"task not found: {task_id}")
    change_id = str(change.get("id"))
    if task.get("change_id") == change_id and action != "supersede":
        return None
    if task.get("change_id") == change_id and action == "supersede":
        existing = _find_successor(tasks, task_id)
        if existing is not None:
            disposition["successor_id"] = str(existing.get("id"))
            return str(existing.get("id"))
    if action == "freeze":
        # Freeze is a disposition, not a task mutation: done tasks stay done and
        # untouched. The CHG record is the audit trail.
        return None
    elif action == "pause":
        task["status"] = "paused"
        task["pause_reason"] = disposition.get("reason") or f"change {change_id}"
    elif action == "invalidate":
        task["validity"] = "invalidated"
        task["status"] = "paused"
        task["pause_reason"] = disposition.get("reason") or f"change {change_id}"
    elif action == "refresh":
        task["revision"] = int(task.get("revision") or 1) + 1
        task["validity"] = "valid"
        if task.get("status") in {"proposed", "ready", "paused", "failed"}:
            task["status"] = "ready"
        task["change_id"] = change_id
    elif action == "supersede":
        successor_id = disposition.get("successor_id")
        if successor_id and str(successor_id) == task_id:
            raise PipelineError(f"successor_id must differ from {task_id}")
        if not successor_id:
            existing = _find_successor(tasks, task_id)
            if existing is not None:
                successor_id = str(existing.get("id"))
            else:
                successor_id = _next_task_id(
                    tasks,
                    str(task.get("requirement_id") or change.get("requirement_id")),
                )
            disposition["successor_id"] = successor_id
        existing = next((item for item in tasks if item.get("id") == successor_id), None)
        if existing is not None and existing.get("requirement_id") != task.get("requirement_id"):
            raise PipelineError(f"successor {successor_id} belongs to another requirement")
        if existing is not None:
            successor = existing
            if successor.get("status") not in DONE_TASK_STATUSES:
                successor["status"] = "proposed"
                successor["validity"] = "valid"
            successor["change_id"] = change_id
            successor.setdefault("links", {})["supersedes"] = task_id
        else:
            successor = _successor_task(task, str(successor_id), change_id)
            tasks.append(successor)
        task["status"] = "superseded"
        task["validity"] = "invalidated"
        task.setdefault("links", {})["superseded_by"] = successor_id
        task["change_id"] = change_id
        # Keep the dependency graph closed: downstream tasks now depend on the
        # successor instead of the superseded task.
        for other in tasks:
            if other is task or other is successor:
                continue
            raw_deps = _as_list(other.get("depends_on"))
            rewired: list[Any] = []
            changed = False
            for raw in raw_deps:
                if isinstance(raw, dict):
                    if raw.get("task_id") == task_id:
                        new_dep = dict(raw)
                        new_dep["task_id"] = successor_id
                        rewired.append(new_dep)
                        changed = True
                    else:
                        rewired.append(raw)
                elif raw == task_id:
                    rewired.append(successor_id)
                    changed = True
                else:
                    rewired.append(raw)
            if changed:
                other["depends_on"] = rewired
                other["updated_at"] = _now()
                if other.get("_path"):
                    _write_yaml(other["_path"], {
                        key: value for key, value in other.items() if not key.startswith("_")
                    })
        if task.get("_path"):
            _write_yaml(task["_path"], {
                key: value for key, value in task.items() if not key.startswith("_")
            })
        _write_yaml(root / "knowledge" / "tasks" / f"{successor_id}.yaml", {
            key: value for key, value in successor.items() if not key.startswith("_")
        })
        disposition["successor_id"] = successor_id
        return str(successor_id)
    elif action == "cancel":
        task["status"] = "cancelled"
    elif action == "noop":
        return None
    else:
        raise PipelineError(f"unsupported task action: {action}")
    task["change_id"] = change_id
    task["updated_at"] = _now()
    if task.get("_path"):
        _write_yaml(task["_path"], {
            key: value for key, value in task.items() if not key.startswith("_")
        })
    return None


def _apply_case_disposition(root: Path, change: dict[str, Any],
                            disposition: dict[str, Any]) -> None:
    case_id = str(disposition.get("entity_id"))
    action = str(disposition.get("action"))
    for case, path, document in _case_files(root):
        if case.get("id") != case_id:
            continue
        change_id = str(change.get("id"))
        if action == "noop":
            return
        if (case.get("trace") or {}).get("change_id") == change_id:
            return
        if action == "refresh":
            case["revision"] = int(case.get("revision") or 1) + 1
            case["status"] = "stale"
        elif action == "retire":
            case["status"] = "retired"
            case["retired_reason"] = disposition.get("reason") or f"change {change_id}"
        elif action in {"invalidate", "supersede"}:
            case["status"] = "stale"
        elif action == "noop":
            pass
        else:
            raise PipelineError(f"unsupported case action: {action}")
        case["trace"] = dict(case.get("trace") or {})
        case["trace"]["change_id"] = change_id
        case["updated_at"] = _now()
        if path.name == "e2e-cases.yaml":
            _write_yaml(path, document)
        else:
            _write_yaml(path, case)
        return
    raise PipelineError(f"case not found: {case_id}")



def _append_change_log(root: Path, requirement_id: str, change: dict[str, Any],
                       before: int, after: int) -> None:
    """Append a human-readable change entry; never rewrite the AC prose."""
    path = root / "knowledge" / "requirements" / requirement_id / "requirement.md"
    if not path.is_file():
        return
    change_id = str(change.get("id"))
    text = path.read_text(encoding="utf-8", errors="replace")
    if change_id in text:
        return
    affected = change.get("affected") or {}
    acs = ", ".join(str(item) for item in _as_list(affected.get("acs"))) or "-"
    entry = [
        f"- {change_id} ({change.get('updated_at') or _now()}): "
        f"revision {before} -> {after}; affected AC: {acs}",
        f"  - {change.get('summary') or change.get('type') or 'change'}",
    ]
    block = ["", *entry] if "## Change Log" in text else ["", "## Change Log", "", *entry]
    _atomic_write(path, text.rstrip() + "\n" + "\n".join(block).rstrip() + "\n")



def _validate_change_dispositions(root: Path, change: dict[str, Any]) -> None:
    """Fail before writing anything when a disposition references nothing."""
    requirement_id = str(change.get("requirement_id"))
    tasks = {str(item.get("id")) for item in _load_tasks(root)}
    cases = {str(item.get("id")) for item in _load_cases(root)}
    issues = {str(item.get("id")) for item in _load_issues(root)}
    task_actions = {"freeze", "pause", "invalidate", "refresh", "supersede", "cancel", "noop"}
    case_actions = {"refresh", "retire", "invalidate", "supersede", "noop"}
    for disposition in _as_list(change.get("dispositions")):
        if not isinstance(disposition, dict) or disposition.get("status") == "done":
            continue
        entity_type = str(disposition.get("entity_type"))
        entity_id = str(disposition.get("entity_id"))
        action = str(disposition.get("action"))
        if entity_type == "task":
            if action not in task_actions:
                raise PipelineError(f"unsupported task action: {action}")
            if entity_id not in tasks:
                raise PipelineError(f"task not found: {entity_id}")
        elif entity_type == "case":
            if action not in case_actions:
                raise PipelineError(f"unsupported case action: {action}")
            if entity_id not in cases:
                raise PipelineError(f"case not found: {entity_id}")
        elif entity_type == "issue":
            if entity_id not in issues:
                raise PipelineError(f"issue not found: {entity_id}")
        elif entity_type in {"design", "requirement", "run"}:
            continue
        else:
            raise PipelineError(f"unsupported entity_type: {entity_type}")
    covered = {
        (str(item.get("entity_type")), str(item.get("entity_id")))
        for item in _as_list(change.get("dispositions"))
        if isinstance(item, dict)
    }
    affected = change.get("affected") or {}
    for key, entity_type in (("tasks", "task"), ("cases", "case"), ("issues", "issue")):
        for entity_id in _as_list(affected.get(key)):
            if (entity_type, str(entity_id)) not in covered:
                raise PipelineError(
                    f"affected {entity_type} {entity_id} has no disposition"
                )


def _apply_change_plan(root: Path, change: dict[str, Any], instance_id: str,
                       dry_run: bool) -> dict[str, Any]:
    change_id = str(change.get("id"))
    if change.get("status") not in {"approved", "applied", "applying"}:
        raise PipelineError(
            f"change {change_id} status is {change.get('status')}; approve it before applying"
        )
    if change.get("status") in {"approved", "applying"}:
        approvals = [
            item for item in _as_list(change.get("approvals"))
            if isinstance(item, dict) and item.get("decision") == "approved"
        ]
        if not approvals:
            raise PipelineError(f"change {change_id} has no approved approval record")
    requirement_id = str(change.get("requirement_id"))
    requirement = _load_requirement(root, requirement_id)
    _validate_change_dispositions(root, change)
    before = int(requirement.get("revision") or 1)
    after = int(change.get("revision_after") or before + 1)
    if after < before:
        raise PipelineError(f"change revision_after {after} < requirement revision {before}")
    tasks = _load_tasks(root, requirement_id)
    changes: list[str] = []
    if not dry_run and change.get("status") != "applied":
        change["status"] = "applying"
        _write_yaml(_change_path(root, change_id), {
            key: value for key, value in change.items() if not key.startswith("_")
        })
    if after > before:
        requirement["revision"] = after
        changes.append(f"requirement revision {before} -> {after}")
    requirement["change_open"] = True
    change_ids = [str(item) for item in _as_list(requirement.get("change_ids"))]
    if change_id not in change_ids:
        change_ids.append(change_id)
    requirement["change_ids"] = change_ids
    affected = change.get("affected") or {}
    affected_acs = {str(item) for item in _as_list(affected.get("acs"))}
    for ac in _as_list(requirement.get("acs")):
        if not isinstance(ac, dict) or str(ac.get("id")) not in affected_acs:
            continue
        if ac.get("changed_in") == change_id:
            continue
        ac["revision"] = int(ac.get("revision") or 1) + 1
        ac["changed_in"] = change_id
    existing_acs = {str(ac.get("id")) for ac in _as_list(requirement.get("acs")) if isinstance(ac, dict)}
    for raw in _as_list(change.get("new_acs")):
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        if str(raw["id"]) in existing_acs:
            continue
        new_ac = {
            "id": str(raw["id"]),
            "text": str(raw.get("text") or ""),
            "priority": str(raw.get("priority") or "P1"),
            "layers": list(raw.get("layers") or ["L1_UT"]),
            "status": "active",
            "revision": 1,
            "changed_in": change_id,
        }
        requirement.setdefault("acs", []).append(new_ac)
        existing_acs.add(new_ac["id"])
    for ac_id in _as_list(change.get("retired_acs")):
        for ac in _as_list(requirement.get("acs")):
            if isinstance(ac, dict) and str(ac.get("id")) == str(ac_id):
                ac["status"] = "retired"
                ac["revision"] = int(ac.get("revision") or 1) + 1
                ac["changed_in"] = change_id
    requirement["updated_at"] = _now()

    for index, disposition in enumerate(_as_list(change.get("dispositions"))):
        if not isinstance(disposition, dict):
            continue
        disposition.setdefault("sequence", index)
        if disposition.get("status") == "done":
            continue
        entity_type = str(disposition.get("entity_type"))
        action = str(disposition.get("action"))
        entity_id = str(disposition.get("entity_id"))
        if dry_run:
            changes.append(f"{entity_type}:{entity_id} -> {action}")
            continue
        if entity_type == "task":
            successor = _apply_task_disposition(root, change, disposition, tasks)
            changes.append(f"task {entity_id} -> {action}" + (f" ({successor})" if successor else ""))
        elif entity_type == "case":
            _apply_case_disposition(root, change, disposition)
            changes.append(f"case {entity_id} -> {action}")
        elif entity_type == "issue":
            issues = {str(item.get("id")): item for item in _load_issues(root)}
            issue = issues.get(entity_id)
            if issue is None:
                raise PipelineError(f"issue not found: {entity_id}")
            issue.setdefault("links", {})["change_id"] = change_id
            issue["updated_at"] = _now()
            _write_yaml(issue["_path"], {key: value for key, value in issue.items() if not key.startswith("_")})
            changes.append(f"issue {entity_id} -> linked")
        elif entity_type == "design":
            changes.append(f"design {entity_id} -> {action} (document updated by T1)")
        elif entity_type == "requirement":
            changes.append(f"requirement {entity_id} -> {action}")
        elif entity_type == "run":
            changes.append(f"run {entity_id} -> {action}")
        else:
            raise PipelineError(f"unsupported entity_type: {entity_type}")
        disposition["status"] = "done"
        disposition["applied_at"] = _now()
        if not dry_run:
            _write_yaml(_change_path(root, change_id), {
                key: value for key, value in change.items() if not key.startswith("_")
            })

    if not dry_run:
        for task in tasks:
            if task.get("_path") and task["_path"].is_file():
                current = _read_yaml(task["_path"])
                if isinstance(current, dict):
                    merged = {key: value for key, value in task.items() if not key.startswith("_")}
                    if current != merged:
                        _write_yaml(task["_path"], merged)
        task_ids = [str(item) for item in _as_list(requirement.get("task_ids"))]
        for task in tasks:
            if task.get("change_id") != change_id:
                continue
            task_id = str(task.get("id"))
            if task_id not in task_ids:
                task_ids.append(task_id)
        requirement["task_ids"] = task_ids
        _write_yaml(_requirement_path(root, requirement_id), requirement)
        _append_change_log(root, requirement_id, change, before, after)
        change["status"] = "applied"
        change["applied_at"] = _now()
        change["revision_after"] = after
        change["dispositions"] = [
            item for item in _as_list(change.get("dispositions"))
        ]
        applied = [str(item) for item in _as_list(change.get("applied_instances"))]
        if instance_id and instance_id not in applied:
            applied.append(instance_id)
        change["applied_instances"] = applied
        change["updated_at"] = _now()
        _write_yaml(_change_path(root, change_id), {
            key: value for key, value in change.items() if not key.startswith("_")
        })
        _rebuild_task_index(root)
    return {
        "change_id": change_id,
        "requirement_id": requirement_id,
        "revision_before": before,
        "revision_after": after,
        "dry_run": dry_run,
        "changes": changes,
        "dispositions": len(_as_list(change.get("dispositions"))),
    }



def cmd_verify_change(root: Path, change_id: str, instance_id: str,
                      dry_run: bool, as_json: bool) -> int:
    change = _load_change(root, change_id)
    if change.get("status") == "verified":
        _print_payload(_payload(True, command="verify-change", change_id=change_id,
                                detail="already verified", dry_run=dry_run), as_json)
        return 0
    if change.get("status") not in {"applied", "applying"}:
        raise PipelineError(
            f"change {change_id} status is {change.get('status')}; apply it before verifying"
        )
    pending = [
        item for item in _as_list(change.get("dispositions"))
        if isinstance(item, dict) and item.get("status") != "done"
    ]
    if pending:
        raise PipelineError(f"change {change_id} still has {len(pending)} pending disposition(s)")
    requirement_id = _text(change.get("requirement_id"))
    requirement = _load_requirement(root, requirement_id) if requirement_id else None
    after = change.get("revision_after")
    if requirement is not None and after is not None \
            and int(requirement.get("revision") or 1) < int(after):
        raise PipelineError(
            f"requirement revision {requirement.get('revision')} < {after}"
        )
    from .rerun import missing_reruns

    missing = missing_reruns(root, change)
    if missing:
        stages = ", ".join(
            f"{item.get('stage')}"
            + (f":{item.get('task_id')}" if item.get("task_id") else "")
            + (f":{item.get('issue_id')}" if item.get("issue_id") else "")
            for item in missing
        )
        raise PipelineError(
            f"change {change_id} requires fresh reruns before verification: {stages}"
        )
    if not dry_run:
        change["status"] = "verified"
        change["verified_at"] = _now()
        applied = [str(item) for item in _as_list(change.get("applied_instances"))]
        if instance_id and instance_id not in applied:
            applied.append(instance_id)
        change["applied_instances"] = applied
        change["updated_at"] = _now()
        _write_yaml(_change_path(root, change_id), {
            key: value for key, value in change.items() if not key.startswith("_")
        })
        if requirement is not None:
            requirement["change_open"] = False
            requirement["updated_at"] = _now()
            _write_yaml(_requirement_path(root, requirement_id), requirement)
    payload = _payload(
        True, command="verify-change", change_id=change_id,
        requirement_id=requirement_id, dry_run=dry_run,
    )
    _print_payload(payload, as_json)
    return 0


def cmd_apply_change(root: Path, change_id: str, instance_id: str,
                     dry_run: bool, as_json: bool) -> int:
    change = _load_change(root, change_id)
    if change.get("status") in {"applied", "verified"} and all(
        isinstance(item, dict) and item.get("status") == "done"
        for item in _as_list(change.get("dispositions"))
    ):
        payload = _payload(
            True, command="apply-change", change_id=change_id,
            detail="already applied", dry_run=dry_run,
        )
        _print_payload(payload, as_json)
        return 0
    plan = _apply_change_plan(root, change, instance_id, dry_run)
    payload = _payload(True, command="apply-change", **plan)
    _print_payload(payload, as_json)
    return 0


# --------------------------------------------------------------------------- #
# dispatch
# --------------------------------------------------------------------------- #


def _task_summary(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": str(task.get("id")),
        "service_id": str(task.get("service_id") or ""),
        "status": str(task.get("status") or "proposed"),
        "validity": str(task.get("validity") or "valid"),
        "priority": str(task.get("priority") or "P3"),
        "depends_on": _normalise_deps(task),
        "wave": task.get("wave"),
        "service_order": task.get("service_order"),
    }


def _build_task_index(root: Path) -> dict[str, Any]:
    tasks = _load_tasks(root)
    by_id = {str(task.get("id")): task for task in tasks}
    done = {task_id for task_id, task in by_id.items() if _task_complete(task, by_id)}
    blocked_by: dict[str, list[str]] = {}
    for task in tasks:
        if task.get("status") in DONE_TASK_STATUSES | RETIRED_TASK_STATUSES:
            continue
        missing = [dep for dep in _normalise_deps(task) if dep not in done]
        if missing:
            blocked_by[str(task.get("id"))] = missing
    groups: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        if task.get("status") in RETIRED_TASK_STATUSES | DONE_TASK_STATUSES:
            continue
        groups.setdefault(str(task.get("service_id") or "_unassigned"), []).append(task)
    service_queues: dict[str, list[str]] = {}
    for service, items in groups.items():
        items.sort(key=lambda item: (
            int(item.get("service_order") or 9999),
            _task_priority(item),
            str(item.get("created_at") or ""),
            str(item.get("id")),
        ))
        service_queues[service] = [str(item.get("id")) for item in items]
    ready: list[dict[str, Any]] = []
    for service, queue in service_queues.items():
        if not queue:
            continue
        head = by_id[queue[0]]
        if head.get("status") in {"proposed", "ready"} and head.get("validity", "valid") == "valid" \
                and not blocked_by.get(str(head.get("id"))):
            ready.append(_task_summary(head))
    index = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "tasks": [_task_summary(task) for task in tasks],
        "service_queues": service_queues,
        "ready": ready,
        "blocked_by": blocked_by,
    }
    _write_yaml(root / "knowledge" / "tasks" / "index.yaml", index)
    return index


def _rebuild_task_index(root: Path) -> None:
    _build_task_index(root)


def compute_dispatch(root: Path, requirement_id: str | None = None,
                     apply_ready: bool = False) -> dict[str, Any]:
    """Compute the ready set and service queues without printing anything."""
    tasks = _load_tasks(root, requirement_id)
    if requirement_id:
        # Keep the index global but compute a requirement-scoped view.
        scoped_ids = {str(task.get("id")) for task in tasks}
    else:
        scoped_ids = set()
    index = _build_task_index(root)
    by_id = {str(task.get("id")): task for task in _load_tasks(root)}
    locks = _read_locks(root).get("services") or {}
    active_locks = {
        service: lock for service, lock in locks.items()
        if _lock_is_active(lock)
    }
    ready: list[dict[str, Any]] = []
    blocked_by: dict[str, list[str]] = {}
    queues: dict[str, list[str]] = {}
    for service, queue in index["service_queues"].items():
        scoped = [task_id for task_id in queue if not scoped_ids or task_id in scoped_ids]
        if not scoped:
            continue
        queues[service] = scoped
        head_id = scoped[0]
        head = by_id.get(head_id)
        if head is None:
            continue
        missing = list(index["blocked_by"].get(head_id) or [])
        if missing:
            blocked_by[head_id] = missing
            continue
        if service in active_locks:
            blocked_by[head_id] = [f"service_lock:{active_locks[service].get('instance_id')}"]
            continue
        if head.get("status") not in {"proposed", "ready"}:
            blocked_by[head_id] = [f"status:{head.get('status')}"]
            continue
        if head.get("validity", "valid") != "valid":
            blocked_by[head_id] = [f"validity:{head.get('validity')}"]
            continue
        if apply_ready:
            path = head.get("_path")
            if path:
                head["status"] = "ready"
                head["updated_at"] = _now()
                _write_yaml(path, {key: value for key, value in head.items() if not key.startswith("_")})
        ready.append(_task_summary(head))
    payload = _payload(
        True,
        command="dispatch",
        requirement_id=requirement_id,
        ready=ready,
        blocked_by=blocked_by,
        service_queues=queues,
        locks=active_locks,
        applied=apply_ready,
    )
    if apply_ready:
        _rebuild_task_index(root)
    return payload


def cmd_dispatch(root: Path, requirement_id: str | None, apply_ready: bool,
                 as_json: bool) -> int:
    payload = compute_dispatch(root, requirement_id, apply_ready)
    _print_payload(payload, as_json)
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #



def cmd_check_release_readiness(root: Path, context_path: Path, as_json: bool) -> int:
    context = _load_context(context_path)
    failures: list[dict[str, Any]] = []
    try:
        _gate_readiness(root, context, failures)
    except PipelineError as exc:
        _fail(failures, "ENTITY_ERROR", str(exc))
    payload = _payload(not failures, command="check-release-readiness",
                       instance_id=context.get("instance_id"), failures=failures,
                       blockers=failures)
    _print_payload(payload, as_json)
    return 0 if not failures else 1


def cmd_check_change_apply(root: Path, context_path: Path, as_json: bool) -> int:
    context = _load_context(context_path)
    failures: list[dict[str, Any]] = []
    try:
        change = _load_change(root, _text(context.get("change_id")))
        if change.get("status") not in {"applied", "verified"}:
            _fail(failures, "CHANGE_NOT_APPLIED",
                  f"change status is {change.get('status')}", entity=str(change.get("id")))
        for disposition in _as_list(change.get("dispositions")):
            if isinstance(disposition, dict) and disposition.get("status") != "done":
                _fail(failures, "DISPOSITION_PENDING",
                      f"{disposition.get('entity_type')} {disposition.get('entity_id')}",
                      entity=str(change.get("id")))
        requirement_id = _text(change.get("requirement_id"))
        if requirement_id:
            requirement = _load_requirement(root, requirement_id)
            after = change.get("revision_after")
            if after is not None and int(requirement.get("revision") or 1) < int(after):
                _fail(failures, "REVISION_NOT_APPLIED",
                      f"requirement revision {requirement.get('revision')} < {after}",
                      entity=requirement_id)
    except PipelineError as exc:
        _fail(failures, "ENTITY_ERROR", str(exc))
    payload = _payload(not failures, command="check-change-apply",
                       instance_id=context.get("instance_id"), failures=failures,
                       pending=failures)
    _print_payload(payload, as_json)
    return 0 if not failures else 1


def cmd_next_instance_id(root: Path, stage: str, date: str | None, as_json: bool) -> int:
    from .registry import RunRegistry

    instance_id = RunRegistry(root).next_instance_id(stage, date=date)
    if as_json:
        _print_payload(_payload(True, command="next-instance-id", instance_id=instance_id), True)
    else:
        print(instance_id)
    return 0


def cmd_register_run(root: Path, args: argparse.Namespace) -> int:
    from types import SimpleNamespace

    from .registry import RunRegistry

    registry = RunRegistry(root)
    stages = {
        "design": "design", "dev": "dev", "verify": "verify",
        "fix": "fix", "release": "release", "change": "change",
    }
    if args.stage not in stages:
        raise PipelineError(f"unknown stage: {args.stage}")
    requirement_ids = (
        [item.strip() for item in args.requirements.split(",") if item.strip()]
        if args.requirements else None
    )
    params = {
        key: value for key, value in {
            "requirement_id": args.requirement,
            "requirement_ids": requirement_ids,
            "task_id": args.task,
            "issue_id": args.issue,
            "change_id": args.change,
            "release_id": args.release,
        }.items() if value not in (None, [])
    }
    existing = registry.get(args.instance)
    if existing is None:
        flow = SimpleNamespace(
            id=args.template, version=int(args.template_version),
            stage=stages[args.stage],
        )
        record = registry.create(
            args.instance,
            flow=flow,
            engine=args.engine,
            params=params,
            stage=stages[args.stage],
            requirement_id=args.requirement,
            requirement_ids=requirement_ids,
            task_id=args.task,
            issue_id=args.issue,
            change_id=args.change,
            release_id=args.release,
        )
        if args.engine_run:
            record = registry.update(args.instance, engine_run_id=args.engine_run)
    else:
        updates: dict[str, Any] = {}
        if args.engine_run and not existing.get("engine_run_id"):
            updates["engine_run_id"] = args.engine_run
        for key, value in params.items():
            if value not in (None, []) and not existing.get(key):
                updates[key] = value
        if updates:
            record = registry.update(args.instance, **updates)
        else:
            record = existing
    payload = _payload(True, command="register-run", **{
        key: value for key, value in record.items()
        if not str(key).startswith("_") and key in {
            "instance_id", "engine", "engine_run_id", "template_id",
            "template_version", "stage", "status", "params",
        }
    })
    _print_payload(payload, args.json)
    return 0


def cmd_close_run(root: Path, args: argparse.Namespace) -> int:
    from .locks import LockManager
    from .registry import RunRegistry

    registry = RunRegistry(root)
    record = registry.get(args.instance)
    if record is None:
        raise PipelineError(f"run not found: {args.instance}")
    gates = [
        item for item in (record.get("gate_results") or [])
        if isinstance(item, dict)
    ]
    if args.gate:
        gate_result = {
            "gate": args.gate,
            "status": args.gate_status or "PASS",
            "checked_at": _now(),
            "instance_id": args.instance,
            "failures": [],
        }
        gates = [
            item for item in gates
            if item.get("gate") != args.gate
        ] + [gate_result]
    finished_at = _now()
    record = registry.update(
        args.instance,
        status=args.status,
        finished_at=finished_at,
        gate_results=gates,
        duration_seconds=(
            (datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
             - datetime.fromisoformat(str(record.get("started_at")).replace("Z", "+00:00"))
             ).total_seconds()
            if record.get("started_at") else None
        ),
    )
    released = LockManager(root).release_instance(args.instance)
    payload = _payload(
        True,
        command="close-run",
        instance_id=args.instance,
        status=args.status,
        released_locks=released,
    )
    _print_payload(payload, args.json)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop control")
    parser.add_argument("--project-root", default=".", help="project root (default: .)")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("check-preconditions", help="validate a stage entry")
    pre.add_argument("--stage", required=True, choices=sorted(STAGES))
    pre.add_argument("--context", required=True)
    pre.add_argument("--json", action="store_true")

    gate = sub.add_parser("gate", help="evaluate one gate")
    gate.add_argument("--gate", required=True, choices=sorted(GATE_CLASSES))
    gate.add_argument("--only", default=None)
    gate.add_argument("--context", required=True)
    gate.add_argument("--json", action="store_true")

    readiness = sub.add_parser("check-release-readiness", help="T5 preflight check")
    readiness.add_argument("--context", required=True)
    readiness.add_argument("--json", action="store_true")

    applied = sub.add_parser("check-change-apply", help="T6 apply check")
    applied.add_argument("--context", required=True)
    applied.add_argument("--json", action="store_true")

    change = sub.add_parser("apply-change", help="apply an approved change")
    change.add_argument("--change", required=True)
    change.add_argument("--instance", required=True)
    change.add_argument("--dry-run", action="store_true")
    change.add_argument("--json", action="store_true")

    verify = sub.add_parser("verify-change", help="close a change after affected stages pass")
    verify.add_argument("--change", required=True)
    verify.add_argument("--instance", required=True)
    verify.add_argument("--dry-run", action="store_true")
    verify.add_argument("--json", action="store_true")

    dispatch = sub.add_parser("dispatch", help="compute ready tasks")
    dispatch.add_argument("--requirement", default=None)
    dispatch.add_argument("--apply", action="store_true")
    dispatch.add_argument("--json", action="store_true")

    next_id = sub.add_parser("next-instance-id", help="allocate a logical instance id")
    next_id.add_argument("--stage", required=True, choices=sorted(STAGES))
    next_id.add_argument("--date", default=None)
    next_id.add_argument("--json", action="store_true")

    register = sub.add_parser("register-run", help="record an engine run id")
    register.add_argument("--instance", required=True)
    register.add_argument("--engine-run", default=None)
    register.add_argument("--engine", default="dsh-sop")
    register.add_argument("--template", required=True)
    register.add_argument("--template-version", type=int, default=1)
    register.add_argument("--stage", required=True, choices=sorted(STAGES))
    register.add_argument("--requirement", default=None)
    register.add_argument("--requirements", default=None)
    register.add_argument("--task", default=None)
    register.add_argument("--issue", default=None)
    register.add_argument("--change", default=None)
    register.add_argument("--release", default=None)
    register.add_argument("--json", action="store_true")

    close = sub.add_parser("close-run", help="finish a run and release its locks")
    close.add_argument("--instance", required=True)
    close.add_argument("--status", required=True,
                       choices=["queued", "running", "paused", "succeeded", "failed", "aborted", "superseded"])
    close.add_argument("--gate", default=None)
    close.add_argument("--gate-status", default=None)
    close.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = _root(args.project_root)
    try:
        if args.command == "check-preconditions":
            return cmd_check_preconditions(root, args.stage, _context_path(root, args.context), args.json)
        if args.command == "gate":
            return cmd_gate(root, args.gate, args.only, _context_path(root, args.context), args.json)
        if args.command == "check-release-readiness":
            return cmd_check_release_readiness(root, _context_path(root, args.context), args.json)
        if args.command == "check-change-apply":
            return cmd_check_change_apply(root, _context_path(root, args.context), args.json)
        if args.command == "apply-change":
            return cmd_apply_change(root, args.change, args.instance, args.dry_run, args.json)
        if args.command == "verify-change":
            return cmd_verify_change(root, args.change, args.instance, args.dry_run, args.json)
        if args.command == "dispatch":
            return cmd_dispatch(root, args.requirement, args.apply, args.json)
        if args.command == "next-instance-id":
            return cmd_next_instance_id(root, args.stage, args.date, args.json)
        if args.command == "register-run":
            return cmd_register_run(root, args)
        if args.command == "close-run":
            return cmd_close_run(root, args)
        raise PipelineError(f"unknown command: {args.command}")
    except PipelineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
