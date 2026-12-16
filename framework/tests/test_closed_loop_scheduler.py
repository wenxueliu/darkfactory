from __future__ import annotations

import json
import sys
from pathlib import Path
from textwrap import dedent

import yaml

from closed_loop.definitions import load_bindings, load_capabilities, load_workflows
from closed_loop_runtime.engines import BridgeEngine, EngineResult, LocalEngine
from closed_loop_runtime.locks import LockManager
from closed_loop_runtime.registry import RunRegistry
from closed_loop.rerun import derive_rerun_plan, missing_reruns
from closed_loop_runtime.scheduler import Scheduler


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _script(path: Path, body: str) -> Path:
    path.write_text(dedent(body), encoding="utf-8")
    return path


def _definitions(tmp_path: Path, *, stage: str, flow_id: str, script: Path):
    caps = tmp_path / "capabilities.yaml"
    bindings = tmp_path / "bindings.yaml"
    flow = tmp_path / "flows" / f"{flow_id}.yaml"
    _write(caps, {
        "capabilities": [
            {"id": "work.execute", "version": 1, "kind": "execute", "title": "Work"},
        ]
    })
    _write(bindings, {
        "bindings": [{
            "capability": "work.execute@1",
            "adapter": {"type": "command", "command": [sys.executable, str(script)]},
        }]
    })
    _write(flow, {
        "apiVersion": "closed_loop.flow/v1",
        "kind": "Flow",
        "id": flow_id,
        "version": 1,
        "stage": stage,
        "nodes": [{"id": "work", "uses": "work.execute@1"}],
    })
    capabilities = load_capabilities(caps)
    binding_list = load_bindings(bindings)
    workflows = load_workflows(flow)
    return capabilities, binding_list, workflows


def _project(tmp_path: Path, *, stages: tuple[str, ...] = ("dev",)) -> Scheduler:
    script = _script(
        tmp_path / "work.py",
        """
        import json, sys
        payload = json.load(sys.stdin)
        print(json.dumps({"status": "succeeded", "outputs": {"seen": payload["params"]}}))
        """,
    )
    capabilities = None
    binding_list = None
    workflows = {}
    for stage in stages:
        caps, bindings, flows = _definitions(
            tmp_path, stage=stage, flow_id=f"flow-{stage}", script=script
        )
        capabilities = caps
        binding_list = bindings
        workflows.update(flows)
    assert capabilities is not None and binding_list is not None
    engine = LocalEngine(
        tmp_path,
        capabilities=capabilities,
        bindings=binding_list,
        run_dir=tmp_path / "engine-runs",
    )
    return Scheduler(
        tmp_path,
        flows=workflows,
        capabilities=capabilities,
        bindings=binding_list,
        engine=engine,
    )


def _task(tmp_path: Path) -> None:
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-20261216-001-001.yaml", {
        "schema_version": 1,
        "id": "TASK-REQ-20261216-001-001",
        "requirement_id": "REQ-20261216-001",
        "title": "task",
        "revision": 1,
        "status": "proposed",
        "validity": "valid",
        "service_id": "svc",
        "priority": "P0",
        "service_order": 1,
        "depends_on": [],
        "ac_ids": ["AC-1"],
    })


def test_scheduler_records_run_releases_lock_and_advances(tmp_path: Path) -> None:
    scheduler = _project(tmp_path)
    flow = scheduler.flow_for_stage("dev")
    record = scheduler.submit(
        flow,
        params={"requirement_id": "REQ-20261216-001"},
        services=["svc"],
    )

    assert record["status"] == "succeeded"
    assert record["engine"] == "local"
    assert record["outputs"]["work"]["seen"]["requirement_id"] == "REQ-20261216-001"
    stored = RunRegistry(tmp_path).get(record["instance_id"])
    assert stored is not None and stored["status"] == "succeeded"
    assert LockManager(tmp_path).active() == {}


def test_service_lock_queues_until_released_then_starts(tmp_path: Path) -> None:
    scheduler = _project(tmp_path)
    lock = LockManager(tmp_path)
    lock.acquire("svc", "INST-DEV-OTHER", task_id="TASK-OTHER")
    flow = scheduler.flow_for_stage("dev")

    queued = scheduler.submit(
        flow,
        params={"requirement_id": "REQ-20261216-001", "task_id": "TASK-OTHER"},
        services=["svc"],
        instance_id="INST-DEV-20261216-001",
    )
    assert queued["status"] == "queued"
    assert queued["blocked_by"]["svc"]["instance_id"] == "INST-DEV-OTHER"

    lock.release("svc", "INST-DEV-OTHER")
    advanced = scheduler.tick()
    assert advanced and advanced[0]["status"] == "succeeded"
    assert LockManager(tmp_path).active() == {}


def test_scheduler_tasks_dispatch_marks_ready_and_skips_existing_run(tmp_path: Path) -> None:
    _task(tmp_path)
    scheduler = _project(tmp_path)
    first = scheduler.submit_ready_tasks("REQ-20261216-001")
    assert len(first) == 1
    record = first[0]["record"]
    assert record["status"] == "succeeded"
    task = yaml.safe_load(
        (tmp_path / "knowledge" / "tasks" / "TASK-REQ-20261216-001-001.yaml").read_text()
    )
    assert task["status"] == "ready"

    second = scheduler.submit_ready_tasks("REQ-20261216-001")
    assert second == []


