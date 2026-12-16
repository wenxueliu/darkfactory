from __future__ import annotations

import json
from pathlib import Path

import pytest

from closed_loop.cli import main as kernel_main
from closed_loop.definitions import load_builtin_check_contracts, load_builtin_rule_packs
from closed_loop.profiles import validate_profile
from document_contracts import DefinitionResolver, ResourceRoot


ROOT = Path(__file__).resolve().parents[1]
SERVICE_DESIGN_DEFINITIONS = (
    ROOT / "skills" / "sw-service-designer" / "references" / "document-definitions"
)


def _service_design_definition():
    return DefinitionResolver(
        [ResourceRoot("skill", SERVICE_DESIGN_DEFINITIONS)]
    ).resolve("service-design", "backend")


def test_builtin_service_design_profile_selects_builtin_rule_packs() -> None:
    definition = _service_design_definition()
    packs = load_builtin_rule_packs()
    checks = load_builtin_check_contracts()

    assert set(definition.rule_packs) == {
        "design.functional@1",
        "design.security@1",
        "design.performance@1",
    }
    assert "performance_design" in definition.evidence_slots
    assert validate_profile(definition, packs, checks) == []
    assert {
        "check.evidence@1",
        "check.design.security@1",
        "check.design.functional@1",
        "check.design.performance@1",
    } <= set(checks)


@pytest.mark.parametrize(
    ("skill", "document_type", "variant"),
    [
        ("sw-requirements-clarifier", "requirements", "default"),
        ("sw-requirements-clarifier", "requirements", "fintech"),
        ("sw-requirements-clarifier", "requirements", "ecommerce"),
        ("sw-requirements-clarifier", "requirements", "internal-tools"),
        ("sw-feature-designer", "feature-design", "default"),
        ("sw-service-designer", "service-design", "backend"),
        ("sw-e2e-designer", "e2e", "default"),
    ],
)
def test_all_builtin_profiles_select_compatible_rule_packs(
    skill: str, document_type: str, variant: str
) -> None:
    definitions = ROOT / "skills" / skill / "references" / "document-definitions"
    definition = DefinitionResolver(
        [ResourceRoot("skill", definitions)]
    ).resolve(document_type, variant)
    problems = validate_profile(
        definition,
        load_builtin_rule_packs(),
        load_builtin_check_contracts(),
    )
    assert problems == []


def test_cli_validates_builtin_service_design_profile(capsys) -> None:
    code = kernel_main([
        "validate-profile",
        "--document-type", "service-design",
        "--variant", "backend",
        "--root", f"skill={SERVICE_DESIGN_DEFINITIONS}",
        "--json",
    ])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["version"] == "1.1"
    assert payload["rule_packs"] == [
        "design.functional@1",
        "design.security@1",
        "design.performance@1",
    ]


def test_builtin_requirements_definition_is_resolvable() -> None:
    root = (
        ROOT / "skills" / "sw-requirements-clarifier"
        / "references" / "document-definitions"
    )
    definition = DefinitionResolver([ResourceRoot("skill", root)]).resolve(
        "requirements", "fintech"
    )
    assert definition.contract == "sw.requirements"
    assert definition.resource("template").path.name == "template.md"
    assert definition.resource("template").path.parent == (
        root / "requirements" / "fintech"
    ).resolve()
    assert definition.resource("gate").path.name == "gate.yaml"
