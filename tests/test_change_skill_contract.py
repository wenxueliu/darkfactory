from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "sw-change-propagator" / "SKILL.md"
REFERENCE = ROOT / "skills" / "sw-change-propagator" / "references" / "change-propagation.md"


def test_change_skill_declares_contract_and_dependencies() -> None:
    content = SKILL.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["metadata"]["version"] == "2.0.0"
    assert {item["name"] for item in frontmatter["metadata"]["external_dependencies"]} >= {
        "closed_loop",
        "PyYAML",
    }
    for section in (
        "## Input Contract",
        "## External Dependency Metadata",
        "## Output Contract",
        "## Acceptance Criteria",
    ):
        assert section in content
    for term in ("CHG", "dispositions", "affected", "closed_loop change new"):
        assert term in content


def test_change_reference_defines_impact_closure() -> None:
    content = REFERENCE.read_text(encoding="utf-8")

    assert "AC -> cases -> tasks -> issues" in content
    assert "affected" in content
    assert "dispositions" in content
    assert "control apply-change" in content
    assert "control verify-change" in content
    assert "python3 -m closed_loop change plan" not in content
