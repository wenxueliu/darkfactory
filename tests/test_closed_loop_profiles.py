from __future__ import annotations

from pathlib import Path

import yaml

from closed_loop.definitions import load_rule_packs
from closed_loop.profiles import validate_profile
from document_contracts import DefinitionResolver, DocumentDefinition, ResourceRoot


def _write(path: Path, data: object) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _package(
    root: Path,
    document_type: str,
    variant: str,
    *,
    rule_packs: list[str],
    evidence_slots: list[str],
    contract: str = "sw.service-design",
    version: str = "2.0",
) -> None:
    package = root / document_type / variant
    package.mkdir(parents=True)
    (package / "template.md").write_text("# template\n", encoding="utf-8")
    _write(
        package / "manifest.yaml",
        {
            "document_type": document_type,
            "variant": variant,
            "contract": contract,
            "version": version,
            "resources": {"template": "template.md"},
            "rule_packs": rule_packs,
            "evidence_slots": evidence_slots,
        },
    )


def _rule_packs(path: Path) -> None:
    _write(
        path,
        {
            "rule_packs": [
                {
                    "id": "design.security",
                    "version": 1,
                    "applies_to": ["service-design"],
                    "rules": [
                        {
                            "id": "SEC-AUTH-01",
                            "statement": "declare auth",
                            "evidence_slots": ["security_design.auth"],
                        }
                    ],
                },
                {
                    "id": "design.performance",
                    "version": 1,
                    "applies_to": ["service-design"],
                    "rules": [
                        {
                            "id": "PERF-BUDGET-01",
                            "statement": "declare latency budget",
                            "evidence_slots": ["performance_design.budget"],
                        }
                    ],
                },
            ]
        },
    )


def test_profile_metadata_is_merged_across_layers(tmp_path: Path) -> None:
    project = tmp_path / "project"
    builtin = tmp_path / "builtin"
    _package(
        project,
        "service-design",
        "backend",
        rule_packs=["design.security@1"],
        evidence_slots=["security_design.auth"],
    )
    _package(
        builtin,
        "service-design",
        "default",
        rule_packs=["design.performance@1", "design.security@1"],
        evidence_slots=["performance_design.budget", "security_design.auth"],
    )

    definition = DefinitionResolver(
        [ResourceRoot("project", project), ResourceRoot("builtin", builtin)]
    ).resolve("service-design", "backend")

    assert definition.rule_packs == ("design.security@1", "design.performance@1")
    assert definition.evidence_slots == (
        "security_design.auth",
        "performance_design.budget",
    )


def test_higher_layer_rule_pack_version_wins(tmp_path: Path) -> None:
    project = tmp_path / "project"
    builtin = tmp_path / "builtin"
    _package(
        project,
        "service-design",
        "default",
        rule_packs=["design.security@2"],
        evidence_slots=["security_design.auth"],
        contract="sw.service-design",
        version="2.0",
    )
    _package(
        builtin,
        "service-design",
        "default",
        rule_packs=["design.security@1"],
        evidence_slots=["security_design.auth"],
        contract="sw.service-design",
        version="2.0",
    )

    definition = DefinitionResolver(
        [ResourceRoot("project", project), ResourceRoot("builtin", builtin)]
    ).resolve("service-design", "default")

    assert definition.rule_packs == ("design.security@2",)


def test_profile_rule_packs_must_expose_all_evidence_slots(tmp_path: Path) -> None:
    rules_path = tmp_path / "rules.yaml"
    _rule_packs(rules_path)
    packs = load_rule_packs(rules_path)
    definition = DocumentDefinition(
        document_type="service-design",
        variant="backend",
        contract="sw.service-design",
        version="2.0",
        rule_packs=("design.security@1", "design.performance@1"),
        evidence_slots=("security_design.auth",),
    )

    problems = validate_profile(definition, packs)

    assert [problem.code for problem in problems] == ["unknown_evidence_slot"]
    assert "performance_design.budget" in problems[0].message


