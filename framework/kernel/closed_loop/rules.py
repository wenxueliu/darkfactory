"""Rule pack evaluation: applicability, evidence, checks, and waivers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from .errors import RuleEvaluationError
from .models import (
    Finding,
    GateResult,
    Rule,
    RuleEvaluation,
    RulePack,
    Waiver,
)


BUILTIN_EVIDENCE_CHECK = "check.evidence@1"
DEFAULT_BLOCKING_SEVERITIES = frozenset({"error", "fatal"})
_MISSING = object()


def select_rule_packs(
    packs: Iterable[RulePack],
    artifact_type: str | None = None,
) -> tuple[RulePack, ...]:
    """Keep packs that declare no restriction or cover the artifact type."""
    selected = [
        pack
        for pack in packs
        if artifact_type is None
        or not pack.applies_to
        or artifact_type in pack.applies_to
    ]
    return tuple(selected)


def collect_rules(
    packs: Iterable[RulePack],
    artifact_type: str | None = None,
) -> tuple[Rule, ...]:
    """Collect rules from selected packs, rejecting duplicate rule ids."""
    rules: list[Rule] = []
    seen: set[str] = set()
    for pack in select_rule_packs(packs, artifact_type):
        for rule in pack.rules:
            if rule.id in seen:
                raise RuleEvaluationError(
                    f"Rule id appears in more than one selected pack: {rule.id}"
                )
            seen.add(rule.id)
            rules.append(rule)
    return tuple(rules)


def resolve_rule_packs(
    refs: Iterable[str],
    available: Mapping[str, RulePack],
) -> tuple[RulePack, ...]:
    """Resolve profile rule pack references, failing on missing or duplicate ids."""
    resolved: list[RulePack] = []
    seen_ids: set[str] = set()
    for ref in refs:
        pack = available.get(ref)
        if pack is None:
            raise RuleEvaluationError(f"Rule pack not found: {ref}")
        if pack.id in seen_ids:
            raise RuleEvaluationError(f"Rule pack id selected more than once: {pack.id}")
        seen_ids.add(pack.id)
        resolved.append(pack)
    return tuple(resolved)


def _lookup(data: Mapping[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, (list, tuple)) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return _MISSING
            current = current[index]
        else:
            return _MISSING
    return current


def _has_evidence(data: Mapping[str, Any], path: str) -> bool:
    value = _lookup(data, path)
    if value is _MISSING or value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


def _applicability(
    rule: Rule,
    data: Mapping[str, Any],
) -> tuple[str, tuple[str, ...]]:
    unknown: list[str] = []
    for path, expected in rule.applies_when.items():
        actual = _lookup(data, path)
        if actual is _MISSING:
            unknown.append(path)
            continue
        allowed = expected if isinstance(expected, (list, tuple, set)) else (expected,)
        if actual not in allowed:
            return "not_applicable", ()
    if unknown:
        return "blocked", tuple(
            f"无法判定规则适用性，缺少字段: {path}" for path in unknown
        )
    return "applicable", ()


def _evaluate_checks(
    rule: Rule,
    data: Mapping[str, Any],
    findings_by_key: Mapping[tuple[str, str], Sequence[Finding]],
) -> tuple[list[str], list[str], list[str]]:
    """Return (failures, unverified_checks, missing_evidence)."""
    failures: list[str] = []
    missing_evidence = [
        slot for slot in rule.evidence_slots if not _has_evidence(data, slot)
    ]
    for slot in missing_evidence:
        failures.append(f"缺少证据位: {slot}")

    unverified: list[str] = []
    for check in rule.verify:
        if check == BUILTIN_EVIDENCE_CHECK:
            if not rule.evidence_slots:
                unverified.append("check.evidence@1 需要规则声明 evidence_slots")
            elif missing_evidence:
                failures.append(
                    "内置证据检查未通过: " + ", ".join(missing_evidence)
                )
            continue
        matching = findings_by_key.get((rule.id, check), ())
        if not matching:
            unverified.append(f"缺少检查结果: {check}")
            continue
        if any(finding.status == "fail" for finding in matching):
            failures.append(f"检查未通过: {check}")
        elif not any(finding.status == "pass" for finding in matching):
            unverified.append(f"检查没有 PASS 结论: {check}")

    if not rule.verify and not rule.evidence_slots:
        failures.append("规则既没有检查契约也没有证据位")
    return failures, unverified, missing_evidence


def evaluate_rules(
    packs: Iterable[RulePack],
    data: Mapping[str, Any],
    *,
    findings: Iterable[Finding] = (),
    waivers: Iterable[Waiver] = (),
    artifact_type: str | None = None,
    blocking_severities: Iterable[str] = DEFAULT_BLOCKING_SEVERITIES,
    as_of: datetime | None = None,
) -> GateResult:
    """Evaluate selected rule packs against one canonical artifact model."""
    if not isinstance(data, Mapping):
        raise RuleEvaluationError("Rule evaluation data must be a mapping (canonical model)")
    rules = list(collect_rules(packs, artifact_type))

    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    blocking = set(blocking_severities)

    findings_by_key: dict[tuple[str, str], list[Finding]] = {}
    for finding in findings:
        findings_by_key.setdefault((finding.rule_id, finding.check), []).append(finding)
    waivers_by_rule: dict[str, list[Waiver]] = {}
    for waiver in waivers:
        waivers_by_rule.setdefault(waiver.rule_id, []).append(waiver)

    evaluations: list[RuleEvaluation] = []
    for rule in rules:
        applicability, applicability_reasons = _applicability(rule, data)
        checks = rule.verify
        evidence = rule.evidence_slots
        if applicability == "not_applicable":
            evaluations.append(
                RuleEvaluation(
                    rule_id=rule.id,
                    severity=rule.severity,
                    status="not_applicable",
                    applicable=False,
                    checks=checks,
                    evidence=evidence,
                )
            )
            continue
        if applicability == "blocked":
            evaluations.append(
                RuleEvaluation(
                    rule_id=rule.id,
                    severity=rule.severity,
                    status="blocked",
                    reasons=applicability_reasons,
                    checks=checks,
                    evidence=evidence,
                )
            )
            continue

        failures, unverified, _ = _evaluate_checks(rule, data, findings_by_key)
        if failures:
            status = "fail"
        elif unverified:
            status = "unverified"
        else:
            status = "pass"
        reasons = tuple(failures + unverified)

        valid_waiver = None
        for waiver in waivers_by_rule.get(rule.id, ()):
            if waiver.expires_at > now:
                valid_waiver = waiver
                break
        waived = False
        if status in {"fail", "unverified", "blocked"} and valid_waiver is not None:
            status = "waived"
            waived = True
            reasons = reasons + (
                f"已豁免，批准人 {valid_waiver.approved_by}，有效期至 "
                f"{valid_waiver.expires_at.isoformat()}",
            )
        elif status in {"fail", "unverified"}:
            expired = [w for w in waivers_by_rule.get(rule.id, ()) if w.expires_at <= now]
            if expired:
                reasons = reasons + ("存在已过期的豁免",)

        evaluations.append(
            RuleEvaluation(
                rule_id=rule.id,
                severity=rule.severity,
                status=status,
                reasons=reasons,
                checks=checks,
                evidence=evidence,
                applicable=True,
                waived=waived,
            )
        )

    blocking_rules = [
        evaluation
        for evaluation in evaluations
        if evaluation.severity in blocking
        and evaluation.status in {"fail", "unverified", "blocked"}
    ]
    return GateResult(
        passed=not blocking_rules,
        rules=tuple(evaluations),
        errors=tuple(
            f"{evaluation.rule_id}: {evaluation.status}" for evaluation in blocking_rules
        ),
    )
