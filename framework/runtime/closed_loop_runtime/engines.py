"""Engine adapters shared by the scheduler.

The framework owns the engine protocol; ``local`` is built in and every other
engine is reached through the same JSON stdin/stdout protocol. A DSH adapter can
compile the neutral flow into an SOP template and delegate template registration
and execution to a host bridge.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from closed_loop.errors import AdapterError
from closed_loop.models import AdapterBinding, CapabilityContract, Workflow
from .runner import Runner


ENGINE_STATUSES = {
    "running",
    "succeeded",
    "failed",
    "blocked",
    "needs_human",
    "aborted",
}
TERMINAL_ENGINE_STATUSES = {"succeeded", "failed", "blocked", "needs_human", "aborted"}
RUN_STATUS_BY_ENGINE_STATUS = {
    "succeeded": "succeeded",
    "failed": "failed",
    "blocked": "failed",
    "needs_human": "paused",
    "aborted": "aborted",
}


@dataclass(frozen=True)
class EngineRequest:
    instance_id: str
    workflow: Workflow
    params: Mapping[str, Any]
    workspace: str
    context: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class EngineResult:
    status: str
    engine_run_id: str | None = None
    engine_status: str | None = None
    outputs: Mapping[str, Any] = field(default_factory=dict)
    artifacts: list[Any] = field(default_factory=list)
    evidence: list[Any] = field(default_factory=list)
    findings: list[Any] = field(default_factory=list)
    diagnostics: list[Any] = field(default_factory=list)
    next_actions: list[Any] = field(default_factory=list)
    task_states: list[dict[str, Any]] = field(default_factory=list)
    node_record: Mapping[str, Any] | None = None


def _result(status: str, code: str, message: str) -> EngineResult:
    return EngineResult(
        status=status,
        diagnostics=[{"code": code, "message": message}],
    )


def _normalise(data: Any) -> EngineResult:
    if not isinstance(data, Mapping):
        raise AdapterError("engine result must be a JSON object")
    status = data.get("status")
    if status not in ENGINE_STATUSES:
        raise AdapterError(
            f"engine result status must be one of {sorted(ENGINE_STATUSES)}"
        )
    result = EngineResult(
        status=str(status),
        engine_run_id=str(data["engine_run_id"]) if data.get("engine_run_id") else None,
        engine_status=str(data["engine_status"]) if data.get("engine_status") else None,
    )
    for key in ("artifacts", "evidence", "findings", "diagnostics", "next_actions", "task_states"):
        value = data.get(key, [])
        if not isinstance(value, list):
            raise AdapterError(f"engine result {key} must be a list")
        setattr(result, key, value)
    outputs = data.get("outputs", {})
    if not isinstance(outputs, Mapping):
        raise AdapterError("engine result outputs must be a mapping")
    result.outputs = dict(outputs)
    return result


class Engine:
    """Protocol implemented by every runtime adapter."""

    name = "base"
    async_capable = False
    # ``None`` means the engine accepts every adapter type; a concrete set makes
    # the scheduler refuse unsupported bindings before a run record is created.
    supported_adapter_types: frozenset[str] | None = None
    supports_agent_nodes = True

    def start(self, request: EngineRequest) -> EngineResult:  # pragma: no cover - interface
        raise NotImplementedError

    def poll(self, instance_id: str, engine_run_id: str) -> EngineResult | None:  # pragma: no cover
        return None

    def abort(self, instance_id: str, engine_run_id: str) -> EngineResult | None:  # pragma: no cover
        return None


class LocalEngine(Engine):
    """Execute the full flow in-process using local command/script adapters."""

    name = "local"
    async_capable = False
    supported_adapter_types = frozenset({"command", "script"})
    supports_agent_nodes = False

    def __init__(
        self,
        workspace: str | Path,
        *,
        capabilities: Mapping[str, CapabilityContract],
        bindings: Sequence[AdapterBinding],
        run_dir: str | Path | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.capabilities = dict(capabilities)
        self.bindings = tuple(bindings)
        self.run_dir = run_dir

    def start(self, request: EngineRequest) -> EngineResult:
        runner = Runner(
            self.workspace,
            capabilities=self.capabilities,
            bindings=self.bindings,
            run_dir=self.run_dir,
        )
        record = runner.run(
            request.workflow,
            request.instance_id,
            params=request.params,
        )
        outputs: dict[str, Any] = {}
        artifacts: list[Any] = []
        evidence: list[Any] = []
        findings: list[Any] = []
        diagnostics: list[Any] = []
        task_states: list[dict[str, Any]] = []
        for node in record.get("nodes") or []:
            result = node.get("result") or {}
            outputs[node["id"]] = result.get("outputs", {})
            artifacts.extend(result.get("artifacts") or [])
            evidence.extend(result.get("evidence") or [])
            findings.extend(result.get("findings") or [])
            diagnostics.extend(result.get("diagnostics") or [])
            task_states.append({
                "task_id": node["id"],
                "status": node.get("status", "pending"),
                "attempt": node.get("attempts", 1),
            })
        return EngineResult(
            status=str(record.get("status") or "failed"),
            engine_run_id=request.instance_id,
            engine_status=str(record.get("status") or "failed"),
            outputs=outputs,
            artifacts=artifacts,
            evidence=evidence,
            findings=findings,
            diagnostics=diagnostics,
            task_states=task_states,
            node_record=record,
        )


class BridgeEngine(Engine):
    """Call an external engine command with a JSON request/response envelope.

    The bridge owns whatever runtime-specific behaviour is needed. It must
    return a terminal status or ``running`` plus an ``engine_run_id`` that later
    ``status`` calls can address. Unsupported or malformed responses fail the
    run; the framework never treats ordinary prose as success.
    """

    name = "bridge"
    async_capable = True

    def __init__(
        self,
        command: Sequence[str],
        *,
        workspace: str | Path,
        timeout_seconds: float | None = None,
    ) -> None:
        if not command:
            raise AdapterError("bridge engine requires a command")
        self.command = tuple(command)
        self.workspace = Path(workspace).resolve()
        self.timeout_seconds = timeout_seconds

    def build_request(self, action: str, request: EngineRequest,
                      engine_run_id: str | None = None) -> dict[str, Any]:
        workflow = request.workflow
        return {
            "protocol": "closed_loop.engine/v1",
            "action": action,
            "instance_id": request.instance_id,
            "workspace": str(self.workspace),
            "flow": {
                "id": workflow.id,
                "version": workflow.version,
                "stage": workflow.stage,
                "title": workflow.title,
                "description": workflow.description,
            },
            "stage": workflow.stage,
            "params": dict(request.params),
            "context": dict(request.context),
            "engine_run_id": engine_run_id,
        }

    def _call(self, payload: Mapping[str, Any]) -> EngineResult:
        try:
            completed = subprocess.run(
                list(self.command),
                input=json.dumps(payload, ensure_ascii=False, default=str),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(self.workspace),
                timeout=self.timeout_seconds,
            )
        except FileNotFoundError as exc:
            return _result("failed", "engine_command_not_found", f"Cannot execute {self.command[0]}: {exc}")
        except subprocess.TimeoutExpired as exc:
            return _result("failed", "engine_timeout", f"Engine bridge timed out: {exc}")
        except OSError as exc:
            return _result("failed", "engine_io", f"Cannot execute {self.command[0]}: {exc}")
        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout or "no output")[:4000]
            return _result(
                "failed",
                "engine_exit",
                f"Engine bridge exited with {completed.returncode}: {message}",
            )
        try:
            parsed = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            return _result(
                "failed",
                "invalid_engine_result",
                f"Engine bridge stdout is not one JSON object: {exc}",
            )
        try:
            return _normalise(parsed)
        except AdapterError as exc:
            return _result("failed", "invalid_engine_result_shape", str(exc))

    def start(self, request: EngineRequest) -> EngineResult:
        return self._call(self.build_request("start", request))

    def poll(self, instance_id: str, engine_run_id: str) -> EngineResult | None:
        # Polling does not need workflow details; a lightweight request keeps
        # the same bridge envelope without pretending to start a new run.
        from closed_loop.models import Workflow, WorkflowNode

        placeholder = Workflow(
            id="",
            version=1,
            title="",
            nodes=(WorkflowNode(id="placeholder"),),
        )
        request = EngineRequest(
            instance_id=instance_id,
            workflow=placeholder,
            params={},
            workspace=str(self.workspace),
        )
        return self._call(self.build_request("status", request, engine_run_id))

    def abort(self, instance_id: str, engine_run_id: str) -> EngineResult | None:
        from closed_loop.models import Workflow, WorkflowNode

        placeholder = Workflow(
            id="",
            version=1,
            title="",
            nodes=(WorkflowNode(id="placeholder"),),
        )
        request = EngineRequest(
            instance_id=instance_id,
            workflow=placeholder,
            params={},
            workspace=str(self.workspace),
        )
        return self._call(self.build_request("abort", request, engine_run_id))
