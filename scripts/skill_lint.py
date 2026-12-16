#!/usr/bin/env python3
"""Lint Harness skill packages for deterministic, machine-checkable defects.

The skill contract has a large mechanical part: frontmatter shape, version and
dependency metadata, required sections, platform-neutral references, and
relative file links. An Agent re-derives those rules from prose on every run;
this script derives them once, deterministically.

Usage:
    python scripts/skill_lint.py                 # human summary, exit 0
    python scripts/skill_lint.py --strict        # exit 1 on errors or warnings
    python scripts/skill_lint.py --json          # machine-readable report
    python scripts/skill_lint.py --skill sw-setup
    python scripts/skill_lint.py --check-refs    # also verify referenced files exist

Exit codes: 0 = no errors (or non-strict), 1 = errors (strict), 2 = bad usage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a documented dependency
    print("ERROR: PyYAML is required (pip install PyYAML)", file=sys.stderr)
    raise SystemExit(2)


ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "skills"

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLATFORM_VAR_RE = re.compile(r"\$\{(CLAUDE|CODEX|OPENCODE|DSH)_[A-Z_]+\}")
CROSS_SKILL_RE = re.compile(r"(?:\.\./)+[a-z0-9-]+/")
CONTRACT_SECTIONS = (
    "## Input Contract",
    "## External Dependency Metadata",
    "## Output Contract",
    "## Acceptance Criteria",
)
# Paths that name a file inside the skill directory: backticked or Markdown-linked.
REF_RE = re.compile(r"`((?:references|scripts|assets)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)`")
LINK_REF_RE = re.compile(r"\]\(((?:references|scripts|assets)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\)")
FENCE_RE = re.compile(r"^```.*?^```", re.S | re.M)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
# Backtick script names without a directory, e.g. `trace.py`.
BARE_SCRIPT_RE = re.compile(r"`([A-Za-z0-9_-]+\.(?:py|sh))`")
DEPENDENCY_FIELDS = {"name", "version", "type", "required", "purpose"}


class Finding:
    __slots__ = ("skill", "rule", "severity", "message", "line")

    def __init__(self, skill: str, rule: str, severity: str, message: str, line: int = 0) -> None:
        self.skill = skill
        self.rule = rule
        self.severity = severity
        self.message = message
        self.line = line

    def as_dict(self) -> dict:
        return {
            "skill": self.skill,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "line": self.line,
        }


def _split_frontmatter(text: str) -> tuple[dict, str, int]:
    """Return (frontmatter, body, body_start_line). Raises ValueError."""
    if not text.startswith("---"):
        raise ValueError("missing YAML frontmatter")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ValueError("unterminated YAML frontmatter")
    data = yaml.safe_load(parts[1])
    if not isinstance(data, dict):
        raise ValueError("frontmatter is not a mapping")
    body = parts[2]
    body_start = text[: len(parts[0]) + len(parts[1]) + 6].count("\n") + 1
    return data, body, body_start


def _line_of(body: str, start: int, needle: str) -> int:
    offset = body.find(needle)
    if offset < 0:
        return 0
    return start + body[:offset].count("\n")


def script_index() -> set[str]:
    """Basenames of every script shipped anywhere in the repo."""
    names: set[str] = set()
    for pattern in ("*.py", "skills/*/scripts/*", "skills/*/*", "hooks/*", "scripts/*"):
        for path in ROOT.glob(pattern):
            if path.is_file() and path.suffix in {".py", ".sh", ".ps1"}:
                names.add(path.name)
    return names


def lint_skill(skill_dir: Path, check_refs: bool, known_scripts: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    name = skill_dir.name
    skill_file = skill_dir / "SKILL.md"

    def add(rule: str, severity: str, message: str, line: int = 0) -> None:
        findings.append(Finding(name, rule, severity, message, line))

    if not skill_file.is_file():
        add("skill-file", "error", "SKILL.md is missing")
        return findings

    text = skill_file.read_text(encoding="utf-8")
    try:
        front, body, body_start = _split_frontmatter(text)
    except ValueError as exc:
        add("frontmatter", "error", str(exc))
        return findings

    declared = front.get("name")
    if not isinstance(declared, str) or not declared:
        add("name-missing", "error", "frontmatter `name` is required")
    elif not NAME_RE.match(declared):
        add("name-format", "error", f"`name` is not kebab-case: {declared!r}")
    elif declared != name:
        add("name-mismatch", "error", f"`name` {declared!r} != directory {name!r}")

    description = front.get("description")
    if not isinstance(description, str) or not description.strip():
        add("description-missing", "error", "frontmatter `description` is required")
    elif len(description) > 500:
        add("description-length", "error", f"description is {len(description)} chars (max 500)")

    metadata = front.get("metadata")
    if not isinstance(metadata, dict):
        add("metadata-missing", "error", "frontmatter `metadata` mapping is required")
    else:
        if not metadata.get("version"):
            add("version-missing", "error", "metadata.version is required")
        dependencies = metadata.get("external_dependencies")
        if dependencies is None:
            add("dependencies-missing", "error", "metadata.external_dependencies is required (may be [])")
        elif not isinstance(dependencies, list):
            add("dependencies-shape", "error", "external_dependencies must be a list")
        else:
            for index, dependency in enumerate(dependencies):
                if not isinstance(dependency, dict):
                    add("dependency-shape", "error", f"external_dependencies[{index}] must be a mapping")
                    continue
                missing = DEPENDENCY_FIELDS - set(dependency)
                if missing:
                    add(
                        "dependency-fields",
                        "error",
                        f"external_dependencies[{index}] missing {sorted(missing)}",
                    )

    declares_contract = "## Input Contract" in body
    if declares_contract:
        for section in CONTRACT_SECTIONS:
            if section not in body:
                add("contract-section", "error", f"declares Input Contract but is missing {section!r}")

    # Examples describe anti-patterns, and paths live in inline code. Blank
    # both out for the "do not do this" rules while preserving line numbers;
    # keep inline code for the reference-existence rules.
    def _blank(match: re.Match[str]) -> str:
        return "\n" * match.group(0).count("\n")

    no_fence = FENCE_RE.sub(_blank, body)
    prose = INLINE_CODE_RE.sub("", no_fence)
    prose_start = body_start

    for match in PLATFORM_VAR_RE.finditer(prose):
        add(
            "platform-variable",
            "error",
            f"platform-specific variable {match.group(0)}",
            _line_of(prose, prose_start, match.group(0)),
        )

    for match in CROSS_SKILL_RE.finditer(prose):
        fragment = match.group(0)
        if fragment.startswith("../") and not (skill_dir / fragment).exists():
            add(
                "cross-skill-reference",
                "error",
                f"cross-skill relative reference {fragment!r}",
                _line_of(prose, prose_start, fragment),
            )

    referenced = sorted(set(REF_RE.findall(no_fence)) | set(LINK_REF_RE.findall(no_fence)))
    if check_refs:
        for relative in referenced:
            if not (skill_dir / relative).is_file():
                add(
                    "dangling-reference",
                    "error",
                    f"referenced file does not exist: {relative}",
                    _line_of(body, body_start, relative),
                )
        for bare in sorted(set(BARE_SCRIPT_RE.findall(no_fence))):
            if (
                (skill_dir / "scripts" / bare).is_file()
                or (skill_dir / bare).is_file()
                or bare in known_scripts
            ):
                continue
            add(
                "bare-script-reference",
                "warning",
                f"bare script reference {bare!r} does not resolve inside the skill directory",
                _line_of(no_fence, prose_start, bare),
            )

    if check_refs and not referenced:
        files = list((skill_dir / "references").glob("*")) if (skill_dir / "references").is_dir() else []
        if files:
            add("orphan-references", "warning", "references/ exists but SKILL.md links no file")

    return findings


def discover_skills(selected: str | None) -> list[Path]:
    if not SKILLS_DIR.is_dir():
        raise SystemExit(f"ERROR: skills/ not found at {SKILLS_DIR}")
    skills = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir() and p.name != "reports")
    if selected:
        matching = [p for p in skills if p.name == selected]
        if not matching:
            raise SystemExit(f"ERROR: no skill named {selected!r}")
        return matching
    return skills


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skill_lint.py", description=__doc__.splitlines()[0])
    parser.add_argument("--skill", help="lint one skill by directory name")
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    parser.add_argument("--strict", action="store_true", help="exit 1 when errors or warnings exist")
    parser.add_argument(
        "--check-refs",
        action="store_true",
        help="verify that referenced files and scripts actually exist",
    )
    args = parser.parse_args(argv)

    skills = discover_skills(args.skill)
    known_scripts = script_index()
    findings: list[Finding] = []
    for skill_dir in skills:
        findings.extend(lint_skill(skill_dir, args.check_refs, known_scripts))

    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warning"]

    if args.json:
        print(
            json.dumps(
                {
                    "skills": len(skills),
                    "errors": len(errors),
                    "warnings": len(warnings),
                    "findings": [f.as_dict() for f in findings],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        for finding in findings:
            location = f":{finding.line}" if finding.line else ""
            print(f"{finding.severity.upper():7} {finding.skill}{location} [{finding.rule}] {finding.message}")
        print(f"\n{len(skills)} skills, {len(errors)} error(s), {len(warnings)} warning(s)")

    if args.strict and findings:
        return 1
    if errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
