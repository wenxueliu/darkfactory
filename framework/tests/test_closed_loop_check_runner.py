from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

from closed_loop.cli import main as kernel_main
from closed_loop_runtime.cli import main


CHECK_SCRIPT = """
import json, sys

payload = json.load(sys.stdin)
findings = [
    {"rule_id": rule["id"], "status": "pass", "message": "ok"}
    for rule in payload["rules"]
]
print(json.dumps({"findings": findings}))
"""


def _document(path: Path) -> None:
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
    text = "# Service design\n\n" + "\n\n".join(
        f"<!-- section-id: {section} -->\n\n## {section}\n\ncontent"
        for section in sections
    )
    path.write_text(text, encoding="utf-8")


def _check_bindings(path: Path, script: Path) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "check_bindings": [
                    {
                        "contract": contract,
                        "adapter": {
                            "type": "command",
                            "command": [sys.executable, str(script)],
                        },
                    }
                    for contract in (
                        "check.design.security@1",
                        "check.design.functional@1",
                        "check.design.performance@1",
                    )
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_cli_evaluates_builtin_rules_through_check_adapter(tmp_path: Path, capsys) -> None:
    document = tmp_path / "design.md"
    script = tmp_path / "check.py"
    bindings = tmp_path / "check-bindings.yaml"
    _document(document)
    script.write_text(CHECK_SCRIPT, encoding="utf-8")
    _check_bindings(bindings, script)

    code = main(
        [
            "evaluate-rules",
            "--include-builtin",
            "--artifact-type",
            "service-design",
            "--document",
            str(document),
            "--check-bindings",
            str(bindings),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["passed"] is True
    assert all(rule["status"] == "pass" for rule in payload["rules"])
    assert any(rule["rule_id"] == "SEC-DESIGN-AUTH-01" for rule in payload["rules"])


def test_check_adapter_failure_marks_rules_failed(tmp_path: Path, capsys) -> None:
    document = tmp_path / "design.md"
    script = tmp_path / "check.py"
    bindings = tmp_path / "check-bindings.yaml"
    _document(document)
    script.write_text(
        """
import json, sys
payload = json.load(sys.stdin)
print(json.dumps({"findings": [
    {"rule_id": rule["id"], "status": "fail", "message": "not covered"}
    for rule in payload["rules"]
]}))
""",
        encoding="utf-8",
    )
    _check_bindings(bindings, script)

    code = main(
        [
            "evaluate-rules",
            "--include-builtin",
            "--artifact-type",
            "service-design",
            "--document",
            str(document),
            "--check-bindings",
            str(bindings),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["passed"] is False
    assert any(rule["status"] == "fail" for rule in payload["rules"])


def test_extract_command_outputs_section_model(tmp_path: Path, capsys) -> None:
    document = tmp_path / "design.md"
    _document(document)

    code = kernel_main(["extract", "--document", str(document), "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert "security_design" in payload
    assert "performance_design" in payload
