from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from closed_loop.definitions import load_rule_packs
from closed_loop.errors import RuleEvaluationError
from closed_loop.models import Finding, Rule, RulePack, Waiver
from closed_loop.rules import evaluate_rules


RULE_PACKS = """
rule_packs:
  - id: design.security
    version: 1
    title: Security baseline
    applies_to: [service-design]
    rules:
      - id: SEC-AUTH-01
        statement: External endpoints must declare auth
        severity: error
        applies_when:
          exposure: public
        evidence_slots: [security_design.auth]
        verify: [check.security.auth@1]
      - id: SEC-DATA-01
        statement: PII must declare encryption
        severity: error
        applies_when:
          exposure: public
        evidence_slots: [security_design.data_protection]
        verify: [check.evidence@1]
      - id: SEC-LOG-01
        statement: Log secrets must be redacted
        severity: warning
        applies_when:
          exposure: public
        evidence_slots: [security_design.logging]
"""


def _packs(tmp_path: Path):
    path = tmp_path / "rules.yaml"
    path.write_text(RULE_PACKS, encoding="utf-8")
    return load_rule_packs(path)


def _data(**security) -> dict:
    evidence = {
        "auth": "OAuth2",
        "data_protection": "AES-256 at rest",
        "logging": "redact credentials",
    }
    evidence.update(security)
    return {"exposure": "public", "security_design": evidence}


def test_applicable_rules_require_evidence_and_independent_checks(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    data = _data()
    findings = [
        Finding(
            rule_id="SEC-AUTH-01",
            check="check.security.auth@1",
            status="pass",
            evidence=("security_design.auth",),
        )
    ]

    result = evaluate_rules(
        packs.values(), data, findings=findings, artifact_type="service-design"
    )

    assert result.passed is True
    assert [rule.status for rule in result.rules] == ["pass", "pass", "pass"]


def test_missing_check_result_blocks_instead_of_passing_on_evidence(tmp_path: Path) -> None:
    packs = _packs(tmp_path)

    result = evaluate_rules(
        packs.values(), _data(), artifact_type="service-design"
    )

    assert result.passed is False
    auth = next(rule for rule in result.rules if rule.rule_id == "SEC-AUTH-01")
    assert auth.status == "unverified"
    assert any("缺少检查结果" in reason for reason in auth.reasons)


def test_failed_check_blocks(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    findings = [
        Finding(
            rule_id="SEC-AUTH-01",
            check="check.security.auth@1",
            status="fail",
            message="no authorization boundary",
        )
    ]

    result = evaluate_rules(
        packs.values(), _data(), findings=findings, artifact_type="service-design"
    )

    assert result.passed is False
    auth = next(rule for rule in result.rules if rule.rule_id == "SEC-AUTH-01")
    assert auth.status == "fail"


def test_missing_evidence_blocks(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    data = _data(auth="")
    findings = [
        Finding(rule_id="SEC-AUTH-01", check="check.security.auth@1", status="pass")
    ]

    result = evaluate_rules(
        packs.values(), data, findings=findings, artifact_type="service-design"
    )

    auth = next(rule for rule in result.rules if rule.rule_id == "SEC-AUTH-01")
    assert auth.status == "fail"
    assert any("缺少证据位" in reason for reason in auth.reasons)
    assert result.passed is False


def test_not_applicable_rule_is_skipped_and_unknown_selector_is_blocked(
    tmp_path: Path,
) -> None:
    packs = _packs(tmp_path)
    not_applicable = evaluate_rules(
        packs.values(),
        {"exposure": "internal"},
        artifact_type="service-design",
    )
    assert not_applicable.passed is True
    assert all(rule.status == "not_applicable" for rule in not_applicable.rules)

    unknown = evaluate_rules(
        packs.values(), {"security_design": {}}, artifact_type="service-design"
    )
    assert unknown.passed is False
    assert all(rule.status == "blocked" for rule in unknown.rules)


def test_warning_rule_does_not_block_but_is_reported(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    data = _data(logging="")
    findings = [
        Finding(rule_id="SEC-AUTH-01", check="check.security.auth@1", status="pass")
    ]

    result = evaluate_rules(
        packs.values(), data, findings=findings, artifact_type="service-design"
    )

    assert result.passed is True
    warning = next(rule for rule in result.rules if rule.rule_id == "SEC-LOG-01")
    assert warning.status == "fail"
    assert warning.severity == "warning"


def test_valid_waiver_turns_blocking_failure_into_waived(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    now = datetime(2026, 12, 16, tzinfo=timezone.utc)
    waiver = Waiver(
        rule_id="SEC-AUTH-01",
        reason="Authentication handled by the gateway",
        approved_by="tech-lead",
        expires_at=now + timedelta(days=7),
    )
    findings = [
        Finding(rule_id="SEC-AUTH-01", check="check.security.auth@1", status="fail")
    ]

    result = evaluate_rules(
        packs.values(),
        _data(),
        findings=findings,
        waivers=[waiver],
        artifact_type="service-design",
        as_of=now,
    )

    assert result.passed is True
    auth = next(rule for rule in result.rules if rule.rule_id == "SEC-AUTH-01")
    assert auth.status == "waived"
    assert auth.waived is True

    expired = Waiver(
        rule_id="SEC-AUTH-01",
        reason="expired",
        approved_by="tech-lead",
        expires_at=now - timedelta(days=1),
    )
    result = evaluate_rules(
        packs.values(),
        _data(),
        findings=findings,
        waivers=[expired],
        artifact_type="service-design",
        as_of=now,
    )
    assert result.passed is False


def test_duplicate_rule_ids_across_packs_are_rejected() -> None:
    rule = Rule(
        id="DUP-01",
        statement="duplicate",
        evidence_slots=("slot",),
    )
    first = RulePack(id="first", version=1, rules=(rule,))
    second = RulePack(id="second", version=1, rules=(rule,))

    with pytest.raises(RuleEvaluationError, match="DUP-01"):
        evaluate_rules([first, second], {"slot": "value"})


def test_artifact_type_filters_selected_packs(tmp_path: Path) -> None:
    packs = _packs(tmp_path)
    result = evaluate_rules(
        packs.values(), _data(), artifact_type="ui-design"
    )
    assert result.passed is True
    assert result.rules == ()
