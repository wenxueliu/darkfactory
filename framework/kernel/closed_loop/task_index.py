"""Public task-query helpers and the derived task index.

Both the kernel gates and the runtime dispatcher read the same task files and
derived index. Queue selection itself belongs to the runtime; this module only
answers deterministic questions about committed task facts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import yaml

from .storage import atomic_write, utc_now


SCHEMA_VERSION = 1
DONE_TASK_STATUSES = {"done"}
RETIRED_TASK_STATUSES = {"cancelled", "superseded"}
PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def task_files(root: Path) -> list[Path]:
    directory = Path(root) / "knowledge" / "tasks"
    if not directory.is_dir():
        return []
    return [
        path for path in sorted(directory.glob("*.yaml"))
        if path.name != "index.yaml" and path.parent == directory
    ]


def load_tasks(root: str | Path, requirement_id: str | None = None) -> list[dict[str, Any]]:
    root_path = Path(root)
    tasks: list[dict[str, Any]] = []
    for path in task_files(root_path):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(data, dict) or not data.get("id"):
            continue
        if requirement_id and data.get("requirement_id") != requirement_id:
            continue
        data["_path"] = path
        tasks.append(data)
    tasks.sort(key=lambda item: str(item.get("id")))
    return tasks


def normalise_deps(task: dict[str, Any]) -> list[str]:
    deps: list[str] = []
    for raw in as_list(task.get("depends_on")):
        if isinstance(raw, dict):
            value = raw.get("task_id") or raw.get("id")
        else:
            value = raw
        if value:
            deps.append(str(value))
    return deps


def task_complete(task: dict[str, Any], by_id: dict[str, dict[str, Any]],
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
        return bool(successor and task_complete(successor, by_id, seen))
    return False


def task_priority(task: dict[str, Any]) -> int:
    return PRIORITY_ORDER.get(str(task.get("priority") or "P3"), 9)


def task_summary(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": str(task.get("id")),
        "service_id": str(task.get("service_id") or ""),
        "status": str(task.get("status") or "proposed"),
        "validity": str(task.get("validity") or "valid"),
        "priority": str(task.get("priority") or "P3"),
        "depends_on": normalise_deps(task),
        "wave": task.get("wave"),
        "service_order": task.get("service_order"),
    }


def build_task_index(root: str | Path) -> dict[str, Any]:
    root_path = Path(root)
    tasks = load_tasks(root_path)
    by_id = {str(task.get("id")): task for task in tasks}
    done = {task_id for task_id, task in by_id.items() if task_complete(task, by_id)}
    blocked_by: dict[str, list[str]] = {}
    for task in tasks:
        if task.get("status") in DONE_TASK_STATUSES | RETIRED_TASK_STATUSES:
            continue
        missing = [dep for dep in normalise_deps(task) if dep not in done]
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
            task_priority(item),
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
            ready.append(task_summary(head))
    index = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "tasks": [task_summary(task) for task in tasks],
        "service_queues": service_queues,
        "ready": ready,
        "blocked_by": blocked_by,
    }
    atomic_write(
        root_path / "knowledge" / "tasks" / "index.yaml",
        yaml.safe_dump(index, allow_unicode=True, sort_keys=False),
    )
    return index


def rebuild_task_index(root: str | Path) -> None:
    build_task_index(root)
