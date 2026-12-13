from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "sw-issue-manager" / "scripts" / "guard_proof.py"

SPEC = importlib.util.spec_from_file_location("harness_guard_proof", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
guard_proof = importlib.util.module_from_spec(SPEC)
sys.modules["harness_guard_proof"] = guard_proof
SPEC.loader.exec_module(guard_proof)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=guard@example.com", "-c", "user.name=Guard",
         "commit", "-q", "-m", message)


def _write_knowledge(project: Path, fix: str, *, layer: str = "L1_UT") -> None:
    requirement = project / "knowledge" / "requirements" / "REQ-1"
    requirement.mkdir(parents=True)
    (requirement / "requirement.md").write_text(
        "| AC-1 | US-1 | add works | 自动化 |\n", encoding="utf-8"
    )
    tracker = project / "knowledge" / "requirements-tracker.yaml"
    tracker.write_text(
        yaml.safe_dump({"requirements": [{"id": "REQ-1", "title": "x", "phases": {}}]},
                       sort_keys=False),
        encoding="utf-8",
    )
    cases = project / "knowledge" / "test-cases"
    cases.mkdir(parents=True)
    case = {
        "schema_version": 1,
        "id": "TC-REQ-1-L1-001",
        "requirement_id": "REQ-1",
        "ac_ids": ["AC-1"],
        "layer": layer,
        "service_id": "svc",
        "title": "add",
        "status": "active",
        "asset": {"test_file": "tests/test_math.py", "test_method": "test_add"},
        "guards": ["ISS-20261213-001"],
        "last_run": {"at": None, "result": "not_run"},
    }
    (cases / "TC-REQ-1-L1-001.yaml").write_text(
        yaml.safe_dump(case, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    issue_dir = project / "knowledge" / "issues" / "ISS-20261213-001"
    issue_dir.mkdir(parents=True)
    (issue_dir / "issue.yaml").write_text(
        yaml.safe_dump({
            "schema_version": 1,
            "id": "ISS-20261213-001",
            "title": "add wrong",
            "status": "fix_verified",
            "severity": "P1",
            "source": "iteration-test",
            "requirement_id": "REQ-1",
            "ac_ids": ["AC-1"],
            "service_id": "svc",
            "escaped_from": "L1_UT",
            "root_cause_class": "logic",
            "fingerprint": "abc",
            "guards": [],
            "fix": {"commit": fix},
            "created_at": "x",
            "updated_at": "x",
        }, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _workspace(tmp_path: Path, *, correct_at_parent: bool = False) -> tuple[Path, str]:
    project = tmp_path / "project"
    repo = project / "services" / "svc"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    body = "a + b" if correct_at_parent else "a - b"
    (repo / "mathx.py").write_text(f"def add(a, b):\n    return {body}\n", encoding="utf-8")
    _commit(repo, "feature")
    if not correct_at_parent:
        (repo / "mathx.py").write_text("def add(a, b):\n    return a + b\n",
                                       encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_math.py").write_text(
        "from mathx import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    _commit(repo, "fix")
    fix = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    _write_knowledge(project, fix)
    return project, fix


def _command() -> str:
    return f"{sys.executable} -m pytest {{file}}::{{method}} -q"


def test_guard_proof_captures_fails_before_and_passes_after(tmp_path: Path) -> None:
    project, fix = _workspace(tmp_path)

    result = guard_proof.prove(
        project, "ISS-20261213-001", "TC-REQ-1-L1-001", fix, _command(),
        require_failure_pattern="assert",
    )

    assert result["verified"] is True
    assert result["before"]["exit_code"] != 0
    assert result["before"]["expected_failure"] is True
    assert result["after"]["exit_code"] == 0
    assert (project / result["guard_proof"]["fails_before"]).is_file()
    assert (project / result["guard_proof"]["passes_after"]).is_file()
    assert result["parent_commit"] != result["fix_commit"]
    assert not (project / ".worktree" / "guard-ISS-20261213-001-before").exists()
    assert not (project / ".worktree" / "guard-ISS-20261213-001-after").exists()


def test_guard_proof_rejects_a_case_that_passes_before_the_fix(tmp_path: Path) -> None:
    project, fix = _workspace(tmp_path, correct_at_parent=True)

    result = guard_proof.prove(
        project, "ISS-20261213-001", "TC-REQ-1-L1-001", fix, _command(),
    )

    assert result["verified"] is False
    assert "did not fail" in result["error"]
    assert not (project / ".worktree" / "guard-ISS-20261213-001-before").exists()


def test_guard_proof_rejects_l3_cases(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _write_knowledge(project, "deadbeef", layer="L3_UI")

    try:
        guard_proof.prove(project, "ISS-20261213-001", "TC-REQ-1-L1-001",
                          "deadbeef", "true")
    except guard_proof.GuardError as exc:
        assert "L3" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("L3 guard must be rejected")


def test_collection_error_is_not_treated_as_a_guard_failure(tmp_path: Path) -> None:
    project, fix = _workspace(tmp_path)

    result = guard_proof.prove(
        project, "ISS-20261213-001", "TC-REQ-1-L1-001", fix,
        "echo 'no tests ran'; exit 5",
    )

    assert result["verified"] is False
    assert "collection" in result["error"]
    assert result["before"]["collection_error"] is True
