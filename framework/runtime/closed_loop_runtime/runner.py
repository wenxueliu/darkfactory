"""A minimal sequential workflow runner with pluggable command adapters."""

from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from closed_loop.errors import AdapterError, DefinitionError
from closed_loop.models import AdapterBinding, CapabilityContract, Workflow, WorkflowNode
from closed_loop.workflow import capability_bindings, require_valid_workflow, topological_order


RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
EXECUTION_STATUSES = {"succeeded", "failed", "blocked", "needs_human"}
RUN_STATUS_BY_NODE_STATUS = {
    "failed": "failed",
    "blocked": "blocked",
    "needs_human": "needs_human",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _truncate(value: str, limit: int = 4000) -> str:
    return value if len(value) <= limit else value[:limit] + "\n...[truncated]"


def _adapter_snapshot(adapter_type: str, adapter: Any) -> dict[str, Any]:
    snapshot: dict[str, Any] = {"type": adapter_type}
    if getattr(adapter, "name", None):
        snapshot["name"] = adapter.name
    if getattr(adapter, "command", None):
        snapshot["command"] = list(adapter.command)
    if getattr(adapter, "timeout_seconds", None) is not None:
        snapshot["timeout_seconds"] = adapter.timeout_seconds
    if getattr(adapter, "options", None):
        snapshot["options"] = dict(adapter.options)
    return snapshot


def _result_with_error(status: str, code: str, message: str) -> dict[str, Any]:
    return {
        "status": status,
        "outputs": {},
        "artifacts": [],
        "evidence": [],
        "findings": [],
        "diagnostics": [{"code": code, "message": message}],
        "next_actions": [],
    }


def _normalise_result(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AdapterError("adapter result must be a JSON object")
    status = value.get("status")
    if not isinstance(status, str) or status not in EXECUTION_STATUSES:
        raise AdapterError(
            f"adapter result status must be one of {sorted(EXECUTION_STATUSES)}"
        )
    normalised = dict(value)
    status = str(status)
    normalised["status"] = status
    for key in ("artifacts", "evidence", "findings", "diagnostics", "next_actions"):
        item = value.get(key, [])
        if not isinstance(item, list):
            raise AdapterError(f"adapter result {key} must be a list")
        normalised[key] = item
    outputs = value.get("outputs", {})
    if not isinstance(outputs, Mapping):
        raise AdapterError("adapter result outputs must be a mapping")
    normalised["outputs"] = dict(outputs)
    return normalised


class Runner:
    """Execute a workflow in deterministic dependency order.

    Only command/script adapters are executable locally. Other adapter types
    are valid definitions but need an engine adapter (for example DSH) to run.
    """

    def __init__(
        self,
        workspace: str | Path,
        *,
        capabilities: Mapping[str, CapabilityContract],
        bindings: Sequence[AdapterBinding],
        run_dir: str | Path | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        if not self.workspace.is_dir():
            raise DefinitionError(f"Workspace directory does not exist: {self.workspace}")
        self.capabilities = dict(capabilities)
        self.bindings = tuple(bindings)
        self.run_dir = (
            Path(run_dir).resolve()
            if run_dir is not None
            else (self.workspace / "knowledge" / "loop" / "runs")
        )

    def _binding_for(self, capability_ref: str) -> AdapterBinding:
        grouped = capability_bindings(self.bindings)
        matches = grouped.get(capability_ref)
        if not matches:
            raise AdapterError(f"No adapter binding for {capability_ref}")
        return matches[0]

    def _invoke_command(
        self,
        node: WorkflowNode,
        adapter: Any,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        command = list(adapter.command)
        if not command:
            return _result_with_error(
                "failed", "adapter_unavailable", "command adapter has no command"
            )
        try:
            completed = subprocess.run(
                command,
                input=json.dumps(payload, ensure_ascii=False, default=str),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(self.workspace),
                timeout=adapter.timeout_seconds,
            )
        except FileNotFoundError as exc:
            return _result_with_error(
                "failed", "command_not_found", f"Cannot execute {command[0]}: {exc}"
            )
        except subprocess.TimeoutExpired as exc:
            return _result_with_error(
                "failed",
                "timeout",
                f"Command timed out after {adapter.timeout_seconds}s: {exc}",
            )
        except OSError as exc:
            return _result_with_error(
                "failed", "adapter_io", f"Cannot execute {command[0]}: {exc}"
            )
        if completed.returncode != 0:
            message = _truncate(completed.stderr or completed.stdout or "no output")
            return _result_with_error(
                "failed",
                "adapter_exit",
                f"Command exited with {completed.returncode}: {message}",
            )
        try:
            parsed = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            return _result_with_error(
                "failed",
                "invalid_result_json",
                f"Adapter stdout is not a single JSON object: {exc}; "
                f"stdout={_truncate(completed.stdout)}",
            )
        try:
            return _normalise_result(parsed)
        except AdapterError as exc:
            return _result_with_error(
                "failed", "invalid_result_shape", str(exc)
            )

    def run(
        self,
        workflow: Workflow,
        run_id: str,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not RUN_ID_PATTERN.match(run_id):
            raise DefinitionError(
                "run_id must start with a letter or digit and contain only "
                "letters, digits, underscores, and hyphens"
            )
        require_valid_workflow(workflow, self.capabilities, self.bindings)
        record_path = self.run_dir / f"{run_id}.yaml"
        if record_path.exists():
            raise DefinitionError(f"Run record already exists: {record_path}")

        ordered, _ = topological_order(workflow)
        node_entries: dict[str, dict[str, Any]] = {}
        record: dict[str, Any] = {
            "run_id": run_id,
            "flow": {
                "id": workflow.id,
                "version": workflow.version,
                "title": workflow.title,
            },
            "status": "running",
            "started_at": _utc_now(),
            "workspace": str(self.workspace),
            "params": dict(params or {}),
            "bindings": {
                node.uses: _adapter_snapshot(
                    self._binding_for(node.uses).adapter.type,
                    self._binding_for(node.uses).adapter,
                )
                for node in workflow.nodes
            },
            "nodes": [],
        }
        for node in workflow.nodes:
            node_entries[node.id] = {
                "id": node.id,
                "uses": node.uses,
                "status": "pending",
            }
        record["nodes"] = [node_entries[node.id] for node in workflow.nodes]

        def persist() -> None:
            _atomic_write(
                record_path,
                yaml.safe_dump(record, allow_unicode=True, sort_keys=False),
            )

        persist()
        for node in ordered:
            binding = self._binding_for(node.uses)
            entry = node_entries[node.id]
            entry["status"] = "running"
            entry["started_at"] = _utc_now()
            persist()

            adapter = binding.adapter
            max_attempts = 1
            if isinstance(node.retry, Mapping):
                raw_attempts = node.retry.get("max_attempts", 1)
                if isinstance(raw_attempts, int) and not isinstance(raw_attempts, bool) \
                        and raw_attempts >= 1:
                    max_attempts = raw_attempts
            backoff_ms = 0
            if isinstance(node.retry, Mapping):
                raw_backoff = node.retry.get("backoff_ms", 0)
                if isinstance(raw_backoff, (int, float)) and not isinstance(raw_backoff, bool):
                    backoff_ms = max(0, int(raw_backoff))
            attempts = 0
            while True:
                attempts += 1
                if adapter.type not in {"command", "script"}:
                    result = _result_with_error(
                        "failed",
                        "adapter_unavailable",
                        f"Local runner cannot execute adapter type {adapter.type!r}",
                    )
                else:
                    upstream: dict[str, Any] = {}
                    for dependency in node.needs:
                        upstream[dependency] = node_entries[dependency].get(
                            "result", {}
                        ).get("outputs", {})
                    payload = {
                        "run_id": run_id,
                        "flow": {
                            "id": workflow.id,
                            "version": workflow.version,
                        },
                        "node": node.id,
                        "capability": node.uses,
                        "inputs": dict(node.inputs),
                        "params": dict(params or {}),
                        "upstream": upstream,
                        "workspace": str(self.workspace),
                    }
                    result = self._invoke_command(node, adapter, payload)
                codes = {
                    item.get("code") for item in result.get("diagnostics") or []
                    if isinstance(item, Mapping)
                }
                if result["status"] != "failed" or attempts >= max_attempts \
                        or "adapter_unavailable" in codes:
                    break
                if backoff_ms:
                    time.sleep(min(backoff_ms * attempts, 30_000) / 1000)
            entry["attempts"] = attempts
            entry["finished_at"] = _utc_now()
            entry["result"] = result
            entry["status"] = result["status"]
            if result["status"] != "succeeded":
                record["status"] = RUN_STATUS_BY_NODE_STATUS.get(
                    result["status"], "failed"
                )
                record["finished_at"] = _utc_now()
                persist()
                return record
            persist()

        record["status"] = "succeeded"
        record["finished_at"] = _utc_now()
        persist()
        return record
