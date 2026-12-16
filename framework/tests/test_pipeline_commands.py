from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml


FRAMEWORK_ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK_PYTHONPATH = os.pathsep.join([
    str(FRAMEWORK_ROOT / "kernel"),
    str(FRAMEWORK_ROOT / "runtime"),
    str(FRAMEWORK_ROOT / "contracts"),
    os.environ.get("PYTHONPATH", ""),
])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _run(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "closed_loop",
            "control",
            "--project-root",
            str(project),
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": FRAMEWORK_PYTHONPATH},
    )


def _run_runtime(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "closed_loop_runtime",
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": FRAMEWORK_PYTHONPATH},
    )


def _json(proc: subprocess.CompletedProcess[str]) -> dict:
    assert proc.stdout.strip(), proc.stderr
    return json.loads(proc.stdout)


def _base_project(project: Path) -> None:
    (project / "knowledge" / "requirements" / "REQ-1").mkdir(parents=True)
    for name in ("tasks", "test-cases", "changes", "releases", "pipeline/runs", "pipeline/active"):
        (project / "knowledge" / name).mkdir(parents=True, exist_ok=True)
    _write(project / "knowledge" / "requirements" / "REQ-1" / "requirement.yaml", {
        "schema_version": 1,
        "id": "REQ-1",
        "title": "coupon",
        "revision": 1,
        "status": "in_test",
        "priority": "P1",
        "service_scope": ["svc"],
        "acs": [
            {"id": "AC-1", "text": "a", "priority": "P0", "layers": ["L1_UT"],
             "status": "active", "revision": 1},
            {"id": "AC-2", "text": "b", "priority": "P0", "layers": ["L1_UT"],
             "status": "active", "revision": 1},
        ],
        "open_questions": [],
        "change_open": False,
    })


def _task(task_id: str, *, status: str = "ready", service: str = "svc",
          order: int = 1, deps: list[str] | None = None,
          acs: list[str] | None = None) -> dict:
    return {
        "schema_version": 1,
        "id": task_id,
        "requirement_id": "REQ-1",
        "title": task_id,
        "revision": 1,
        "status": status,
        "validity": "valid",
        "service_id": service,
        "task_type": "backend",
        "priority": "P0",
        "service_order": order,
        "depends_on": deps or [],
        "ac_ids": acs or ["AC-1"],
        "ownership": {
            "creator": {"kind": "agent", "id": "designer"},
            "owner": {"kind": "human", "id": "bob"},
            "executor": {"kind": "agent", "id": "tdd"},
        },
        "workload": {"estimate_hours": 2, "actual_hours": None, "estimate_confidence": "high"},
        "definition_of_done": ["tests pass"],
        "test_bindings": {"ut": ["TC-REQ-1-L1-001"]},
        "commits": [],
        "instance_ids": [],
    }


def _case(case_id: str = "TC-REQ-1-L1-001", *, acs: list[str] | None = None,
          result: str = "pass", revision: int = 1) -> dict:
    return {
        "schema_version": 1,
        "id": case_id,
        "requirement_id": "REQ-1",
        "ac_ids": acs or ["AC-1"],
        "layer": "L1_UT",
        "service_id": "svc",
        "title": case_id,
        "status": "active",
        "revision": 1,
        "priority": "P0",
        "ownership": {
            "creator": {"kind": "agent", "id": "designer"},
            "owner": {"kind": "human", "id": "bob"},
            "executor": {"kind": "agent", "id": "tester"},
        },
        "workload": {"estimate_hours": 0.5},
        "asset": {"test_file": "tests/test_coupon.py", "test_method": "test_coupon"},
        "guards": [],
        "last_run": {
            "at": _now(), "result": result, "evidence": None,
            "run_id": "run-1", "instance_id": "INST-VERIFY-1",
            "ac_revision": revision,
        },
        "trace": {"issue_ids": []},
    }


