from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

from closed_loop.cli import main


def _write(path: Path, data: object) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _flow_files(tmp_path: Path, *, bind_produce: bool = True) -> tuple[Path, Path, Path]:
    caps = tmp_path / "capabilities.yaml"
    workflow = tmp_path / "workflow.yaml"
    bindings = tmp_path / "bindings.yaml"
    _write(
        caps,
        {
            "capabilities": [
                {"id": "design.produce", "version": 1, "kind": "propose", "title": "Produce"},
                {"id": "design.check", "version": 1, "kind": "validate", "title": "Check"},
            ]
        },
    )
    _write(
        workflow,
        {
            "id": "demo-flow",
            "version": 1,
            "nodes": [
                {"id": "produce", "uses": "design.produce@1"},
                {"id": "check", "uses": "design.check@1", "needs": ["produce"]},
            ],
        },
    )
    records = [
        {
            "capability": "design.check@1",
            "adapter": {"type": "command", "command": ["echo", "ok"]},
        }
    ]
    if bind_produce:
        records.append(
            {
                "capability": "design.produce@1",
                "adapter": {"type": "command", "command": ["echo", "ok"]},
            }
        )
    _write(bindings, {"bindings": records})
    return caps, workflow, bindings


def test_cli_validate_flow_returns_machine_readable_result(
    tmp_path: Path, capsys
) -> None:
    caps, workflow, bindings = _flow_files(tmp_path)
    code = main(
        [
            "validate-flow",
            "--workflow",
            str(workflow),
            "--capabilities",
            str(caps),
            "--bindings",
            str(bindings),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["workflows"][0]["workflow"] == "demo-flow@1"


def test_cli_validate_flow_reports_missing_binding(tmp_path: Path, capsys) -> None:
    caps, workflow, bindings = _flow_files(tmp_path, bind_produce=False)
    code = main(
        [
            "validate-flow",
            "--workflow",
            str(workflow),
            "--capabilities",
            str(caps),
            "--bindings",
            str(bindings),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["ok"] is False
    codes = {problem["code"] for problem in payload["workflows"][0]["problems"]}
    assert "missing_binding" in codes


def test_cli_evaluate_rules_blocks_missing_evidence(tmp_path: Path, capsys) -> None:
    rules = tmp_path / "rules.yaml"
    good = tmp_path / "data-good.yaml"
    bad = tmp_path / "data-bad.yaml"
    _write(
        rules,
        {
            "rule_packs": [
                {
                    "id": "design.security",
                    "version": 1,
                    "rules": [
                        {
                            "id": "SEC-AUTH-01",
                            "statement": "declare auth",
                            "evidence_slots": ["security_design.auth"],
                        }
                    ],
                }
            ]
        },
    )
    _write(good, {"security_design": {"auth": "OAuth2"}})
    _write(bad, {"security_design": {}})

    passed_code = main(
        ["evaluate-rules", "--rules", str(rules), "--data", str(good), "--json"]
    )
    passed = json.loads(capsys.readouterr().out)
    assert passed_code == 0
    assert passed["passed"] is True

    failed_code = main(
        ["evaluate-rules", "--rules", str(rules), "--data", str(bad), "--json"]
    )
    failed = json.loads(capsys.readouterr().out)
    assert failed_code == 1
    assert failed["passed"] is False
    assert failed["errors"] == ["SEC-AUTH-01: fail"]


def test_cli_validate_profile(tmp_path: Path, capsys) -> None:
    root = tmp_path / "definitions"
    package = root / "design-doc" / "default"
    package.mkdir(parents=True)
    (package / "template.md").write_text("# Design\n", encoding="utf-8")
    _write(
        package / "manifest.yaml",
        {
            "document_type": "design-doc",
            "variant": "default",
            "contract": "sw.design-doc",
            "version": "1.0",
            "resources": {"template": "template.md"},
            "rule_packs": ["design.security@1"],
            "evidence_slots": ["security_design.auth"],
        },
    )
    rules = tmp_path / "rules.yaml"
    _write(
        rules,
        {
            "rule_packs": [
                {
                    "id": "design.security",
                    "version": 1,
                    "applies_to": ["design-doc"],
                    "rules": [
                        {
                            "id": "SEC-AUTH-01",
                            "statement": "declare auth",
                            "evidence_slots": ["security_design.auth"],
                        }
                    ],
                }
            ]
        },
    )

    code = main(
        [
            "validate-profile",
            "--document-type",
            "design-doc",
            "--variant",
            "default",
            "--root",
            f"project={root}",
            "--rules",
            str(rules),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["rule_packs"] == ["design.security@1"]
    assert payload["evidence_slots"] == ["security_design.auth"]


def test_cli_routes_trace_and_issue_modules(tmp_path: Path, capsys) -> None:
    for command in ("trace", "issue", "change", "control"):
        result = subprocess.run(
            [sys.executable, "-m", "closed_loop", command, "--help"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "usage:" in result.stdout

    assert main(
        [
            "trace",
            "--project-root",
            str(tmp_path),
            "validate",
            "--json",
        ]
    ) == 0
    trace_payload = json.loads(capsys.readouterr().out)
    assert trace_payload["passed"] is True

    assert main(["issue", "--project-root", str(tmp_path), "check"]) == 0
    issue_payload = json.loads(capsys.readouterr().out)
    assert issue_payload["passed"] is True


def test_cli_validates_builtin_service_design_profile(capsys) -> None:
    root = (
        Path(__file__).resolve().parents[1]
        / "skills"
        / "sw-service-designer"
        / "references"
        / "document-definitions"
    )
    code = main(
        [
            "validate-profile",
            "--document-type",
            "service-design",
            "--variant",
            "backend",
            "--root",
            f"skill={root}",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["version"] == "1.1"
    assert payload["rule_packs"] == [
        "design.functional@1",
        "design.security@1",
        "design.performance@1",
    ]
