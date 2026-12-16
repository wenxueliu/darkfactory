"""Compute and verify the rerun set for an applied change.

The scheduler starts one run per plan item and the change may only be verified
after every required run has succeeded after the change was applied. The plan is
derived from durable entities, not from the free-text prose in a change record.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import yaml

from .registry import RunRegistry


CLOSED_TASK_STATUSES = {"done", "cancelled", "superseded"}
CLOSED_ISSUE_STATUSES = {"closed", "duplicate", "wontfix"}


def _read(path: Path) -> Any:
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _items(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, (str, int))]


def _tasks(root: Path, requirement_id: str) -> dict[str, dict[str, Any]]:
    tasks: dict[str, dict[str, Any]] = {}
    directory = root / "knowledge" / "tasks"
    if not directory.is_dir():
        return tasks
    for path in directory.glob("*.yaml"):
        if path.name in {"index.yaml"} or path.name.endswith(".gate.yaml"):
            continue
        data = _read(path)
        if isinstance(data, dict) and data.get("id"):
            if requirement_id and data.get("requirement_id") != requirement_id:
                continue
            tasks[str(data["id"])] = data
    return tasks


def _cases(root: Path, requirement_id: str) -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {}
    directory = root / "knowledge" / "test-cases"
    if directory.is_dir():
        for path in directory.glob("*.yaml"):
            if path.name == "index.yaml":
                continue
            data = _read(path)
            if isinstance(data, dict) and data.get("id"):
                if requirement_id and data.get("requirement_id") != requirement_id:
                    continue
                cases[str(data["id"])] = data
    requirement_case_file = (
        root / "knowledge" / "requirements" / requirement_id / "e2e-cases.yaml"
    )
    data = _read(requirement_case_file)
    entries = data.get("cases") if isinstance(data, dict) else data
    if isinstance(entries, list):
        for case in entries:
            if isinstance(case, dict) and case.get("id"):
                if requirement_id and case.get("requirement_id") not in {None, requirement_id}:
                    continue
                cases[str(case["id"])] = case
    return cases


def _issues(root: Path, requirement_id: str) -> dict[str, dict[str, Any]]:
    issues: dict[str, dict[str, Any]] = {}
    directory = root / "knowledge" / "issues"
    if not directory.is_dir():
        return issues
    for path in sorted(directory.glob("*/issue.yaml")):
        data = _read(path)
        if isinstance(data, dict) and data.get("id"):
            if requirement_id and data.get("requirement_id") != requirement_id:
                continue
            issues[str(data["id"])] = data
    return issues


def derive_rerun_plan(root: str | Path, change: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return one engine-neutral rerun item per affected stage/entity.

    Items contain only IDs and flow parameters. The scheduler maps each stage to
    a flow; the control plane never names an engine or an implementation.
    """
    root = Path(root).resolve()
    change_id = str(change.get("id") or "")
    requirement_id = str(change.get("requirement_id") or "")
    affected = change.get("affected") or {}
    dispositions = [
        item for item in (change.get("dispositions") or [])
        if isinstance(item, Mapping)
    ]
    explicit = set(_items(change.get("rerun_stages")))
    plan: list[dict[str, Any]] = []

    affected_acs = _items(affected.get("acs"))
    affected_designs = _items(affected.get("designs"))
    affected_tasks = _items(affected.get("tasks"))
    affected_cases = _items(affected.get("cases"))
    affected_issues = _items(affected.get("issues"))

    if affected_acs or affected_designs or "design" in explicit:
        plan.append({
            "stage": "design",
            "requirement_id": requirement_id,
            "change_id": change_id,
            "reason": "affected AC or design",
        })

    tasks_by_id = _tasks(root, requirement_id)
    handled_tasks: set[str] = set()
    for disposition in dispositions:
        if str(disposition.get("entity_type")) != "task":
            continue
        action = str(disposition.get("action") or "")
        if action in {"freeze", "cancel", "noop"}:
            continue
        target_id = str(
            disposition.get("successor_id") or disposition.get("entity_id") or ""
        )
        if not target_id or target_id in handled_tasks:
            continue
        target = tasks_by_id.get(target_id)
        if target is None and action == "supersede":
            # The successor may not have been materialized yet (pre-apply). Keep
            # the item so the scheduler can start it once it exists.
            pass
        if target is not None and str(target.get("status") or "") in CLOSED_TASK_STATUSES:
            continue
        handled_tasks.add(target_id)
        plan.append({
            "stage": "dev",
            "requirement_id": requirement_id,
            "change_id": change_id,
            "task_id": target_id,
            "service_ids": _task_services(target) or _items(affected.get("services")),
            "reason": f"task disposition: {action}",
        })
    # An affected task without a disposition is invalid for an applied change,
    # but deriving the plan should still be able to explain what is missing.
    for task_id in affected_tasks:
        if task_id in handled_tasks:
            continue
        task = tasks_by_id.get(task_id)
        if task is not None and str(task.get("status") or "") in CLOSED_TASK_STATUSES:
            continue
        if task is None and dispositions:
            continue
        handled_tasks.add(task_id)
        plan.append({
            "stage": "dev",
            "requirement_id": requirement_id,
            "change_id": change_id,
            "task_id": task_id,
            "service_ids": _task_services(task) or _items(affected.get("services")),
            "reason": "affected task",
        })

    cases_by_id = _cases(root, requirement_id)
    live_cases = [
        case_id for case_id in affected_cases
        if str((cases_by_id.get(case_id) or {}).get("status") or "active")
        not in {"retired", "obsolete"}
    ]
    if affected_cases or affected_acs or explicit & {"verify"}:
        plan.append({
            "stage": "verify",
            "requirement_id": requirement_id,
            "change_id": change_id,
            "case_ids": live_cases or affected_cases,
            "reason": "affected AC or test cases",
        })

    issues_by_id = _issues(root, requirement_id)
    for issue_id in affected_issues:
        issue = issues_by_id.get(issue_id)
        if issue is not None and str(issue.get("status") or "") in CLOSED_ISSUE_STATUSES:
            continue
        plan.append({
            "stage": "fix",
            "requirement_id": requirement_id,
            "change_id": change_id,
            "issue_id": issue_id,
            "service_ids": _as_services(issue),
            "reason": "affected issue",
        })

    return _deduplicate(plan)


