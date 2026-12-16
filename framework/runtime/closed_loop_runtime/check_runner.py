"""Execute check-contract adapters and turn their results into findings."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Iterable, Mapping

from closed_loop.models import CheckBinding, Finding, Rule
from closed_loop.rules import BUILTIN_EVIDENCE_CHECK


def _failed_findings(
    rule_ids: Iterable[str],
    check: str,
    message: str,
) -> list[Finding]:
    return [
        Finding(rule_id=rule_id, check=check, status="fail", message=message)
        for rule_id in rule_ids
    ]


def _parse_payload(
    payload: Any,
    *,
    check: str,
    allowed_rule_ids: set[str],
) -> list[Finding]:
    if isinstance(payload, Mapping) and "findings" in payload:
        raw = payload["findings"]
    elif isinstance(payload, Mapping) and "rule_id" in payload:
        raw = [payload]
    else:
        raise ValueError("check output must be an object with findings or rule_id/status")
    if not isinstance(raw, list):
        raise ValueError("findings must be a list")
    findings: list[Finding] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"findings[{index}] must be an object")
        rule_id = str(item.get("rule_id") or "")
        status = str(item.get("status") or "")
        if not rule_id or rule_id not in allowed_rule_ids:
            raise ValueError(f"findings[{index}] has an unexpected rule_id: {rule_id}")
        if status not in {"pass", "fail"}:
            raise ValueError(f"findings[{index}] status must be pass or fail")
        evidence = item.get("evidence") or []
        if not isinstance(evidence, list) or any(
            not isinstance(entry, str) for entry in evidence
        ):
            raise ValueError(f"findings[{index}] evidence must be a list of paths")
        findings.append(
            Finding(
                rule_id=rule_id,
                check=check,
                status=status,
                message=str(item.get("message") or ""),
                evidence=tuple(evidence),
                severity=str(item.get("severity")) if item.get("severity") else None,
                checker=str(item.get("checker")) if item.get("checker") else None,
            )
        )
    return findings


def run_check_adapters(
    rules: Iterable[Rule],
    data: Mapping[str, Any],
    bindings: Iterable[CheckBinding],
    *,
    artifact_type: str | None = None,
    workspace: str | Path = ".",
) -> tuple[Finding, ...]:
    """Invoke each required non-builtin check contract once with its rules."""
    rules_by_check: dict[str, list[Rule]] = {}
    for rule in rules:
        for check in rule.verify:
            if check == BUILTIN_EVIDENCE_CHECK:
                continue
            rules_by_check.setdefault(check, []).append(rule)

    bindings_by_contract: dict[str, CheckBinding] = {}
    for binding in bindings:
        bindings_by_contract.setdefault(binding.contract, binding)

    findings: list[Finding] = []
    for check, check_rules in rules_by_check.items():
        binding = bindings_by_contract.get(check)
        if binding is None:
            continue
        rule_ids = {rule.id for rule in check_rules}
        adapter = binding.adapter
        if adapter.type not in {"command", "script"} or not adapter.command:
            findings.extend(
                _failed_findings(
                    sorted(rule_ids),
                    check,
                    f"check adapter type {adapter.type!r} is not executable by the local runner",
                )
            )
            continue
        payload = {
            "check": check,
            "artifact_type": artifact_type,
            "rules": [
                {
                    "id": rule.id,
                    "statement": rule.statement,
                    "severity": rule.severity,
                    "evidence_slots": list(rule.evidence_slots),
                }
                for rule in check_rules
            ],
            "data": data,
        }
        try:
            completed = subprocess.run(
                list(adapter.command),
                input=json.dumps(payload, ensure_ascii=False, default=str),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(Path(workspace).resolve()),
                timeout=adapter.timeout_seconds,
            )
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
            findings.extend(
                _failed_findings(
                    sorted(rule_ids), check, f"check adapter failed to run: {exc}"
                )
            )
            continue
        if completed.returncode != 0:
            message = completed.stderr or completed.stdout or "no output"
            findings.extend(
                _failed_findings(
                    sorted(rule_ids),
                    check,
                    f"check adapter exited with {completed.returncode}: {message}",
                )
            )
            continue
        try:
            parsed = json.loads(completed.stdout)
            findings.extend(
                _parse_payload(parsed, check=check, allowed_rule_ids=rule_ids)
            )
        except (json.JSONDecodeError, ValueError) as exc:
            findings.extend(
                _failed_findings(
                    sorted(rule_ids),
                    check,
                    f"invalid check output: {exc}; stdout={completed.stdout}",
                )
            )
    return tuple(findings)