def _issue(project: Path, *, proof: bool = True, status: str = "closed") -> None:
    evidence = project / "knowledge" / "issues" / "ISS-20261213-001" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    for name in ("before.log", "after.log"):
        if proof:
            (evidence / name).write_text("ok\n", encoding="utf-8")
    _write(project / "knowledge" / "issues" / "ISS-20261213-001" / "issue.yaml", {
        "schema_version": 1,
        "id": "ISS-20261213-001",
        "title": "negative total",
        "status": status,
        "severity": "P1",
        "source": "iteration-test",
        "requirement_id": "REQ-1",
        "ac_ids": ["AC-1"],
        "service_id": "svc",
        "escaped_from": "L1_UT",
        "root_cause_class": "logic",
        "fingerprint": "abc",
        "guards": ["TC-REQ-1-L1-001"],
        "guard_proof": {
            "fails_before": "knowledge/issues/ISS-20261213-001/evidence/before.log",
            "passes_after": "knowledge/issues/ISS-20261213-001/evidence/after.log",
        },
        "detected_by": {"case_id": "TC-REQ-1-L1-001"},
        "fix": {"commit": "abc123"},
        "knowledge_entry": "knowledge/lessons/x.md",
        "links": {},
        "instance_ids": [],
    })


def _change(status: str = "approved") -> dict:
    return {
        "schema_version": 1,
        "id": "CHG-20261213-001",
        "requirement_id": "REQ-1",
        "type": "clarification",
        "status": status,
        "revision_before": 1,
        "revision_after": 2,
        "detected_in": "T2_develop",
        "detected_by": {"kind": "agent", "id": "tdd"},
        "summary": "negative total",
        "background": "edge case",
        "questions": [],
        "affected": {
            "acs": ["AC-1"],
            "tasks": ["TASK-REQ-1-001"],
            "cases": ["TC-REQ-1-L1-001"],
            "issues": [],
            "designs": [],
        },
        "dispositions": [
            {"entity_type": "task", "entity_id": "TASK-REQ-1-001",
             "action": "supersede", "status": "pending"},
            {"entity_type": "case", "entity_id": "TC-REQ-1-L1-001",
             "action": "refresh", "status": "pending"},
        ],
        "approvals": [{"by": "bob", "decision": "approved"}],
        "applied_instances": [],
        "verified_at": None,
        "evidence": ["knowledge/pipeline/evidence/ambiguity.md"],
    }


def _run_record(project: Path, instance_id: str, stage: str, **ids: object) -> None:
    payload = {
        "schema_version": 1,
        "instance_id": instance_id,
        "engine": "dsh-sop",
        "template_id": f"tpl-{stage}",
        "template_version": 1,
        "stage": stage,
        "status": "succeeded",
        "params": {},
        "started_at": _now(),
        "finished_at": _now(),
    }
    payload.update(ids)
    _write(project / "knowledge" / "pipeline" / "runs" / f"{instance_id}.yaml", payload)


def _context(project: Path, **values: object) -> Path:
    path = project / "knowledge" / "pipeline" / "active" / "context.json"
    path.write_text(json.dumps({"requirement_id": "REQ-1", **values}), encoding="utf-8")
    return path