def _as_services(entity: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(entity, Mapping):
        return []
    services: list[str] = []
    for key in ("service_id", "service"):
        value = entity.get(key)
        if isinstance(value, str) and value:
            services.append(value)
    for key in ("service_ids", "services"):
        values = entity.get(key)
        if isinstance(values, list):
            services.extend(str(item) for item in values if item)
    return list(dict.fromkeys(services))


def _task_services(task: Mapping[str, Any] | None) -> list[str]:
    return _as_services(task)


def _deduplicate(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    result: list[dict[str, Any]] = []
    for item in plan:
        key = (
            item.get("stage"),
            item.get("requirement_id"),
            item.get("task_id"),
            item.get("issue_id"),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _matches(item: Mapping[str, Any], run: Mapping[str, Any]) -> bool:
    params = run.get("params") or {}
    stage = item.get("stage")
    if run.get("stage") != stage:
        return False
    if run.get("change_id") != item.get("change_id") and params.get("change_id") != item.get("change_id"):
        return False
    if run.get("requirement_id") != item.get("requirement_id") \
            and params.get("requirement_id") != item.get("requirement_id"):
        return False
    if stage == "dev" and run.get("task_id") != item.get("task_id") \
            and params.get("task_id") != item.get("task_id"):
        return False
    if stage == "fix" and run.get("issue_id") != item.get("issue_id") \
            and params.get("issue_id") != item.get("issue_id"):
        return False
    return True


def missing_reruns(
    root: str | Path,
    change: Mapping[str, Any],
    *,
    registry: RunRegistry | None = None,
) -> list[dict[str, Any]]:
    """Return plan items that lack a succeeded run started after apply."""
    registry = registry or RunRegistry(root)
    plan = derive_rerun_plan(root, change)
    if not plan:
        return []
    applied_at = str(change.get("applied_at") or "")
    runs = registry.list()
    missing: list[dict[str, Any]] = []
    for item in plan:
        candidates = [
            run for run in runs
            if _matches(item, run)
            and run.get("status") == "succeeded"
            and (not applied_at or str(run.get("started_at") or "") >= applied_at)
        ]
        if not candidates:
            missing.append(item)
    return missing
