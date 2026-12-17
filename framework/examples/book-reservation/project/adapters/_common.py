"""Shared helpers for the example's demo capability adapters.

These adapters speak the framework's local adapter protocol:
stdin is one JSON object describing the node invocation, stdout is one JSON
object describing the result. They are deterministic stand-ins for AI/skill
execution; replace the bindings to run real skill adapters.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import yaml


def read_payload() -> dict[str, Any]:
    """Read the invocation envelope from stdin."""
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"stdin is not a JSON object: {exc}")
    if not isinstance(payload, dict):
        raise SystemExit("invocation payload must be a JSON object")
    return payload


def workspace(payload: dict[str, Any]) -> Path:
    """Absolute workspace directory for this invocation."""
    return Path(payload["workspace"]).resolve()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_yaml(path: Path, data: Any) -> None:
    write_text(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))


def relative(payload: dict[str, Any], path: Path) -> str:
    """Workspace-relative POSIX path used in artifacts and logs."""
    return path.resolve().relative_to(workspace(payload)).as_posix()


def emit(
    status: str = "succeeded",
    *,
    outputs: dict[str, Any] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    findings: list[dict[str, Any]] | None = None,
    diagnostics: list[dict[str, Any]] | None = None,
    next_actions: list[dict[str, Any]] | None = None,
) -> None:
    """Print one adapter result object on stdout."""
    print(
        json.dumps(
            {
                "status": status,
                "outputs": outputs or {},
                "artifacts": artifacts or [],
                "evidence": evidence or [],
                "findings": findings or [],
                "diagnostics": diagnostics or [],
                "next_actions": next_actions or [],
            },
            ensure_ascii=False,
        )
    )


def fail(code: str, message: str) -> None:
    """Emit a structured failure.

    The adapter exit code stays 0: the protocol treats a JSON status of
    ``failed`` as a failed node, and the runner records the diagnostic.
    """
    emit("failed", diagnostics=[{"code": code, "message": message}])
    raise SystemExit(0)