def test_profile_rule_pack_scope_is_checked() -> None:
    pack = load_rule_packs_for_test()
    definition = DocumentDefinition(
        document_type="ui-design",
        variant="default",
        contract="sw.ui-design",
        version="1.0",
        rule_packs=("design.security@1",),
        evidence_slots=("security_design.auth",),
    )

    problems = validate_profile(definition, pack)

    assert [problem.code for problem in problems] == ["rule_pack_scope"]


def load_rule_packs_for_test():
    from closed_loop.models import Rule, RulePack

    return {
        "design.security@1": RulePack(
            id="design.security",
            version=1,
            applies_to=("service-design",),
            rules=(Rule(id="SEC-AUTH-01", statement="declare auth", evidence_slots=("security_design.auth",)),),
        )
    }


ROOT = Path(__file__).resolve().parents[1]
SERVICE_DESIGN_DEFINITIONS = (
    ROOT / "skills" / "sw-service-designer" / "references" / "document-definitions"
)


def _service_design_definition():
    return DefinitionResolver(
        [ResourceRoot("skill", SERVICE_DESIGN_DEFINITIONS)]
    ).resolve("service-design", "backend")


def test_builtin_service_design_profile_selects_builtin_rule_packs() -> None:
    from closed_loop.definitions import (
        load_builtin_check_contracts,
        load_builtin_rule_packs,
    )
    from closed_loop.profiles import validate_profile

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
    assert {"check.evidence@1", "check.design.security@1", "check.design.functional@1", "check.design.performance@1"} <= set(checks)


def test_builtin_documentation_sections_extract_and_evaluate() -> None:
    import textwrap

    from closed_loop.definitions import load_builtin_rule_packs
    from closed_loop.extract import extract_markdown
    from closed_loop.models import Finding
    from closed_loop.rules import evaluate_rules

    sections = (
        "technical_decisions",
        "architecture_design",
        "api_design",
        "state_management",
        "error_handling",
        "security_design",
        "performance_design",
        "unit_test_design",
        "api_test_design",
    )
    document = textwrap.dedent(
        "# Service design\n\n"
        + "\n\n".join(
            f"<!-- section-id: {section} -->\n\n## {section}\n\ncontent for {section}"
            for section in sections
        )
    )
    model = extract_markdown(document)
    packs = load_builtin_rule_packs()

    assert set(sections) <= set(model)
    assert model["performance_design"].strip()

    rules = [
        rule
        for pack in packs.values()
        if "service-design" in pack.applies_to
        for rule in pack.rules
    ]
    findings = [
        Finding(rule_id=rule.id, check=check, status="pass")
        for rule in rules
        for check in rule.verify
    ]
    result = evaluate_rules(
        packs.values(), model, findings=findings, artifact_type="service-design"
    )
    assert result.passed is True

    without_security = document.replace(
        "<!-- section-id: security_design -->", "<!-- not-a-section -->"
    )
    result = evaluate_rules(
        packs.values(),
        extract_markdown(without_security),
        findings=findings,
        artifact_type="service-design",
    )
    assert result.passed is False
    assert any(rule.rule_id == "SEC-DESIGN-AUTH-01" for rule in result.rules if rule.status == "fail")


def test_variant_metadata_replaces_default_metadata_within_one_root(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    builtin = tmp_path / "builtin"
    _package(
        project,
        "service-design",
        "backend",
        rule_packs=["design.security@1"],
        evidence_slots=["variant_slot"],
    )
    _package(
        project,
        "service-design",
        "default",
        rule_packs=["design.security@1", "design.functional@1"],
        evidence_slots=["default_slot"],
    )
    _package(
        builtin,
        "service-design",
        "default",
        rule_packs=["design.performance@1"],
        evidence_slots=["builtin_slot"],
    )

    definition = DefinitionResolver(
        [ResourceRoot("project", project), ResourceRoot("builtin", builtin)]
    ).resolve("service-design", "backend")

    assert definition.rule_packs == ("design.security@1", "design.performance@1")
    assert definition.evidence_slots == ("variant_slot", "builtin_slot")


import pytest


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
    from closed_loop.definitions import (
        load_builtin_check_contracts,
        load_builtin_rule_packs,
    )
    from closed_loop.profiles import validate_profile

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
