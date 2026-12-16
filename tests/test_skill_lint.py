from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
LINT = ROOT / "scripts" / "skill_lint.py"

SPEC = importlib.util.spec_from_file_location("harness_skill_lint", LINT)
assert SPEC is not None and SPEC.loader is not None
skill_lint = importlib.util.module_from_spec(SPEC)
sys.modules["harness_skill_lint"] = skill_lint
SPEC.loader.exec_module(skill_lint)


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(LINT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


def test_every_skill_passes_contract_lint() -> None:
    result = _run("--check-refs", "--json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    errors = [f for f in report["findings"] if f["severity"] == "error"]
    assert errors == []
    assert report["skills"] >= 49


def test_lint_reports_missing_frontmatter(tmp_path: Path) -> None:
    skill = tmp_path / "bad-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# no frontmatter\n", encoding="utf-8")

    findings = skill_lint.lint_skill(skill, True, set())

    assert [f.severity for f in findings] == ["error"]
    assert findings[0].rule == "frontmatter"


def test_lint_reports_name_mismatch_and_dangling_reference(tmp_path: Path) -> None:
    skill = tmp_path / "real-name"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "---\n"
        "name: other-name\n"
        'description: "test"\n'
        "metadata:\n"
        '  version: "1.0.0"\n'
        "  external_dependencies: []\n"
        "---\n"
        "\n"
        "## Input Contract\n\n"
        "## External Dependency Metadata\n\n"
        "## Output Contract\n\n"
        "## Acceptance Criteria\n\n"
        "Load `references/missing.md`.\n",
        encoding="utf-8",
    )

    findings = skill_lint.lint_skill(skill, True, set())
    rules = {f.rule for f in findings}

    assert "name-mismatch" in rules
    assert "dangling-reference" in rules


def test_lint_ignores_anti_pattern_examples(tmp_path: Path) -> None:
    skill = tmp_path / "example-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "---\n"
        "name: example-skill\n"
        'description: "test"\n'
        "metadata:\n"
        '  version: "1.0.0"\n'
        "  external_dependencies: []\n"
        "---\n"
        "\n"
        "## Acceptance Criteria\n\n"
        "Never write `../other-skill/x.md` or `${CLAUDE_PLUGIN_ROOT}` in prose.\n"
        "\n"
        "```text\n"
        "Do not use ${CODEX_SANDBOX} either.\n"
        "```\n",
        encoding="utf-8",
    )

    findings = skill_lint.lint_skill(skill, True, set())

    assert findings == []


def test_single_skill_mode_returns_zero_for_known_skill(capsys) -> None:
    assert skill_lint.main(["--skill", "sw-setup", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["skills"] == 1
    assert report["errors"] == 0


def test_unknown_skill_exits_nonzero() -> None:
    with pytest.raises(SystemExit):
        skill_lint.main(["--skill", "not-a-skill"])