def test_dispatch_serializes_service_and_applies_ready(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml",
           _task("TASK-REQ-1-002", status="proposed", order=2,
                 deps=["TASK-REQ-1-001"], acs=["AC-2"]))
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-003.yaml",
           _task("TASK-REQ-1-003", service="web", order=1, acs=["AC-2"]))

    proc = _run_runtime(tmp_path, "dispatch", "--project-root", str(tmp_path), "--requirement", "REQ-1", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = _json(proc)
    assert [item["task_id"] for item in payload["ready"]] == [
        "TASK-REQ-1-001", "TASK-REQ-1-003",
    ]
    assert payload["service_queues"]["svc"] == ["TASK-REQ-1-001", "TASK-REQ-1-002"]

    proc = _run_runtime(tmp_path, "dispatch", "--project-root", str(tmp_path), "--requirement", "REQ-1", "--apply", "--json")
    assert proc.returncode == 0, proc.stderr
    task = yaml.safe_load((tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml").read_text())
    assert task["status"] == "ready"


def test_check_preconditions_rejects_locked_service(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "pipeline" / "locks.yaml", {
        "services": {"svc": {"instance_id": "INST-DEV-OTHER", "task_id": "TASK-REQ-1-009"}},
    })
    context = _context(tmp_path, stage="dev", instance_id="INST-DEV-20261213-001",
                       task_id="TASK-REQ-1-001", requirement_revision=1)
    proc = _run(tmp_path, "check-preconditions", "--stage", "dev",
                "--context", str(context), "--json")
    assert proc.returncode == 1
    payload = _json(proc)
    assert payload["passed"] is False
    assert any(item["code"] == "SERVICE_LOCKED" for item in payload["blockers"])


def test_gate_g3_detects_uncovered_ac_and_stale_case(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml",
           _case(acs=["AC-1"]))
    context = _context(tmp_path, stage="verify", instance_id="INST-VERIFY-20261213-001")
    proc = _run(tmp_path, "gate", "--gate", "G3", "--only", "coverage",
                "--context", str(context), "--json")
    assert proc.returncode == 1
    assert any(item["code"] == "AC_UNCOVERED" for item in _json(proc)["failures"])

    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-002.yaml",
           _case("TC-REQ-1-L1-002", acs=["AC-2"]))
    proc = _run(tmp_path, "gate", "--gate", "G3", "--only", "coverage",
                "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_apply_change_supersedes_task_and_refreshes_case(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml",
           _task("TASK-REQ-1-002", status="ready", order=2,
                 deps=["TASK-REQ-1-001"], acs=["AC-2"]))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml",
           _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())

    proc = _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--dry-run", "--json")
    assert proc.returncode == 0, proc.stderr
    assert _json(proc)["dry_run"] is True
    assert yaml.safe_load((tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml").read_text())["status"] == "approved"

    proc = _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json")
    assert proc.returncode == 0, proc.stderr
    change = yaml.safe_load((tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml").read_text())
    assert change["status"] == "applied"
    assert all(item["status"] == "done" for item in change["dispositions"])

    requirement = yaml.safe_load(
        (tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.yaml").read_text()
    )
    assert requirement["revision"] == 2
    assert requirement["acs"][0]["revision"] == 2
    assert requirement["change_open"] is True

    old = yaml.safe_load((tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml").read_text())
    assert old["status"] == "superseded"
    successor = yaml.safe_load((tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-003.yaml").read_text())
    assert successor["status"] == "proposed"
    assert successor["links"]["supersedes"] == "TASK-REQ-1-001"
    dependent = yaml.safe_load((tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml").read_text())
    assert dependent["depends_on"] == ["TASK-REQ-1-003"]

    case = yaml.safe_load((tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml").read_text())
    assert case["status"] == "stale"
    assert case["revision"] == 2


def test_gate_g4_requires_guard_proof(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml",
           _case(acs=["AC-1"]))
    _issue(tmp_path, proof=False)
    context = _context(tmp_path, stage="fix", instance_id="INST-FIX-20261213-001",
                       issue_id="ISS-20261213-001")
    proc = _run(tmp_path, "gate", "--gate", "G4", "--only", "guard",
                "--context", str(context), "--json")
    assert proc.returncode == 1
    assert any(item["code"] == "GUARD_PROOF_MISSING" for item in _json(proc)["failures"])

    _issue(tmp_path, proof=True)
    proc = _run(tmp_path, "gate", "--gate", "G4", "--only", "guard",
                "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_change_gate_requires_verified_and_cleared(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml",
           _change(status="verified"))
    context = _context(tmp_path, stage="change", instance_id="INST-CHANGE-20261213-001",
                       change_id="CHG-20261213-001")
    proc = _run(tmp_path, "gate", "--gate", "CHANGE",
                "--context", str(context), "--json")
    assert proc.returncode == 1
    codes = {item["code"] for item in _json(proc)["failures"]}
    assert "CHANGE_NO_VERIFIED_AT" in codes
    assert "CHANGE_DISPOSITION_PENDING" in codes


def test_gate_g5_passes_when_ready_and_release_complete(tmp_path: Path) -> None:
    _base_project(tmp_path)
    requirement_path = tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.yaml"
    requirement = yaml.safe_load(requirement_path.read_text())
    requirement["status"] = "release_ready"
    _write(requirement_path, requirement)
    for task_id, acs in (("TASK-REQ-1-001", ["AC-1"]), ("TASK-REQ-1-002", ["AC-2"])):
        _write(tmp_path / "knowledge" / "tasks" / f"{task_id}.yaml",
               _task(task_id, status="done", acs=acs))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-002.yaml",
           _case("TC-REQ-1-L1-002", acs=["AC-2"]))
    _write(tmp_path / "knowledge" / "releases" / "REL-20261213-001.yaml", {
        "schema_version": 1,
        "id": "REL-20261213-001",
        "requirement_ids": ["REQ-1"],
        "status": "planned",
        "version": "1.0.0",
        "approval": {"by": "bob", "at": _now()},
        "artifacts": {"tag": "v1.0.0", "repositories": []},
        "rollback": {"plan": "knowledge/releases/REL-20261213-001-rollback.md"},
        "ownership": {
            "creator": {"kind": "human", "id": "a"},
            "owner": {"kind": "human", "id": "b"},
            "executor": {"kind": "agent", "id": "c"},
        },
        "workload": {"estimate_hours": 1},
    })
    context = _context(tmp_path, stage="release", instance_id="INST-RELEASE-20261213-001",
                       release_id="REL-20261213-001", requirement_ids=["REQ-1"])
    proc = _run(tmp_path, "gate", "--gate", "G5", "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_dispatch_skips_done_tasks_and_is_idempotent(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml",
           _task("TASK-REQ-1-001", status="done"))
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml",
           _task("TASK-REQ-1-002", status="proposed", order=2, acs=["AC-2"]))
    proc = _run_runtime(tmp_path, "dispatch", "--project-root", str(tmp_path), "--requirement", "REQ-1", "--json")
    assert proc.returncode == 0, proc.stderr
    assert [item["task_id"] for item in _json(proc)["ready"]] == ["TASK-REQ-1-002"]


def test_apply_change_is_idempotent_and_writes_changelog(tmp_path: Path) -> None:
    _base_project(tmp_path)
    (tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.md").write_text(
        "# Coupon\n\n| AC | Story | Text | Layer |\n|---|---|---|---|\n"
        "| AC-1 | US-1 | negative total | UT |\n",
        encoding="utf-8",
    )
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    args = ("apply-change", "--change", "CHG-20261213-001",
            "--instance", "INST-CHANGE-20261213-001", "--json")
    assert _run(tmp_path, *args).returncode == 0
    assert _run(tmp_path, *args).returncode == 0
    change = yaml.safe_load((tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml").read_text())
    assert change["applied_instances"] == ["INST-CHANGE-20261213-001"]
    assert len(list((tmp_path / "knowledge" / "tasks").glob("TASK-REQ-1-*.yaml"))) == 2
    md = (tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.md").read_text()
    assert "## Change Log" in md
    assert "CHG-20261213-001" in md


def test_check_preconditions_missing_entity_is_a_blocker(tmp_path: Path) -> None:
    _base_project(tmp_path)
    context = _context(tmp_path, stage="dev", instance_id="INST-DEV-20261213-001",
                       task_id="TASK-REQ-1-999", requirement_revision=1)
    proc = _run(tmp_path, "check-preconditions", "--stage", "dev",
                "--context", str(context), "--json")
    assert proc.returncode == 1
    assert any(item["code"] == "TASK_NOT_FOUND" for item in _json(proc)["blockers"])


def test_check_change_apply_passes_after_apply(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    context = _context(tmp_path, stage="change", instance_id="INST-CHANGE-20261213-001",
                       change_id="CHG-20261213-001")
    proc = _run(tmp_path, "check-change-apply", "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_check_release_readiness_reports_unfinished_task(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    context = _context(tmp_path, stage="release", instance_id="INST-RELEASE-20261213-001",
                       release_id="REL-20261213-001", requirement_ids=["REQ-1"])
    proc = _run(tmp_path, "check-release-readiness", "--context", str(context), "--json")
    assert proc.returncode == 1
    assert any(item["code"] == "TASKS_UNFINISHED" for item in _json(proc)["blockers"])


def test_gate_only_writes_separate_class_files(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    context = _context(tmp_path, stage="verify", instance_id="INST-VERIFY-20261213-001")
    fail = _run(tmp_path, "gate", "--gate", "G3", "--only", "coverage",
                "--context", str(context), "--json")
    assert fail.returncode == 1
    passed = _run(tmp_path, "gate", "--gate", "G3", "--only", "freshness",
                  "--context", str(context), "--json")
    assert passed.returncode == 0, passed.stdout
    runs = tmp_path / "knowledge" / "pipeline" / "runs"
    assert (runs / "INST-VERIFY-20261213-001.G3.coverage.gate.yaml").is_file()
    assert (runs / "INST-VERIFY-20261213-001.G3.freshness.gate.yaml").is_file()
    coverage = yaml.safe_load(
        (runs / "INST-VERIFY-20261213-001.G3.coverage.gate.yaml").read_text()
    )
    assert coverage["status"] == "FAIL"


def test_apply_change_preserves_dict_dependencies(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    dependent = _task("TASK-REQ-1-002", status="proposed", order=2, acs=["AC-2"])
    dependent["depends_on"] = [
        {"task_id": "TASK-REQ-1-001", "type": "DATA", "blocking": True, "reason": "schema"}
    ]
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml", dependent)
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    rewritten = yaml.safe_load(
        (tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml").read_text()
    )
    assert rewritten["depends_on"] == [
        {"task_id": "TASK-REQ-1-003", "type": "DATA", "blocking": True, "reason": "schema"}
    ]


def test_dispatch_respects_service_order_over_priority(tmp_path: Path) -> None:
    _base_project(tmp_path)
    first = _task("TASK-REQ-1-001", status="ready", order=1)
    first["priority"] = "P1"
    second = _task("TASK-REQ-1-002", status="proposed", order=2, acs=["AC-2"])
    second["priority"] = "P0"
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", first)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-002.yaml", second)
    proc = _run_runtime(tmp_path, "dispatch", "--project-root", str(tmp_path), "--requirement", "REQ-1", "--json")
    assert proc.returncode == 0, proc.stderr
    assert [item["task_id"] for item in _json(proc)["ready"]] == ["TASK-REQ-1-001"]


def test_verify_change_closes_loop_and_change_gate_passes(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    context = _context(tmp_path, stage="change", instance_id="INST-CHANGE-20261213-001",
                       change_id="CHG-20261213-001")
    _run_record(tmp_path, "INST-DESIGN-20261213-001", "design",
                requirement_id="REQ-1", change_id="CHG-20261213-001")
    _run_record(tmp_path, "INST-DEV-20261213-001", "dev",
                requirement_id="REQ-1", task_id="TASK-REQ-1-002",
                change_id="CHG-20261213-001")
    _run_record(tmp_path, "INST-VERIFY-20261213-001", "verify",
                requirement_id="REQ-1", change_id="CHG-20261213-001")
    assert _run(tmp_path, "verify-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    requirement = yaml.safe_load(
        (tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.yaml").read_text()
    )
    assert requirement["change_open"] is False
    proc = _run(tmp_path, "gate", "--gate", "CHANGE", "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_verify_preconditions_follow_superseded_successor(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    context = _context(tmp_path, stage="verify", instance_id="INST-VERIFY-20261213-001")
    blocked = _run(tmp_path, "check-preconditions", "--stage", "verify",
                   "--context", str(context), "--json")
    assert blocked.returncode == 1
    assert any(item["code"] == "TASKS_UNFINISHED" for item in _json(blocked)["blockers"])

    successor_path = next(
        path for path in (tmp_path / "knowledge" / "tasks").glob("TASK-REQ-1-*.yaml")
        if yaml.safe_load(path.read_text()).get("status") == "proposed"
    )
    successor = yaml.safe_load(successor_path.read_text())
    successor["status"] = "done"
    _write(successor_path, successor)
    passed = _run(tmp_path, "check-preconditions", "--stage", "verify",
                  "--context", str(context), "--json")
    assert passed.returncode == 0, passed.stdout


def test_apply_change_recovers_without_duplicate_successor(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    # Simulate a crash after entity writes but before the change record was
    # finalized: reset the CHG to approved/pending while the successor exists.
    change_path = tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml"
    change = yaml.safe_load(change_path.read_text())
    change["status"] = "approved"
    for item in change["dispositions"]:
        item["status"] = "pending"
        item.pop("successor_id", None)
    change["applied_instances"] = []
    _write(change_path, change)

    proc = _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json")
    assert proc.returncode == 0, proc.stdout
    task_ids = sorted(path.stem for path in (tmp_path / "knowledge" / "tasks").glob("TASK-REQ-1-*.yaml"))
    assert task_ids == ["TASK-REQ-1-001", "TASK-REQ-1-002"]
    case = yaml.safe_load(
        (tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml").read_text()
    )
    assert case["revision"] == 2


def test_g5_passes_after_change_successor_done(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "tasks" / "TASK-REQ-1-001.yaml", _task("TASK-REQ-1-001"))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml", _case(acs=["AC-1"]))
    _write(tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-002.yaml",
           _case("TC-REQ-1-L1-002", acs=["AC-2"]))
    _write(tmp_path / "knowledge" / "changes" / "CHG-20261213-001.yaml", _change())
    assert _run(tmp_path, "apply-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    successor_path = next(
        path for path in (tmp_path / "knowledge" / "tasks").glob("TASK-REQ-1-*.yaml")
        if yaml.safe_load(path.read_text()).get("status") == "proposed"
    )
    successor = yaml.safe_load(successor_path.read_text())
    successor["status"] = "done"
    _write(successor_path, successor)

    case_path = tmp_path / "knowledge" / "test-cases" / "TC-REQ-1-L1-001.yaml"
    case = yaml.safe_load(case_path.read_text())
    case["status"] = "active"
    case["last_run"].update({"result": "pass", "ac_revision": 2,
                             "ac_revisions": {"AC-1": 2}, "at": _now()})
    _write(case_path, case)

    requirement_path = tmp_path / "knowledge" / "requirements" / "REQ-1" / "requirement.yaml"
    requirement = yaml.safe_load(requirement_path.read_text())
    requirement["status"] = "release_ready"
    _write(requirement_path, requirement)
    _run_record(tmp_path, "INST-DESIGN-20261213-001", "design",
                requirement_id="REQ-1", change_id="CHG-20261213-001")
    _run_record(tmp_path, "INST-VERIFY-20261213-001", "verify",
                requirement_id="REQ-1", change_id="CHG-20261213-001")
    assert _run(tmp_path, "verify-change", "--change", "CHG-20261213-001",
                "--instance", "INST-CHANGE-20261213-001", "--json").returncode == 0
    _write(tmp_path / "knowledge" / "releases" / "REL-20261213-001.yaml", {
        "schema_version": 1, "id": "REL-20261213-001", "requirement_ids": ["REQ-1"],
        "status": "planned", "version": "1.0.0",
        "approval": {"by": "bob", "at": _now()},
        "artifacts": {"tag": "v1.0.0", "repositories": []},
        "rollback": {"plan": "knowledge/releases/REL-20261213-001-rollback.md"},
        "ownership": {"creator": {"kind": "human", "id": "a"},
                      "owner": {"kind": "human", "id": "b"},
                      "executor": {"kind": "agent", "id": "c"}},
        "workload": {"estimate_hours": 1},
    })
    context = _context(tmp_path, stage="release", instance_id="INST-RELEASE-20261213-001",
                       release_id="REL-20261213-001", requirement_ids=["REQ-1"])
    proc = _run(tmp_path, "gate", "--gate", "G5", "--context", str(context), "--json")
    assert proc.returncode == 0, proc.stdout


def test_register_run_and_close_run_update_registry_and_locks(tmp_path: Path) -> None:
    _base_project(tmp_path)
    _write(tmp_path / "knowledge" / "pipeline" / "locks.yaml", {
        "services": {"svc": {"instance_id": "INST-DEV-20261216-001"}},
    })
    proc = _run_runtime(tmp_path, "next-instance-id", "--project-root", str(tmp_path), "--stage", "dev", "--date", "20261216", "--json")
    assert proc.returncode == 0
    assert _json(proc)["instance_id"] == "INST-DEV-20261216-001"

    proc = _run_runtime(
        tmp_path, "register-run",
        "--project-root", str(tmp_path),
        "--instance", "INST-DEV-20261216-001", "--engine-run", "engine-123",
        "--template", "sw-develop", "--template-version", "1", "--stage", "dev",
        "--requirement", "REQ-1", "--task", "TASK-REQ-1-001", "--json",
    )
    assert proc.returncode == 0, proc.stderr
    record = yaml.safe_load(
        (tmp_path / "knowledge" / "pipeline" / "runs" / "INST-DEV-20261216-001.yaml").read_text()
    )
    assert record["engine_run_id"] == "engine-123"
    assert record["status"] == "queued"

    proc = _run_runtime(
        tmp_path, "close-run", "--project-root", str(tmp_path),
        "--instance", "INST-DEV-20261216-001",
        "--status", "succeeded", "--gate", "G2", "--gate-status", "PASS", "--json",
    )
    assert proc.returncode == 0, proc.stderr
    record = yaml.safe_load(
        (tmp_path / "knowledge" / "pipeline" / "runs" / "INST-DEV-20261216-001.yaml").read_text()
    )
    assert record["status"] == "succeeded"
    assert record["gate_results"][0]["gate"] == "G2"
    assert "svc" not in yaml.safe_load(
        (tmp_path / "knowledge" / "pipeline" / "locks.yaml").read_text()
    )["services"]
