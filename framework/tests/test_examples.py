from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml


FRAMEWORK_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = FRAMEWORK_ROOT / "examples" / "book-reservation"


def _load(path: Path) -> object:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _run_example(example: Path, output: Path, *, env: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, str(example / "run_example.py"), "--output", str(output)],
        capture_output=True,
        text=True,
        env=env,
    )


def test_example_definitions_validate_with_kernel() -> None:
    from closed_loop.definitions import (
        load_bindings,
        load_capabilities,
        load_rule_packs,
        load_workflows,
    )
    from closed_loop.workflow import validate_workflow

    flow = load_workflows(EXAMPLE / "definitions" / "flows")["book-reservation@1"]
    capabilities = load_capabilities(EXAMPLE / "definitions" / "capabilities.yaml")
    for filename in ("bindings.demo.yaml", "bindings.skills.yaml"):
        bindings = load_bindings(EXAMPLE / "definitions" / filename)
        assert bindings
        assert validate_workflow(flow, capabilities, bindings) == []

    rule_packs = load_rule_packs(EXAMPLE / "definitions" / "rules.yaml")
    assert set(rule_packs) == {
        "book-reservation.requirements@1",
        "book-reservation.design@1",
    }
    policy = _load(EXAMPLE / "definitions" / "policy.yaml")
    assert isinstance(policy, dict)
    assert set(flow.gates) <= set(policy["gates"])
    for gate in policy["gates"].values():
        assert gate["owner"] in capabilities


def test_example_runs_end_to_end(tmp_path: Path) -> None:
    output = tmp_path / "work"
    completed = _run_example(EXAMPLE, output)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "EXAMPLE PASS" in completed.stdout
    assert "GATE PASS" in completed.stdout

    requirement = _load(
        output / "knowledge" / "requirements" / "REQ-20261217-001" / "requirement.yaml"
    )
    assert isinstance(requirement, dict)
    assert requirement["id"] == "REQ-20261217-001"
    assert {ac["id"] for ac in requirement["acceptance_criteria"]} == {
        "AC-1",
        "AC-2",
        "AC-3",
        "AC-4",
    }
    design = _load(
        output
        / "knowledge"
        / "requirements"
        / "REQ-20261217-001"
        / "design"
        / "design.yaml"
    )
    assert isinstance(design, dict)
    assert len(design["acceptance_mapping"]) == 4

    service = output / "services" / "reservation-service"
    assert (service / "reservation_service" / "__init__.py").is_file()
    assert (service / "tests" / "test_reservation_service.py").is_file()
    log = (output / "knowledge" / "evidence" / "unittest.log").read_text(encoding="utf-8")
    assert "[exit] 0" in log
    assert "Ran 5 tests" in log

    release = _load(
        output / "knowledge" / "releases" / "REL-20261217-001.yaml"
    )
    assert isinstance(release, dict)
    assert release["status"] == "released"
    assert release["evidence"]["tests_run"] == 5

    record = _load(
        output / "knowledge" / "pipeline" / "runs" / "INST-DEV-20261217-001.yaml"
    )
    assert isinstance(record, dict)
    assert record["status"] == "succeeded"
    assert [node["status"] for node in record["nodes"]] == ["succeeded"] * 5


def test_example_can_be_copied_and_reused_with_a_new_requirement_id(
    tmp_path: Path,
) -> None:
    copied = tmp_path / "book-reservation"
    shutil.copytree(
        EXAMPLE,
        copied,
        ignore=shutil.ignore_patterns("work", "__pycache__", ".pytest_cache"),
    )
    requirements = copied / "project" / "knowledge" / "requirements"
    (requirements / "REQ-20261217-001").rename(requirements / "REQ-20270101-007")

    output = tmp_path / "out"
    env = {**os.environ, "HARNESS_FRAMEWORK_ROOT": str(FRAMEWORK_ROOT)}
    completed = subprocess.run(
        [sys.executable, str(copied / "run_example.py"), "--output", str(output)],
        capture_output=True,
        text=True,
        env=env,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    requirement = _load(
        output / "knowledge" / "requirements" / "REQ-20270101-007" / "requirement.yaml"
    )
    assert isinstance(requirement, dict)
    assert requirement["id"] == "REQ-20270101-007"
    assert requirement["source"].endswith("REQ-20270101-007/intake.md")
    assert (
        output / "knowledge" / "pipeline" / "runs" / "INST-DEV-20270101-001.yaml"
    ).is_file()
    release = _load(output / "knowledge" / "releases" / "REL-20270101-001.yaml")
    assert isinstance(release, dict)
    assert release["requirement_id"] == "REQ-20270101-007"
