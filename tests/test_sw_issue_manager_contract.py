from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "sw-issue-manager" / "SKILL.md"
SCHEMA = ROOT / "skills" / "sw-issue-manager" / "references" / "issue-schema.md"
POLICY = ROOT / "skills" / "sw-issue-manager" / "references" / "guard-policy.md"
SCRIPT = ROOT / "skills" / "sw-issue-manager" / "scripts" / "issue.py"

SPEC = importlib.util.spec_from_file_location("harness_issue", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
issue = importlib.util.module_from_spec(SPEC)
sys.modules["harness_issue"] = issue
SPEC.loader.exec_module(issue)


def _workspace(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    requirement = project / "knowledge" / "requirements" / "REQ-20261213-001"
    (project / "knowledge" / "test-cases").mkdir(parents=True)
    requirement.mkdir(parents=True)
    (project / "knowledge" / "evidence").mkdir(parents=True)
    (project / "knowledge" / "requirements-tracker.yaml").write_text(
        yaml.safe_dump(
            {
                "requirements": [
                    {
                        "id": "REQ-20261213-001",
                        "title": "Demo",
                        "current_phase": "test",
                        "status": "active",
                        "phases": {},
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (requirement / "requirement.md").write_text(
        "| ID | 关联 US | 标准 | 验证方式 |\n"
        "|----|---------|------|---------|\n"
        "| AC-1 | US-1 | 拒绝负数金额 | 自动化 |\n",
        encoding="utf-8",
    )
    (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L1-001.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "id": "TC-REQ-20261213-001-L1-001",
                "requirement_id": "REQ-20261213-001",
                "ac_ids": ["AC-1"],
                "layer": "L1_UT",
                "service_id": "order-service",
                "title": "拒绝负数金额",
                "status": "active",
                "asset": {
                    "test_file": "tests/unit/test_order.py",
                    "test_method": "test_reject_negative",
                },
                "guards": [],
                "last_run": {"at": None, "result": "not_run", "evidence": None},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    for name in ("rca.md", "fix.log", "before.log", "after.log", "lesson.md"):
        (project / "knowledge" / "evidence" / name).write_text("evidence\n", encoding="utf-8")
    return project


def _new(project: Path, *extra: str) -> int:
    return issue.main([
        "--project-root", str(project), "new",
        "--title", "负数金额仍可下单",
        "--requirement", "REQ-20261213-001",
        "--service", "order-service",
        "--severity", "P1",
        "--source", "iteration-test",
        "--ac", "AC-1",
        "--case", "TC-REQ-20261213-001-L1-001",
        "--evidence", "knowledge/evidence/before.log",
        *extra,
    ])


def _issue_id(project: Path) -> str:
    return sorted(
        path.name for path in (project / "knowledge" / "issues").glob("ISS-*")
    )[-1]


def _pass_guard_run(project: Path) -> None:
    path = project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L1-001.yaml"
    case = yaml.safe_load(path.read_text(encoding="utf-8"))
    case["last_run"] = {
        "at": "2026-12-13T09:05:00+00:00",
        "result": "pass",
        "evidence": "knowledge/evidence/after.log",
    }
    path.write_text(yaml.safe_dump(case, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")


def _advance_to_guard(project: Path, issue_id: str) -> None:
    assert issue.main(["--project-root", str(project), "triage", "--id", issue_id,
                       "--escaped-from", "L2_API", "--root-cause-class",
                       "missing_branch_guard", "--component", "price",
                       "--error-class", "NegativeAmount",
                       "--message", "amount must be positive"]) == 0
    assert issue.main(["--project-root", str(project), "rca", "--id", issue_id,
                       "--summary", "缺少符号校验",
                       "--evidence", "knowledge/evidence/rca.md"]) == 0
    assert issue.main(["--project-root", str(project), "fix", "--id", issue_id,
                       "--commit", "abc123", "--summary", "补校验",
                       "--evidence", "knowledge/evidence/fix.log"]) == 0


def test_issue_skill_declares_contract_and_dependencies() -> None:
    content = SKILL.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["metadata"]["version"] == "1.0.0"
    names = {item["name"] for item in frontmatter["metadata"]["external_dependencies"]}
    assert {"issue.py", "PyYAML", "sw-traceability"} <= names
    for section in (
        "## Input Contract",
        "## External Dependency Metadata",
        "## Output Contract",
        "## Acceptance Criteria",
    ):
        assert section in content


def test_issue_schema_and_guard_policy_are_documented() -> None:
    schema = SCHEMA.read_text(encoding="utf-8")
    policy = POLICY.read_text(encoding="utf-8")

    for status in ("reported", "triaged", "rca_confirmed", "fix_verified",
                   "guard_bound", "closed"):
        assert status in schema
    assert "escaped_from" in schema
    assert "fingerprint" in schema
    assert "fails_before" in policy
    assert "passes_after" in policy
    assert "最低层" in policy


def test_full_lifecycle_binds_guard_and_closes(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    capsys.readouterr()
    issue_id = _issue_id(project)

    _advance_to_guard(project, issue_id)
    assert issue.main(["--project-root", str(project), "guard", "--id", issue_id,
                       "--case", "TC-REQ-20261213-001-L1-001",
                       "--fails-before", "knowledge/evidence/before.log",
                       "--passes-after", "knowledge/evidence/after.log"]) == 0
    _pass_guard_run(project)
    assert issue.main(["--project-root", str(project), "close", "--id", issue_id,
                       "--knowledge", "knowledge/evidence/lesson.md"]) == 0

    record = yaml.safe_load(
        (project / "knowledge" / "issues" / issue_id / "issue.yaml").read_text(encoding="utf-8")
    )
    assert record["status"] == "closed"
    assert record["guards"] == ["TC-REQ-20261213-001-L1-001"]
    assert record["guard_proof"]["fails_before"].endswith("before.log")

    bound = yaml.safe_load(
        (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L1-001.yaml")
        .read_text(encoding="utf-8")
    )
    assert bound["guards"] == [issue_id]

    tracker = yaml.safe_load(
        (project / "knowledge" / "requirements-tracker.yaml").read_text(encoding="utf-8")
    )
    assert tracker["requirements"][0]["verification"]["open_issues"] == 0

    capsys.readouterr()
    assert issue.main(["--project-root", str(project), "check"]) == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["passed"] is True


def test_guard_requires_both_proofs(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    capsys.readouterr()
    issue_id = _issue_id(project)
    _advance_to_guard(project, issue_id)

    assert issue.main(["--project-root", str(project), "guard", "--id", issue_id,
                       "--case", "TC-REQ-20261213-001-L1-001",
                       "--fails-before", "knowledge/evidence/missing.log",
                       "--passes-after", "knowledge/evidence/after.log"]) == 2
    record = yaml.safe_load(
        (project / "knowledge" / "issues" / issue_id / "issue.yaml").read_text(encoding="utf-8")
    )
    assert record["status"] == "fix_verified"


def test_unknown_ac_is_rejected(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert issue.main([
        "--project-root", str(project), "new",
        "--title", "x", "--requirement", "REQ-20261213-001",
        "--service", "order-service", "--severity", "P1",
        "--source", "iteration-test", "--ac", "AC-99",
    ]) == 2
    capsys.readouterr()
    assert not list((project / "knowledge" / "issues").glob("ISS-*"))


def test_recurrence_is_detected_by_fingerprint(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    first = _issue_id(project)
    assert issue.main(["--project-root", str(project), "triage", "--id", first,
                       "--escaped-from", "L2_API", "--root-cause-class", "logic",
                       "--component", "price", "--error-class", "NegativeAmount",
                       "--message", "amount must be positive"]) == 0

    assert _new(project) == 0
    second = _issue_id(project)
    assert issue.main(["--project-root", str(project), "triage", "--id", second,
                       "--escaped-from", "L2_API", "--root-cause-class", "logic",
                       "--component", "price", "--error-class", "NegativeAmount",
                       "--message", "amount must be positive"]) == 0
    record = yaml.safe_load(
        (project / "knowledge" / "issues" / second / "issue.yaml").read_text(encoding="utf-8")
    )
    assert record["recurrence_of"] == first
    capsys.readouterr()


def test_check_flags_closed_issue_without_guard(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    issue_id = _issue_id(project)
    path = project / "knowledge" / "issues" / issue_id / "issue.yaml"
    record = yaml.safe_load(path.read_text(encoding="utf-8"))
    record["status"] = "closed"
    path.write_text(yaml.safe_dump(record, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")

    capsys.readouterr()
    assert issue.main(["--project-root", str(project), "check"]) == 1
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["passed"] is False
    assert any("without a guard" in item for item in payload["problems"])


def test_guard_accepts_verified_proof_json(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    issue_id = _issue_id(project)
    _advance_to_guard(project, issue_id)
    (project / "knowledge" / "evidence" / "proof.json").write_text(
        json.dumps({
            "verified": True,
            "case_id": "TC-REQ-20261213-001-L1-001",
            "guard_proof": {
                "fails_before": "knowledge/evidence/before.log",
                "passes_after": "knowledge/evidence/after.log",
            },
        }),
        encoding="utf-8",
    )
    assert issue.main(["--project-root", str(project), "guard", "--id", issue_id,
                       "--case", "TC-REQ-20261213-001-L1-001",
                       "--proof-json", "knowledge/evidence/proof.json"]) == 0
    record = yaml.safe_load(
        (project / "knowledge" / "issues" / issue_id / "issue.yaml").read_text(encoding="utf-8")
    )
    assert record["status"] == "guard_bound"
    assert record["guard_proof"]["fails_before"].endswith("before.log")


def test_guard_rejects_unverified_proof_json(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    issue_id = _issue_id(project)
    _advance_to_guard(project, issue_id)
    (project / "knowledge" / "evidence" / "proof.json").write_text(
        json.dumps({"verified": False}), encoding="utf-8"
    )
    assert issue.main(["--project-root", str(project), "guard", "--id", issue_id,
                       "--case", "TC-REQ-20261213-001-L1-001",
                       "--proof-json", "knowledge/evidence/proof.json"]) == 2


def test_close_requires_a_passing_guard_run(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert _new(project) == 0
    issue_id = _issue_id(project)
    _advance_to_guard(project, issue_id)
    assert issue.main(["--project-root", str(project), "guard", "--id", issue_id,
                       "--case", "TC-REQ-20261213-001-L1-001",
                       "--fails-before", "knowledge/evidence/before.log",
                       "--passes-after", "knowledge/evidence/after.log"]) == 0

    assert issue.main(["--project-root", str(project), "close", "--id", issue_id,
                       "--knowledge", "knowledge/evidence/lesson.md"]) == 2
    record = yaml.safe_load(
        (project / "knowledge" / "issues" / issue_id / "issue.yaml").read_text(encoding="utf-8")
    )
    assert record["status"] == "guard_bound"
