from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from closed_loop_runtime.locks import LockError, LockManager
from closed_loop_runtime.registry import RunRegistry


def test_lock_acquire_conflict_renew_and_release(tmp_path: Path) -> None:
    locks = LockManager(tmp_path)

    acquired, conflicts = locks.acquire_many(
        ["svc"], "INST-DEV-1", task_id="TASK-1"
    )
    assert acquired == ["svc"]
    assert conflicts == {}

    acquired, conflicts = locks.acquire_many(["svc"], "INST-DEV-2")
    assert acquired == []
    assert conflicts["svc"]["instance_id"] == "INST-DEV-1"

    with pytest.raises(LockError):
        locks.acquire("svc", "INST-DEV-2")
    with pytest.raises(LockError):
        locks.renew("svc", "INST-DEV-2")

    renewed = locks.renew("svc", "INST-DEV-1")
    assert renewed["instance_id"] == "INST-DEV-1"
    assert locks.release("svc", "INST-DEV-2") is False
    assert locks.release("svc", "INST-DEV-1") is True
    assert locks.active() == {}


def test_expired_lock_is_recovered(tmp_path: Path) -> None:
    path = tmp_path / "knowledge" / "pipeline" / "locks.yaml"
    path.parent.mkdir(parents=True)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    path.write_text(yaml.safe_dump({
        "services": {
            "svc": {"instance_id": "INST-DEV-OLD", "expires_at": past},
        }
    }), encoding="utf-8")

    locks = LockManager(tmp_path)
    assert locks.active() == {}
    acquired, conflicts = locks.acquire_many(["svc"], "INST-DEV-NEW")
    assert acquired == ["svc"] and conflicts == {}
    assert locks.get("svc")["instance_id"] == "INST-DEV-NEW"


def test_acquire_many_is_all_or_nothing(tmp_path: Path) -> None:
    locks = LockManager(tmp_path)
    locks.acquire("svc-b", "INST-DEV-OTHER")
    acquired, conflicts = locks.acquire_many(["svc-a", "svc-b"], "INST-DEV-1")
    assert acquired == []
    assert set(conflicts) == {"svc-b"}
    assert "svc-a" not in locks.active()


def test_run_registry_allocates_instance_ids_and_filters(tmp_path: Path) -> None:
    registry = RunRegistry(tmp_path)
    first = registry.next_instance_id("dev", date="20261216")
    assert first == "INST-DEV-20261216-001"
    registry.create(
        first,
        flow=type("Flow", (), {"id": "flow-dev", "version": 1, "stage": "dev"})(),
        engine="local",
        params={"requirement_id": "REQ-1", "task_id": "TASK-1"},
        services=["svc"],
    )
    assert registry.next_instance_id("dev", date="20261216") == "INST-DEV-20261216-002"
    assert registry.next_instance_id("verify", date="20261216") == "INST-VERIFY-20261216-001"
    found = registry.find_one(task_id="TASK-1", statuses={"queued"})
    assert found is not None and found["instance_id"] == first
    assert registry.find_one(task_id="TASK-1", statuses={"succeeded"}) is None
