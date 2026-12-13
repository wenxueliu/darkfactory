#!/usr/bin/env python3
"""Capture guard proof: run a guard case before and after the fix.

The guard policy requires two evidence files:

* ``fails_before``  — the new guard case fails on the parent of the fix commit;
* ``passes_after``  — the same case passes on the fix commit.

This script automates both by creating detached ``git worktree`` checkouts,
materializing the guard test from the fix commit (or the working tree when the
test is not committed yet), running the caller-provided command, and writing
the output into ``knowledge/issues/{issue}/evidence/``.

It never mutates the main worktree and only removes worktrees it created under
``{project_root}/.worktree``.

Exit codes: 0 = proof verified, 1 = proof failed (guard does not reproduce or
fix does not pass), 2 = usage/IO/git error.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise RuntimeError("guard_proof.py requires PyYAML >= 6.0") from exc


EVIDENCE_PREFIX = "guard"
BRANCH_PREFIX = "guard-"


class GuardError(RuntimeError):
    """Raised when the proof cannot be produced (as opposed to failing)."""


# --------------------------------------------------------------------------- #
# loading
# --------------------------------------------------------------------------- #


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise GuardError(f"cannot read {path}: {exc}") from exc


def _load_issue(project_root: Path, issue_id: str) -> dict[str, Any]:
    path = project_root / "knowledge" / "issues" / issue_id / "issue.yaml"
    if not path.is_file():
        raise GuardError(f"issue not found: {issue_id}")
    data = _read_yaml(path)
    if not isinstance(data, dict):
        raise GuardError(f"invalid issue record: {path}")
    return data


def _load_case(project_root: Path, case_id: str) -> dict[str, Any]:
    root = project_root / "knowledge" / "test-cases"
    if root.is_dir():
        for path in sorted(root.glob("*.y*ml")):
            if path.name == "index.yaml":
                continue
            data = _read_yaml(path)
            if isinstance(data, dict) and data.get("id") == case_id:
                return data
    requirements = project_root / "knowledge" / "requirements"
    if requirements.is_dir():
        for path in sorted(requirements.glob("*/e2e-cases.yaml")):
            document = _read_yaml(path)
            for case in (document or {}).get("cases") or []:
                if isinstance(case, dict) and case.get("id") == case_id:
                    case["_e2e"] = True
                    return case
    raise GuardError(f"case not found: {case_id}")


def _find_repo(project_root: Path, service_id: str, test_file: str) -> Path:
    services = project_root / "services"
    preferred = services / service_id
    if (preferred / ".git").exists() or (preferred / ".git").is_file():
        return preferred
    candidates = [
        path for path in sorted(services.glob("*"))
        if path.is_dir() and ((path / ".git").exists() or (path / ".git").is_file())
        and (path / test_file).exists()
    ]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise GuardError(
            f"no git repository under services/ contains {test_file}; "
            f"expected services/{service_id}"
        )
    raise GuardError(f"multiple repositories contain {test_file}: {candidates}")


def _repo_relative(test_file: str, service_id: str) -> str:
    normalized = test_file.replace("\\", "/").lstrip("./")
    prefix = f"services/{service_id}/"
    if normalized.startswith(prefix):
        normalized = normalized[len(prefix):]
    return normalized


# --------------------------------------------------------------------------- #
# git helpers
# --------------------------------------------------------------------------- #


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=False,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise GuardError(f"git {' '.join(args)} failed: {detail}")
    return proc


def _resolve_commit(repo: Path, ref: str) -> str:
    proc = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}", check=False)
    if proc.returncode != 0:
        raise GuardError(f"cannot resolve commit: {ref}")
    return proc.stdout.strip()


def _safe_worktree_path(project_root: Path, name: str) -> Path:
    base = (project_root / ".worktree").resolve()
    base.mkdir(parents=True, exist_ok=True)
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.name.startswith(BRANCH_PREFIX):
        raise GuardError(f"refusing unsafe worktree path: {path}")
    return path


def _remove_worktree(project_root: Path, repo: Path, path: Path) -> None:
    base = (project_root / ".worktree").resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(base) or not resolved.name.startswith(BRANCH_PREFIX):
        raise GuardError(f"refusing to remove unsafe path: {resolved}")
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "remove", "--force", str(resolved)],
        capture_output=True, text=True, check=False,
    )
    if resolved.exists():
        shutil.rmtree(resolved)


def _add_worktree(repo: Path, path: Path, commit: str) -> None:
    if path.exists():
        raise GuardError(f"worktree path already exists: {path}")
    _git(repo, "worktree", "add", "--detach", str(path), commit)


def _materialize_test(repo: Path, worktree: Path, fix_commit: str, rel_file: str) -> None:
    """Ensure the guard test exists in the worktree.

    Prefer the fix commit's version (the guard is normally committed with the
    fix). Fall back to copying the current working-tree version so a not-yet-
    committed guard can still be proven.
    """
    proc = _git(worktree, "checkout", fix_commit, "--", rel_file, check=False)
    if proc.returncode == 0 and (worktree / rel_file).exists():
        return
    source = repo / rel_file
    if source.is_file():
        target = worktree / rel_file
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return
    raise GuardError(
        f"guard test {rel_file} is neither in {fix_commit} nor in the working tree"
    )


# --------------------------------------------------------------------------- #
# command execution
# --------------------------------------------------------------------------- #


def _run_command(command: str, worktree: Path, timeout: int) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            command, shell=True, cwd=worktree, capture_output=True, text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") + (exc.stderr or "")
        return 124, f"TIMEOUT after {timeout}s\n{output}"
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, output


def _looks_like_collection_error(output: str) -> bool:
    lowered = output.lower()
    return any(marker in lowered for marker in (
        "no tests ran",
        "collected 0 items",
        "error collecting",
        "collection error",
    ))


def _write_evidence(project_root: Path, issue_id: str, phase: str,
                    output: str) -> Path:
    directory = project_root / "knowledge" / "issues" / issue_id / "evidence"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"{EVIDENCE_PREFIX}-{phase}-{stamp}.log"
    path.write_text(output, encoding="utf-8")
    return path


def _relative(project_root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------- #
# main flow
# --------------------------------------------------------------------------- #


def prove(project_root: Path, issue_id: str, case_id: str, fix_commit: str,
          test_command: str, *, mode: str = "both", timeout: int = 600,
          require_failure_pattern: str | None = None, keep: bool = False) -> dict[str, Any]:
    issue = _load_issue(project_root, issue_id)
    case = _load_case(project_root, case_id)
    if case.get("_e2e") or case.get("layer") == "L3_UI":
        raise GuardError(
            "L3/UI guards cannot be auto-proven; run the browser case and attach "
            "the WebBridge evidence manually"
        )
    if case.get("requirement_id") != issue.get("requirement_id"):
        raise GuardError("guard case belongs to a different requirement")
    asset = case.get("asset") or {}
    test_file = str(asset.get("test_file") or "").strip()
    method = str(asset.get("test_method") or "").strip()
    if not test_file:
        raise GuardError("guard case has no asset.test_file")
    service_id = str(issue.get("service_id") or case.get("service_id") or "")
    repo = _find_repo(project_root, service_id, test_file)
    rel_file = _repo_relative(test_file, service_id)
    fix = _resolve_commit(repo, fix_commit)
    parent = _resolve_commit(repo, f"{fix}^")

    result: dict[str, Any] = {
        "issue_id": issue_id,
        "case_id": case_id,
        "service_id": service_id,
        "repo": _relative(project_root, repo),
        "fix_commit": fix,
        "parent_commit": parent,
        "command": test_command,
        "before": None,
        "after": None,
        "verified": False,
    }

    before_path = _safe_worktree_path(project_root, f"guard-{issue_id}-before")
    after_path = _safe_worktree_path(project_root, f"guard-{issue_id}-after")
    created: list[Path] = []
    try:
        if mode in {"before", "both"}:
            _remove_worktree(project_root, repo, before_path)
            _add_worktree(repo, before_path, parent)
            created.append(before_path)
            _materialize_test(repo, before_path, fix, rel_file)
            command = _expand(test_command, before_path, rel_file, method, service_id)
            code, output = _run_command(command, before_path, timeout)
            log = _write_evidence(project_root, issue_id, "before", output)
            pattern_ok = True
            if require_failure_pattern:
                pattern_ok = re.search(require_failure_pattern, output) is not None
            timed_out = code == 124
            collection_error = _looks_like_collection_error(output)
            failed_as_expected = (
                code != 0 and pattern_ok and not timed_out and not collection_error
            )
            result["before"] = {
                "exit_code": code,
                "log": _relative(project_root, log),
                "expected_failure": failed_as_expected,
                "pattern": require_failure_pattern,
                "pattern_matched": pattern_ok,
                "timed_out": timed_out,
                "collection_error": collection_error,
            }
            if not failed_as_expected:
                if timed_out:
                    result["error"] = "pre-fix run timed out; increase --timeout"
                elif collection_error:
                    result["error"] = (
                        "pre-fix run failed during collection, not at an assertion; "
                        "fix the command or the fixture"
                    )
                else:
                    result["error"] = (
                        "guard did not fail on the parent commit; it is not a guard"
                    )
                return result

        if mode in {"after", "both"}:
            _remove_worktree(project_root, repo, after_path)
            _add_worktree(repo, after_path, fix)
            created.append(after_path)
            _materialize_test(repo, after_path, fix, rel_file)
            command = _expand(test_command, after_path, rel_file, method, service_id)
            code, output = _run_command(command, after_path, timeout)
            log = _write_evidence(project_root, issue_id, "after", output)
            result["after"] = {
                "exit_code": code,
                "log": _relative(project_root, log),
                "passed": code == 0,
            }
            if code != 0:
                result["error"] = "guard did not pass on the fix commit"
                return result

        before_ok = result["before"] is None or result["before"]["expected_failure"]
        after_ok = result["after"] is None or result["after"]["passed"]
        result["verified"] = before_ok and after_ok and (
            result["before"] is not None or result["after"] is not None
        )
        if result["verified"]:
            result["guard_proof"] = {
                "fails_before": result["before"]["log"],
                "passes_after": result["after"]["log"],
            }
        return result
    finally:
        if not keep:
            for path in created:
                try:
                    _remove_worktree(project_root, repo, path)
                except GuardError:
                    pass


def _expand(template: str, worktree: Path, file: str, method: str,
            service: str) -> str:
    return (
        template
        .replace("{worktree}", str(worktree))
        .replace("{file}", file)
        .replace("{method}", method)
        .replace("{service}", service)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="guard_proof.py",
        description="Capture fails_before/passes_after evidence for a guard case",
    )
    parser.add_argument("--project-root", type=Path, default=Path("."))
    parser.add_argument("--issue", required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--fix-commit", required=True)
    parser.add_argument("--test-command", required=True,
                        help="command; placeholders {worktree} {file} {method} {service}")
    parser.add_argument("--mode", choices=("before", "after", "both"), default="both")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--require-failure-pattern",
                        help="regex that must appear in the pre-fix output")
    parser.add_argument("--keep", action="store_true", help="keep worktrees for inspection")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    project_root = args.project_root.resolve()
    try:
        result = prove(
            project_root, args.issue, args.case, args.fix_commit,
            args.test_command, mode=args.mode, timeout=args.timeout,
            require_failure_pattern=args.require_failure_pattern, keep=args.keep,
        )
    except GuardError as exc:
        result = {"verified": False, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
              else f"guard_proof: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("verified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
