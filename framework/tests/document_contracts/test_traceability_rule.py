from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from document_contracts import DefinitionResolver, DocumentValidator, ResourceRoot


def _definition(tmp_path: Path, *, max_age_hours: int | None = None):
    root = tmp_path / "definitions"
    package = root / "design" / "default"
    package.mkdir(parents=True)
    (package / "manifest.yaml").write_text(
        "document_type: design\n"
        "variant: default\n"
        "contract: sw.design\n"
        "version: '1.0'\n"
        "resources:\n"
        "  template: template.md\n"
        "  gate: gate.yaml\n",
        encoding="utf-8",
    )
    (package / "template.md").write_text("# design\n", encoding="utf-8")
    rule = {
        "id": "design.traceability",
        "type": "traceability",
        "severity": "error",
        "gates": ["ac_coverage", "execution"],
    }
    if max_age_hours is not None:
        rule["max_age_hours"] = max_age_hours
    (package / "gate.yaml").write_text(
        yaml.safe_dump({"rules": [rule]}, sort_keys=False), encoding="utf-8"
    )
    return DefinitionResolver([ResourceRoot("project", root)]).resolve("design")


def _document(requirement_id: str = "REQ-20261213-001") -> str:
    return (
        "---\n"
        "document_type: design\n"
        "contract: sw.design\n"
        "contract_version: '1.0'\n"
        "---\n\n"
        f"设计针对 {requirement_id}。\n"
    )


def _report(project: Path, requirement_id: str, *, gates: dict, age_hours: float = 0):
    directory = project / "knowledge" / "requirements" / requirement_id
    directory.mkdir(parents=True)
    generated = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    (directory / "traceability.yaml").write_text(
        yaml.safe_dump({
            "requirement_id": requirement_id,
            "generated_at": generated.isoformat(timespec="seconds"),
            "gates": gates,
        }, sort_keys=False),
        encoding="utf-8",
    )


def test_traceability_rule_passes_with_fresh_report(tmp_path: Path) -> None:
    definition = _definition(tmp_path)
    project = tmp_path / "project"
    _report(project, "REQ-20261213-001",
            gates={"ac_coverage": "PASS", "execution": "PASS", "passed": True})

    result = DocumentValidator().validate(
        definition, _document(), context={"project_root": project}
    )

    assert result.passed, result.findings
    assert result.findings == ()


def test_traceability_rule_blocks_failed_gate(tmp_path: Path) -> None:
    definition = _definition(tmp_path)
    project = tmp_path / "project"
    _report(project, "REQ-20261213-001",
            gates={"ac_coverage": "PASS", "execution": "FAIL", "passed": False})

    result = DocumentValidator().validate(
        definition, _document(), context={"project_root": project}
    )

    assert not result.passed
    assert any("execution" in finding.message for finding in result.findings)


def test_traceability_rule_blocks_missing_report(tmp_path: Path) -> None:
    definition = _definition(tmp_path)

    result = DocumentValidator().validate(
        definition, _document(), context={"project_root": tmp_path / "project"}
    )

    assert not result.passed
    assert any("not found" in finding.message for finding in result.findings)


def test_traceability_rule_blocks_stale_report(tmp_path: Path) -> None:
    definition = _definition(tmp_path, max_age_hours=1)
    project = tmp_path / "project"
    _report(project, "REQ-20261213-001",
            gates={"ac_coverage": "PASS", "execution": "PASS"}, age_hours=5)

    result = DocumentValidator().validate(
        definition, _document(), context={"project_root": project}
    )

    assert not result.passed
    assert any("stale" in finding.message for finding in result.findings)


def test_traceability_rule_requires_project_root(tmp_path: Path) -> None:
    definition = _definition(tmp_path)

    result = DocumentValidator().validate(definition, _document())

    assert not result.passed
    assert any("context.project_root" in finding.message for finding in result.findings)


def test_traceability_rule_reads_requirement_from_frontmatter(tmp_path: Path) -> None:
    definition = _definition(tmp_path)
    project = tmp_path / "project"
    _report(project, "REQ-20261213-001",
            gates={"ac_coverage": "PASS", "execution": "PASS"})
    document = (
        "---\n"
        "document_type: design\n"
        "contract: sw.design\n"
        "contract_version: '1.0'\n"
        "requirement_id: REQ-20261213-001\n"
        "---\n\n设计正文。\n"
    )

    result = DocumentValidator().validate(
        definition, document, context={"project_root": project}
    )

    assert result.passed, result.findings