def _bridge_script(path: Path, state: Path) -> Path:
    path.write_text(dedent(
        """
        import json, pathlib, sys
        payload = json.load(sys.stdin)
        state_path = pathlib.Path(sys.argv[1])
        if payload["action"] == "start":
            state_path.write_text(payload["instance_id"], encoding="utf-8")
            print(json.dumps({"status": "running", "engine_run_id": "engine-1"}))
        elif payload["action"] == "status":
            print(json.dumps({"status": "succeeded", "engine_run_id": "engine-1",
                              "outputs": {"finished": True}}))
        else:
            print(json.dumps({"status": "failed"}))
        """
    ), encoding="utf-8")
    return path


def test_bridge_engine_polls_running_run_and_releases_lock(tmp_path: Path) -> None:
    scheduler = _project(tmp_path)
    script = _bridge_script(tmp_path / "bridge.py", tmp_path / "bridge-state")
    engine = BridgeEngine(
        [sys.executable, str(script), str(tmp_path / "bridge-state")],
        workspace=tmp_path,
    )
    scheduler.engine = engine
    flow = scheduler.flow_for_stage("dev")

    record = scheduler.submit(flow, params={"requirement_id": "REQ-1"}, services=["svc"])
    assert record["status"] == "running"
    assert record["engine_run_id"] == "engine-1"
    assert "svc" in LockManager(tmp_path).active()

    advanced = scheduler.tick()
    assert advanced[0]["status"] == "succeeded"
    assert advanced[0]["outputs"] == {"finished": True}
    assert LockManager(tmp_path).active() == {}


def _requirement_and_change(tmp_path: Path) -> None:
    _write(tmp_path / "knowledge" / "requirements" / "REQ-20261216-001" / "requirement.yaml", {
        "schema_version": 1,
        "id": "REQ-20261216-001",
        "title": "coupon",
        "revision": 1,
        "status": "in_test",
        "priority": "P1",
        "service_scope": ["svc"],
        "acs": [
            {"id": "AC-1", "text": "a", "priority": "P0", "layers": ["L1_UT"],
             "status": "active", "revision": 1},
        ],
        "open_questions": [],
        "change_open": False,
    })
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-20261216-001-001.yaml", {
        "schema_version": 1,
        "id": "TASK-REQ-20261216-001-001",
        "requirement_id": "REQ-20261216-001",
        "title": "task",
        "revision": 1,
        "status": "ready",
        "validity": "valid",
        "service_id": "svc",
        "task_type": "backend",
        "priority": "P0",
        "service_order": 1,
        "depends_on": [],
        "ac_ids": ["AC-1"],
    })
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-20261216-001-L1-001.yaml", {
        "schema_version": 1,
        "id": "TC-REQ-20261216-001-L1-001",
        "requirement_id": "REQ-20261216-001",
        "ac_ids": ["AC-1"],
        "layer": "L1_UT",
        "service_id": "svc",
        "title": "case",
        "status": "active",
        "revision": 1,
        "last_run": {"result": "pass", "at": "2026-12-16T00:00:00Z",
                     "ac_revision": 1, "evidence": None, "run_id": "old"},
    })
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261216-001.yaml", {
        "schema_version": 1,
        "id": "CHG-20261216-001",
        "requirement_id": "REQ-20261216-001",
        "type": "clarification",
        "status": "approved",
        "revision_before": 1,
        "revision_after": 2,
        "detected_in": "T2_develop",
        "detected_by": {"kind": "agent", "id": "tdd"},
        "summary": "clarify boundary",
        "background": "edge",
        "questions": [],
        "affected": {
            "acs": ["AC-1"],
            "tasks": ["TASK-REQ-20261216-001-001"],
            "cases": ["TC-REQ-20261216-001-L1-001"],
            "issues": [],
            "designs": [],
        },
        "dispositions": [
            {"entity_type": "task", "entity_id": "TASK-REQ-20261216-001-001",
             "action": "supersede", "status": "pending"},
            {"entity_type": "case", "entity_id": "TC-REQ-20261216-001-L1-001",
             "action": "refresh", "status": "pending"},
        ],
        "approvals": [{"by": "bob", "decision": "approved"}],
        "applied_instances": [],
        "verified_at": None,
        "evidence": ["knowledge/pipeline/evidence/ambiguity.md"],
    })


def test_change_reruns_are_planned_idempotent_and_verify_requires_them(tmp_path: Path) -> None:
    _requirement_and_change(tmp_path)
    scheduler = _project(tmp_path, stages=("design", "dev", "verify"))
    from closed_loop.control import cmd_apply_change

    assert cmd_apply_change(
        tmp_path, "CHG-20261216-001", "INST-CHANGE-20261216-001", False, True
    ) == 0
    change = yaml.safe_load(
        (tmp_path / "knowledge" / "changes" / "CHG-20261216-001.yaml").read_text()
    )
    plan = derive_rerun_plan(tmp_path, change)
    assert {item["stage"] for item in plan} == {"design", "dev", "verify"}
    assert missing_reruns(tmp_path, change)

    from closed_loop.control import cmd_verify_change
    from closed_loop.control import PipelineError
    import pytest

    with pytest.raises(PipelineError):
        cmd_verify_change(tmp_path, "CHG-20261216-001", "INST-CHANGE-20261216-001", True, True)

    scheduled = scheduler.submit_change_reruns("CHG-20261216-001")
    assert {item["plan"]["stage"] for item in scheduled} == {"design", "dev", "verify"}
    assert all(item["record"]["status"] == "succeeded" for item in scheduled)

    again = scheduler.submit_change_reruns("CHG-20261216-001")
    assert all(item.get("skipped") for item in again)
    assert cmd_verify_change(
        tmp_path, "CHG-20261216-001", "INST-CHANGE-20261216-001", False, True
    ) == 0
