"""Artifact Profile compatibility checks on top of document definitions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, Mapping

from .models import CheckContract, RulePack, ValidationProblem

if TYPE_CHECKING:
    from document_contracts import DocumentDefinition


def validate_profile(
    definition: "DocumentDefinition",
    rule_packs: Mapping[str, RulePack],
    check_contracts: Mapping[str, CheckContract] | None = None,
) -> list[ValidationProblem]:
    """Check that profile-selected rule packs fit the profile's evidence slots."""
    problems: list[ValidationProblem] = []
    selected: list[RulePack] = []
    for ref in definition.rule_packs:
        pack = rule_packs.get(ref)
        if pack is None:
            problems.append(
                ValidationProblem(
                    "unknown_rule_pack",
                    f"Profile {definition.document_type}/{definition.variant} "
                    f"引用了未定义的规则包 {ref}",
                )
            )
            continue
        selected.append(pack)

    for pack in selected:
        if pack.applies_to and definition.document_type not in pack.applies_to:
            problems.append(
                ValidationProblem(
                    "rule_pack_scope",
                    f"规则包 {pack.ref} 不适用于文档类型 {definition.document_type}",
                )
            )
        for rule in pack.rules:
            missing = [
                slot for slot in rule.evidence_slots
                if slot not in definition.evidence_slots
            ]
            if missing:
                problems.append(
                    ValidationProblem(
                        "unknown_evidence_slot",
                        f"规则 {rule.id} 需要 Profile 未声明的证据位: "
                        + ", ".join(missing),
                    )
                )
            if check_contracts is not None:
                unknown = [check for check in rule.verify if check not in check_contracts]
                if unknown:
                    problems.append(
                        ValidationProblem(
                            "unknown_check_contract",
                            f"规则 {rule.id} 引用了未定义的检查契约: "
                            + ", ".join(unknown),
                        )
                    )
    return problems


def rule_pack_refs(definition: "DocumentDefinition") -> tuple[str, ...]:
    """Convenience accessor for callers listing a profile's rule packs."""
    return tuple(definition.rule_packs)


def unresolved_rule_packs(
    refs: Iterable[str],
    rule_packs: Mapping[str, RulePack],
) -> tuple[str, ...]:
    return tuple(ref for ref in refs if ref not in rule_packs)
