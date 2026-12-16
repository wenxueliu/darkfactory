"""Engine-neutral scheduler: durable run records, service locks, and change reruns."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from closed_loop.definitions import load_bindings, load_capabilities, load_workflows
from .engines import (
    RUN_STATUS_BY_ENGINE_STATUS,
    TERMINAL_ENGINE_STATUSES,
    Engine,
    EngineRequest,
    EngineResult,
    LocalEngine,
)
from closed_loop.errors import ClosedLoopError, DefinitionError
from .locks import LockManager
from closed_loop.models import AdapterBinding, CapabilityContract, Workflow
from .registry import RunRegistry
from closed_loop.rerun import derive_rerun_plan
from closed_loop.storage import utc_now
from closed_loop.workflow import capability_bindings, require_valid_workflow
from closed_loop.workflow import TOKEN_PATTERN


TERMINAL_RUN_STATUSES = {"succeeded", "failed", "aborted", "superseded", "paused"}
ACTIVE_RUN_STATUSES = {"queued", "running"}


def _read_yaml(path: Path) -> Any:
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _duration_seconds(started: Any, finished: Any) -> float | None:
    def parse(value: Any) -> datetime | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    start = parse(started)
    end = parse(finished)
    if start is None or end is None:
        return None
    return max(0.0, (end - start).total_seconds())


class Scheduler:
    """Advance flow instances according to engine results and service locks."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        flows: Mapping[str, Workflow],
        capabilities: Mapping[str, CapabilityContract],
        bindings: Sequence[AdapterBinding],
        engine: Engine,
        policy: Mapping[str, Any] | None = None,
        run_dir: str | Path | None = None,
        lock_file: str | Path | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.flows = dict(flows)
        self.capabilities = dict(capabilities)
        self.bindings = tuple(bindings)
        self.engine = engine
        self.policy = dict(policy or {})
        scheduling = self.policy.get("scheduling") or {}
        ttl = scheduling.get("lock_ttl_minutes")
        paths = self.policy.get("paths") or {}
        self.registry = RunRegistry(
            self.workspace,
            run_dir=run_dir or paths.get("runs"),
        )
        self.locks = LockManager(
            self.workspace,
            lock_file=lock_file or paths.get("lock_file"),
            ttl_minutes=ttl,
        )

    # ------------------------------------------------------------------ flows
    def find_flow(self, ref: str) -> Workflow:
        if ref in self.flows:
            return self.flows[ref]
        matches = [
            flow for key, flow in self.flows.items()
            if key.split("@", 1)[0] == ref
        ]
        if len(matches) == 1:
            return matches[0]
        raise DefinitionError(f"flow not found or ambiguous: {ref}")

    def flow_for_stage(self, stage: str) -> Workflow:
        candidates = [flow for flow in self.flows.values() if flow.stage == stage]
        if not candidates:
            raise DefinitionError(f"no flow defines stage {stage!r}")
        return max(candidates, key=lambda flow: flow.version)

    def _ensure_runnable(self, flow: Workflow) -> None:
        require_valid_workflow(flow, self.capabilities, self.bindings)
        problems = self._engine_problems(flow)
        if problems:
            raise DefinitionError(
                f"flow {flow.id}@{flow.version} cannot run on engine "
                f"{getattr(self.engine, 'name', 'unknown')}: " + "; ".join(problems)
            )
        if not flow.stage:
            raise DefinitionError(f"flow {flow.id} has no stage and cannot be scheduled")

    def _engine_problems(self, flow: Workflow) -> list[str]:
        problems: list[str] = []
        grouped = capability_bindings(self.bindings)
        supported = getattr(self.engine, "supported_adapter_types", None)
        agent_nodes = getattr(self.engine, "supports_agent_nodes", True)
        for node in flow.nodes:
            refs: list[str] = []
            if node.uses:
                refs.append(node.uses)
            for ref in node.capabilities:
                if ref not in refs:
                    refs.append(ref)
            for match in TOKEN_PATTERN.finditer(node.instruction):
                ref = f"{match.group(1)}@{match.group(2)}"
                if ref not in refs:
                    refs.append(ref)
            if not agent_nodes:
                if not node.uses or node.capabilities:
                    problems.append(
                        f"node {node.id}: local engine requires exactly one "
                        "uses binding (not capabilities/instruction)"
                    )
                if node.instruction or node.checks or node.human or node.max_returns:
                    problems.append(
                        f"node {node.id}: local engine cannot execute agent "
                        "instructions, checks, human gates, or max_returns"
                    )
            if supported is not None:
                for ref in refs:
                    matches = grouped.get(ref) or []
                    if not matches:
                        continue
                    adapter_type = matches[0].adapter.type
                    if adapter_type not in supported:
                        problems.append(
                            f"node {node.id}: adapter type {adapter_type!r} for "
                            f"{ref} is not supported by engine "
                            f"{getattr(self.engine, 'name', 'unknown')}"
                        )
        return problems

    def _flow_of_record(self, record: Mapping[str, Any]) -> Workflow:
        ref = f"{record.get('template_id')}@{record.get('template_version')}"
        return self.find_flow(ref)

    # --------------------------------------------------------------- lifecycle
    def submit(
        self,
        flow: Workflow,
        *,
        params: Mapping[str, Any] | None = None,
        services: Iterable[str] = (),
        instance_id: str | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._ensure_runnable(flow)
        if instance_id is None:
            instance_id = self.registry.next_instance_id(flow.stage)
        if self.registry.exists(instance_id):
            existing = self.registry.get(instance_id)
            if existing is not None:
                if existing.get("status") in ACTIVE_RUN_STATUSES:
                    return self.advance(existing)
                return existing
        params = dict(params or {})
        params.setdefault("instance_id", instance_id)
        requirement_ids = params.get("requirement_ids")
        record = self.registry.create(
            instance_id,
            flow=flow,
            engine=getattr(self.engine, "name", "unknown"),
            params=params,
            services=[str(item) for item in services if str(item)],
            stage=flow.stage,
            requirement_id=params.get("requirement_id"),
            requirement_ids=requirement_ids if isinstance(requirement_ids, list) else None,
            task_id=params.get("task_id"),
            issue_id=params.get("issue_id"),
            change_id=params.get("change_id"),
            release_id=params.get("release_id"),
            parent_instance_id=params.get("parent_instance_id"),
            input_instance_ids=params.get("input_instance_ids"),
            supersedes=params.get("supersedes"),
        )
        record["_context"] = dict(context or {})
        return self.advance(record)

    def advance(self, record: Mapping[str, Any]) -> dict[str, Any]:
        instance_id = str(record["instance_id"])
        current = self.registry.get(instance_id) or dict(record)
        status = current.get("status")
        if status in TERMINAL_RUN_STATUSES:
            return current

        if status == "queued":
            metadata = {
                key: current.get(key) for key in (
                    "stage", "task_id", "issue_id", "change_id", "release_id"
                ) if current.get(key)
            }
            _, conflicts = self.locks.acquire_many(
                current.get("services") or [],
                instance_id,
                **metadata,
            )
            if conflicts:
                return self.registry.update(
                    instance_id,
                    blocked_by={
                        service: {
                            "instance_id": lock.get("instance_id"),
                            "task_id": lock.get("task_id"),
                        }
                        for service, lock in conflicts.items()
                    },
                )
            current = self.registry.update(
                instance_id,
                status="running",
                started_at=utc_now(),
                blocked_by=None,
            )
            status = "running"

        if status != "running":
            return current

        engine_run_id = current.get("engine_run_id")
        if engine_run_id:
            if not getattr(self.engine, "async_capable", False):
                return self._finish(
                    instance_id,
                    EngineResult(
                        status="failed",
                        engine_run_id=str(engine_run_id),
                        engine_status="interrupted",
                        diagnostics=[{
                            "code": "interrupted_engine_run",
                            "message": "local engine run was interrupted; start a new instance",
                        }],
                    ),
                )
            result = self.engine.poll(instance_id, str(engine_run_id))
            if result is None:
                return self.registry.update(
                    instance_id,
                    engine_status="unknown",
                )
            return self._apply_result(instance_id, result)

        workflow = self._flow_of_record(current)
        request = EngineRequest(
            instance_id=instance_id,
            workflow=workflow,
            params=current.get("params") or {},
            workspace=str(self.workspace),
            context={
                "stage": current.get("stage"),
                "requirement_id": current.get("requirement_id"),
                "task_id": current.get("task_id"),
                "issue_id": current.get("issue_id"),
                "change_id": current.get("change_id"),
            },
        )
        try:
            result = self.engine.start(request)
        except Exception as exc:  # engine failures must become durable failed runs
            result = EngineResult(
                status="failed",
                diagnostics=[{"code": "engine_error", "message": str(exc)}],
            )
        return self._apply_result(instance_id, result)

    def _apply_result(self, instance_id: str, result: EngineResult) -> dict[str, Any]:
        record = self.registry.get(instance_id)
        if record is None:
            raise DefinitionError(f"run not found: {instance_id}")
        if result.status == "running":
            if not result.engine_run_id:
                return self._finish(
                    instance_id,
                    EngineResult(
                        status="failed",
                        diagnostics=[{
                            "code": "missing_engine_run_id",
                            "message": "engine reported running without an engine_run_id",
                        }],
                    ),
                )
            return self.registry.update(
                instance_id,
                status="running",
                engine_run_id=result.engine_run_id,
                engine_status=result.engine_status or "running",
                outputs=dict(result.outputs),
                task_states=list(result.task_states),
                blocked_by=None,
            )
        return self._finish(instance_id, result)

    def _finish(self, instance_id: str, result: EngineResult) -> dict[str, Any]:
        record = self.registry.get(instance_id)
        if record is None:
            raise DefinitionError(f"run not found: {instance_id}")
        if result.status not in TERMINAL_ENGINE_STATUSES:
            raise DefinitionError(f"engine returned non-terminal status {result.status!r}")
        status = RUN_STATUS_BY_ENGINE_STATUS.get(result.status, "failed")
        finished_at = utc_now()
        error = None
        if status != "succeeded":
            diagnostics = list(result.diagnostics)
            error = {
                "code": (
                    str(diagnostics[0].get("code"))
                    if diagnostics and isinstance(diagnostics[0], Mapping)
                    else result.status
                ),
                "message": (
                    str(diagnostics[0].get("message"))
                    if diagnostics and isinstance(diagnostics[0], Mapping)
                    else f"engine ended with {result.status}"
                ),
                "diagnostics": diagnostics,
            }
        record = self.registry.update(
            instance_id,
            status=status,
            engine_run_id=result.engine_run_id or record.get("engine_run_id"),
            engine_status=result.engine_status or result.status,
            outputs=dict(result.outputs),
            evidence=list(result.evidence),
            artifacts=list(result.artifacts),
            findings=list(result.findings),
            diagnostics=list(result.diagnostics),
            next_actions=list(result.next_actions),
            task_states=list(result.task_states),
            error=error,
            finished_at=finished_at,
            duration_seconds=_duration_seconds(record.get("started_at"), finished_at),
        )
        self.locks.release_instance(instance_id)
        return record

    def tick(self) -> list[dict[str, Any]]:
        """Recover expired locks and advance queued/running runs once."""
        self.locks.recover_stale()
        advanced: list[dict[str, Any]] = []
        for record in self.registry.list():
            if record.get("status") not in ACTIVE_RUN_STATUSES:
                continue
            if record.get("engine") != getattr(self.engine, "name", None):
                continue
            advanced.append(self.advance(record))
        return advanced

    # ----------------------------------------------------------- task dispatch
    def submit_ready_tasks(self, requirement_id: str) -> list[dict[str, Any]]:
        from .dispatch import compute_dispatch

        flow = self.flow_for_stage("dev")
        self._ensure_runnable(flow)
        payload = compute_dispatch(self.workspace, requirement_id, apply_ready=True)
        submitted: list[dict[str, Any]] = []
        for item in payload.get("ready") or []:
            task_id = str(item.get("task_id") or "")
            if not task_id:
                continue
            if self.registry.find_one(
                stage="dev",
                task_id=task_id,
                statuses={"queued", "running", "succeeded"},
            ):
                continue
            services = [str(item.get("service_id"))] if item.get("service_id") else []
            record = self.submit(
                flow,
                params={"requirement_id": requirement_id, "task_id": task_id},
                services=services,
            )
            submitted.append({
                "plan": item,
                "instance_id": record["instance_id"],
                "record": record,
            })
        return submitted

    # ------------------------------------------------------------- change rerun
    def submit_change_reruns(
        self,
        change_id: str,
        *,
        dry_run: bool = False,
    ) -> list[dict[str, Any]]:
        path = self.workspace / "knowledge" / "changes" / f"{change_id}.yaml"
        change = _read_yaml(path)
        if not isinstance(change, dict):
            raise DefinitionError(f"change not found: {change_id}")
        if change.get("status") not in {"applied", "applying"}:
            raise DefinitionError(
                f"change {change_id} status is {change.get('status')}; "
                "apply it before scheduling reruns"
            )
        plan = derive_rerun_plan(self.workspace, change)
        results: list[dict[str, Any]] = []
        for item in plan:
            stage = str(item.get("stage"))
            existing = self._existing_rerun(item)
            if existing is not None:
                results.append({
                    "plan": item,
                    "instance_id": existing.get("instance_id"),
                    "record": existing,
                    "skipped": "already scheduled",
                })
                continue
            flow = self.flow_for_stage(stage)
            instance_id = self.registry.next_instance_id(stage)
            params: dict[str, Any] = {
                "requirement_id": item.get("requirement_id"),
                "change_id": change_id,
            }
            for key in ("task_id", "issue_id", "case_ids"):
                if item.get(key) not in (None, [], ""):
                    params[key] = item[key]
            if dry_run:
                results.append({
                    "plan": item,
                    "instance_id": instance_id,
                    "flow": {"id": flow.id, "version": flow.version},
                    "services": list(item.get("service_ids") or []),
                    "dry_run": True,
                })
                continue
            record = self.submit(
                flow,
                params=params,
                services=item.get("service_ids") or [],
            )
            results.append({
                "plan": item,
                "instance_id": record["instance_id"],
                "record": record,
            })
        return results

    def _existing_rerun(self, item: Mapping[str, Any]) -> dict[str, Any] | None:
        for record in self.registry.list():
            if record.get("status") not in {"queued", "running", "succeeded"}:
                continue
            if not _run_matches_item(record, item):
                continue
            return record
        return None


def _run_matches_item(record: Mapping[str, Any], item: Mapping[str, Any]) -> bool:
    params = record.get("params") or {}
    if record.get("stage") != item.get("stage"):
        return False
    if record.get("change_id") != item.get("change_id") \
            and params.get("change_id") != item.get("change_id"):
        return False
    if record.get("requirement_id") != item.get("requirement_id") \
            and params.get("requirement_id") != item.get("requirement_id"):
        return False
    if item.get("stage") == "dev":
        return record.get("task_id") == item.get("task_id") \
            or params.get("task_id") == item.get("task_id")
    if item.get("stage") == "fix":
        return record.get("issue_id") == item.get("issue_id") \
            or params.get("issue_id") == item.get("issue_id")
    return True


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _load_policy(root: Path) -> dict[str, Any]:
    data = _read_yaml(root / "pipeline" / "policy.yaml")
    return data if isinstance(data, dict) else {}


def build_engine(
    name: str,
    root: Path,
    capabilities: Mapping[str, CapabilityContract],
    bindings: Sequence[AdapterBinding],
    *,
    engine_command: str | None = None,
) -> Engine:
    if name == "local":
        return LocalEngine(
            root,
            capabilities=capabilities,
            bindings=bindings,
            run_dir=root / "knowledge" / "pipeline" / "engine-runs",
        )
    if name == "dsh":
        if not engine_command:
            raise DefinitionError(
                "the DSH engine requires --engine-command: a host bridge that "
                "registers and runs SOP templates"
            )
        adapter = root / "pipeline" / "adapters" / "dsh.py"
        if not adapter.is_file():
            raise DefinitionError(f"DSH adapter not found: {adapter}")
        spec = importlib.util.spec_from_file_location("pipeline_dsh_adapter", adapter)
        if spec is None or spec.loader is None:
            raise DefinitionError(f"cannot load DSH adapter: {adapter}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.DshEngine(
            root,
            capabilities=capabilities,
            bindings={binding.capability: binding for binding in bindings},
            bridge_command=engine_command,
        )
    raise DefinitionError(f"unknown engine: {name}")


def _add_definition_arguments(parser: argparse.ArgumentParser, root: Path) -> None:
    del root
    parser.add_argument("--flow", type=Path, default=None)
    parser.add_argument("--flow-id", default=None)
    parser.add_argument("--capabilities", type=Path, default=None)
    parser.add_argument("--bindings", type=Path, default=None)
    parser.add_argument("--engine", choices=["local", "dsh"], default="local")
    parser.add_argument("--engine-command", default=None)
    parser.add_argument("--json", action="store_true")


def _scheduler_from_args(args: argparse.Namespace) -> Scheduler:
    root = Path(args.project_root).expanduser().resolve()
    flows = load_workflows(args.flow or root / "pipeline" / "flows")
    capabilities = load_capabilities(
        args.capabilities or root / "pipeline" / "capabilities.yaml"
    )
    bindings = load_bindings(args.bindings or root / "pipeline" / "bindings.yaml")
    engine = build_engine(
        args.engine,
        root,
        capabilities,
        bindings,
        engine_command=args.engine_command,
    )
    return Scheduler(
        root,
        flows=flows,
        capabilities=capabilities,
        bindings=bindings,
        engine=engine,
        policy=_load_policy(root),
    )


def _select_flow(flows: Mapping[str, Workflow], wanted: str | None) -> Workflow:
    if wanted is None:
        if len(flows) == 1:
            return next(iter(flows.values()))
        raise DefinitionError("flow set defines multiple flows; pass --flow-id")
    if wanted in flows:
        return flows[wanted]
    matches = [
        flow for ref, flow in flows.items()
        if ref.split("@", 1)[0] == wanted
    ]
    if len(matches) == 1:
        return matches[0]
    raise DefinitionError(f"flow not found or ambiguous: {wanted}")


def _parser(root: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop_runtime schedule")
    parser.add_argument("--project-root", default=".")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="submit one flow instance")
    _add_definition_arguments(start, root)
    start.add_argument("--params", default="{}")
    start.add_argument("--services", default="")
    start.add_argument("--instance-id", default=None)
    tasks = sub.add_parser("tasks", help="submit runs for ready service queue heads")
    _add_definition_arguments(tasks, root)
    tasks.add_argument("--requirement", required=True)
    change = sub.add_parser("change", help="submit reruns required by an applied change")
    _add_definition_arguments(change, root)
    change.add_argument("--change", required=True)
    change.add_argument("--dry-run", action="store_true")
    tick = sub.add_parser("tick", help="advance queued/running runs once")
    _add_definition_arguments(tick, root)
    status = sub.add_parser("status", help="show run registry and service locks")
    status.add_argument("--json", action="store_true")
    return parser


def _emit(payload: Mapping[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return
    print(yaml.safe_dump(dict(payload), allow_unicode=True, sort_keys=False))


def main(argv: list[str] | None = None) -> int:
    root = Path.cwd()
    args = _parser(root).parse_args(argv)
    root = Path(args.project_root).expanduser().resolve()
    try:
        if args.command == "status":
            registry = RunRegistry(root)
            payload = {
                "ok": True,
                "runs": registry.list(),
                "locks": LockManager(root).active(),
            }
        else:
            scheduler = _scheduler_from_args(args)
            if args.command == "start":
                flow = _select_flow(scheduler.flows, args.flow_id)
                try:
                    params = json.loads(args.params)
                except json.JSONDecodeError as exc:
                    raise DefinitionError(f"--params must be a JSON object: {exc}") from exc
                if not isinstance(params, dict):
                    raise DefinitionError("--params must be a JSON object")
                services = [item.strip() for item in args.services.split(",") if item.strip()]
                payload = scheduler.submit(
                    flow,
                    params=params,
                    services=services,
                    instance_id=args.instance_id,
                )
                payload = {"ok": payload.get("status") == "succeeded", "run": payload}
            elif args.command == "tasks":
                runs = scheduler.submit_ready_tasks(args.requirement)
                payload = {"ok": True, "submitted": runs}
            elif args.command == "change":
                runs = scheduler.submit_change_reruns(
                    args.change,
                    dry_run=args.dry_run,
                )
                payload = {"ok": True, "reruns": runs}
            else:
                runs = scheduler.tick()
                payload = {"ok": True, "advanced": runs}
        _emit(payload, getattr(args, "json", False))
        return 0 if payload.get("ok", True) else 1
    except (ClosedLoopError, ValueError, OSError) as exc:
        payload = {"ok": False, "error": str(exc)}
        _emit(payload, getattr(args, "json", False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
