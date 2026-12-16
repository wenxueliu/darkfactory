"""Runtime-side task dispatch: select the next runnable task per service."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from closed_loop.storage import atomic_write, utc_now
from closed_loop.task_index import (
    build_task_index,
    load_tasks,
    rebuild_task_index,
    task_summary,
)
from .locks import LockManager


def _write_task(path: Path, task: dict[str, Any]) -> None:
    data = {key: value for key, value in task.items() if not str(key).startswith("_")}
    atomic_write(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))


def compute_dispatch(
    root: str | Path,
    requirement_id: str | None = None,
    apply_ready: bool = False,
) -> dict[str, Any]:
    """Compute the ready set and service queues without printing anything."""
    root_path = Path(root).resolve()
    tasks = load_tasks(root_path, requirement_id)
    if requirement_id:
        # Keep the index global but compute a requirement-scoped view.
        scoped_ids = {str(task.get("id")) for task in tasks}
    else:
        scoped_ids = set()
    index = build_task_index(root_path)
    by_id = {str(task.get("id")): task for task in load_tasks(root_path)}
    active_locks = LockManager(root_path).active()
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
                head["updated_at"] = utc_now()
                _write_task(Path(path), head)
        ready.append(task_summary(head))
    if apply_ready:
        rebuild_task_index(root_path)
    return {
        "passed": True,
        "checked_at": utc_now(),
        "command": "dispatch",
        "requirement_id": requirement_id,
        "ready": ready,
        "blocked_by": blocked_by,
        "service_queues": queues,
        "locks": active_locks,
        "applied": apply_ready,
    }
