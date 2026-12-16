from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from closed_loop import changes as change
from closed_loop import control
from closed_loop.cli import main as cli_main


REQ_ID = "REQ-20261216-001"
CHG_ID = "CHG-20261216-001"
TASK_ID = "TASK-REQ-20261216-001-001"
CASE_ID = "TC-REQ-20261216-001-L1-001"
EVIDENCE = "knowledge/evidence/change.md"


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _workspace(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    requirement = project / "knowledge" / "requirements" / REQ_ID
    for directory in ("tasks", "test-cases", "changes", "issues"):
        (project / "knowledge" / directory).mkdir(parents=True, exist_ok=True)
    requirement.mkdir(parents=True, exist_ok=True)
    (project / "knowledge" / "evidence").mkdir(parents=True, exist_ok=True)
    (project / EVIDENCE).write_text("change evidence\n", encoding="utf-8")
    _write(
        requirement / "requirement.yaml",
        {
            "schema_version": 1,
            "id": REQ_ID,
            "title": "Coupon authorization",
            "revision": 1,
            "status": "in_dev",
            "priority": "P1",
            "service_scope": ["order-service"],
            "acs": [
                {
                    "id": "AC-1",
                    "text": "authorized users can create coupons",
                    "priority": "P1",
                    "layers": ["L1_UT"],
                    "status": "active",
                    "revision": 1,
                }
            ],
            "ownership": {
                "creator": {"kind": "human", "id": "alice"},
                "owner": {"kind": "human", "id": "bob"},
                "executor": {"kind": "agent", "id": "sw-change-propagator"},
            },
            "workload": {"estimate_hours": 2},
        },
    )
    _write(
        project / "knowledge" / "tasks" / f"{TASK_ID}.yaml",
        {
            "schema_version": 1,
            "id": TASK_ID,
            "requirement_id": REQ_ID,
            "title": "coupon endpoint",
            "status": "ready",
            "validity": "valid",
            "revision": 1,
            "service_id": "order-service",
        },
    )
    _write(
        project / "knowledge" / "test-cases" / f"{CASE_ID}.yaml",
        {
            "schema_version": 1,
            "id": CASE_ID,
            "requirement_id": REQ_ID,
            "ac_ids": ["AC-1"],
            "layer": "L1_UT",
            "service_id": "order-service",
            "title": "coupon endpoint",
            "status": "active",
            "revision": 1,
            "last_run": {"result": "not_run"},
        },
    )
    return project


def _new(project: Path, **overrides: object) -> Path:
    options: dict[str, object] = {
        "requirement_id": REQ_ID,
        "change_type": "scope_change",
        "summary": "Add authorization checks",
        "evidence": [EVIDENCE],
        "change_id": CHG_ID,
    }
    options.update(overrides)
    return change.new_change(project, **options)


def _impact() -> dict:
    return {
        "affected": {
            "acs": ["AC-1"],
            "tasks": [TASK_ID],
            "cases": [CASE_ID],
            "designs": [],
            "issues": [],
            "services": ["order-service"],
        },
        "dispositions": [
            {"entity_type": "task", "entity_id": TASK_ID, "action": "refresh"},
            {"entity_type": "case", "entity_id": CASE_ID, "action": "refresh"},
        ],
    }


def _impact_file(tmp_path: Path, data: dict | None = None) -> Path:
    path = tmp_path / "impact.yaml"
    _write(path, data if data is not None else _impact())
    return path


def _record(project: Path) -> dict:
    return yaml.safe_load(
        (project / "knowledge" / "changes" / f"{CHG_ID}.yaml").read_text(encoding="utf-8")
    )


def test_new_change_creates_proposed_record_with_required_fields(tmp_path: Path) -> None:
    project = _workspace(tmp_path)

    path = _new(project)

    assert path.is_file()
    record = _record(project)
    assert record["id"] == CHG_ID
    assert record["status"] == "proposed"
    assert record["type"] == "scope_change"
    assert record["evidence"] == [{"path": EVIDENCE}]
    assert record["ownership"]["owner"] == {"kind": "human", "id": "bob"}
    assert record["affected"] == {}
    assert change.check_change(project, CHG_ID)["passed"] is True


def test_new_change_requires_evidence_and_a_known_requirement(tmp_path: Path) -> None:
    project = _workspace(tmp_path)

    with pytest.raises(change.ChangeError, match="evidence"):
        _new(project, evidence=[])
    with pytest.raises(Exception, match="requirement not found"):
        _new(project, requirement_id="REQ-20261216-999")


def test_new_change_rejects_a_missing_owner_when_requirement_has_none(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    requirement_path = project / "knowledge" / "requirements" / REQ_ID / "requirement.yaml"
    requirement = yaml.safe_load(requirement_path.read_text(encoding="utf-8"))
    requirement.pop("ownership")
    requirement_path.write_text(
        yaml.safe_dump(requirement, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    with pytest.raises(change.ChangeError, match="owner"):
        _new(project)


def test_assess_merges_impact_and_validates_disposition_coverage(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project)

    result = change.assess_change(project, CHG_ID, _impact_file(tmp_path))

    record = _record(project)
    assert result["dispositions"] == 2
    assert record["affected"]["tasks"] == [TASK_ID]
    assert [item["sequence"] for item in record["dispositions"]] == [1, 2]
    assert all(item["status"] == "pending" for item in record["dispositions"])
    assert change.check_change(project, CHG_ID)["passed"] is True


def test_assess_rejects_missing_disposition_for_affected_entity(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project)
    impact = _impact()
    impact["dispositions"] = [impact["dispositions"][0]]

    with pytest.raises(change.ChangeError, match="has no disposition"):
        change.assess_change(project, CHG_ID, _impact_file(tmp_path, impact))


def test_assess_rejects_unknown_entity_and_unknown_ac(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project)
    impact = _impact()
    impact["affected"]["tasks"] = ["TASK-UNKNOWN"]
    impact["dispositions"] = [
        {"entity_type": "task", "entity_id": "TASK-UNKNOWN", "action": "refresh"},
        {"entity_type": "case", "entity_id": CASE_ID, "action": "refresh"},
    ]
    with pytest.raises(change.ChangeError, match="affected task"):
        change.assess_change(project, CHG_ID, _impact_file(tmp_path, impact))

    impact = _impact()
    impact["affected"]["acs"] = ["AC-99"]
    with pytest.raises(change.ChangeError, match="AC not found"):
        change.assess_change(project, CHG_ID, _impact_file(tmp_path, impact))


def test_approve_requires_complete_closure_and_records_decision(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project, affected={"tasks": [TASK_ID], "cases": [CASE_ID]})

    with pytest.raises(change.ChangeError, match="not ready for approval"):
        change.record_approval(project, CHG_ID, by="bob", reason="reviewed")

    change.assess_change(project, CHG_ID, _impact_file(tmp_path))
    result = change.record_approval(project, CHG_ID, by="bob", reason="reviewed")

    record = _record(project)
    assert result["status"] == "approved"
    assert record["status"] == "approved"
    assert record["approvals"][-1]["by"] == "bob"
    assert record["approvals"][-1]["decision"] == "approved"
    assert change.check_change(project, CHG_ID)["passed"] is True


def test_reject_records_reason_and_requires_a_reason(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project)

    with pytest.raises(change.ChangeError, match="requires --reason"):
        change.record_approval(project, CHG_ID, by="bob", reject=True)

    result = change.record_approval(
        project, CHG_ID, by="bob", reason="scope split into a new requirement", reject=True
    )
    assert result["status"] == "rejected"
    assert _record(project)["approvals"][-1]["decision"] == "rejected"


def test_check_flags_incomplete_closure(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _new(project, affected={"tasks": [TASK_ID]})

    result = change.check_change(project, CHG_ID)

    assert result["passed"] is False
    assert any("has no disposition" in error for error in result["errors"])


def test_cli_runs_change_lifecycle(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)

    assert cli_main(
        [
            "change",
            "new",
            "--project-root",
            str(project),
            "--requirement",
            REQ_ID,
            "--type",
            "scope_change",
            "--summary",
            "Add authorization checks",
            "--evidence",
            EVIDENCE,
            "--change-id",
            CHG_ID,
        ]
    ) == 0
    created = capsys.readouterr().out
    assert CHG_ID in created

    impact_path = _impact_file(tmp_path)
    assert cli_main(
        [
            "change",
            "assess",
            "--project-root",
            str(project),
            "--change",
            CHG_ID,
            "--impact",
            str(impact_path),
        ]
    ) == 0
    capsys.readouterr()

    assert cli_main(
        [
            "change",
            "approve",
            "--project-root",
            str(project),
            "--change",
            CHG_ID,
            "--by",
            "bob",
            "--reason",
            "reviewed",
        ]
    ) == 0
    capsys.readouterr()

    assert cli_main(
        ["change", "check", "--project-root", str(project), "--change", CHG_ID]
    ) == 0
    assert '"passed": true' in capsys.readouterr().out


def test_approved_change_can_be_applied_by_control_dry_run(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _new(project, affected={"tasks": [TASK_ID], "cases": [CASE_ID]})
    change.assess_change(project, CHG_ID, _impact_file(tmp_path))
    change.record_approval(project, CHG_ID, by="bob", reason="reviewed")

    code = control.main(
        [
            "--project-root",
            str(project),
            "apply-change",
            "--change",
            CHG_ID,
            "--instance",
            "INST-CHANGE-20261216-001",
            "--dry-run",
            "--json",
        ]
    )

    assert code == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["passed"] is True
    assert _record(project)["status"] == "approved"
