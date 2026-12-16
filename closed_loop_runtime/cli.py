#!/usr/bin/env python3
"""Runtime CLI: scheduling, locks, runs, dispatch, and check execution."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from closed_loop.definitions import (
    load_bindings,
    load_builtin_rule_packs,
    load_capabilities,
    load_check_bindings,
    load_data,
    load_findings,
    load_rule_packs,
    load_waivers,
    load_workflows,
    parse_datetime,
)
from closed_loop.errors import ClosedLoopError
from closed_loop.models import GateResult, Workflow
from closed_loop.rules import collect_rules, evaluate_rules
from closed_loop.run_contract import INSTANCE_STAGE, INSTANCE_ID_PATTERN
from .check_runner import run_check_adapters
from .dispatch import compute_dispatch
from .locks import LockManager
from .registry import RunRegistry
from .runner import Runner


def _json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _parse_as_of(value: str | None) -> datetime | None:
    if value is None:
        return None
    return parse_datetime(value, Path("<--as-of>"), "as-of")


def _select_workflow(workflows: dict[str, Workflow], wanted: str | None) -> Workflow:
    if wanted is None:
        if len(workflows) == 1:
            return next(iter(workflows.values()))
        raise ClosedLoopError(
            "workflow file defines multiple workflows; pass --workflow-id"
        )
    if wanted in workflows:
        return workflows[wanted]
    matches = [
        workflow for ref, workflow in workflows.items()
        if ref.split("@", 1)[0] == wanted
    ]
    if len(matches) == 1:
        return matches[0]
    raise ClosedLoopError(
        f"workflow not found or ambiguous: {wanted}; available: "
        + ", ".join(workflows)
    )


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run-{stamp}-{uuid.uuid4().hex[:6]}"


def _cmd_run(args: argparse.Namespace) -> int:
    workflows = load_workflows(args.workflow)
    workflow = _select_workflow(workflows, args.workflow_id)
    capabilities = load_capabilities(args.capabilities)
    bindings = load_bindings(args.bindings)
    run_id = args.run_id or _new_run_id()
    runner = Runner(
        args.workspace,
        capabilities=capabilities,
        bindings=bindings,
        run_dir=args.run_dir,
    )
    record = runner.run(workflow, run_id)
    payload = {
        "ok": record["status"] == "succeeded",
        "run_id": run_id,
        "record_path": str(runner.run_dir / f"{run_id}.yaml"),
        "run": record,
    }
    if args.json:
        _json(payload)
    else:
        print(f"RUN {run_id} {record['status']}")
        for node in record.get("nodes") or []:
            print(f"  {node['status']:10} {node['id']} ({node['uses']})")
        print(f"  record: {payload['record_path']}")
    return 0 if payload["ok"] else 1


def _cmd_dispatch(args: argparse.Namespace) -> int:
    root = Path(args.project_root).expanduser().resolve()
    payload = compute_dispatch(root, args.requirement, args.apply)
    if args.json:
        _json(payload)
    else:
        for item in payload.get("ready") or []:
            print(f"READY {item['task_id']} ({item['service_id']})")
        for task_id, reasons in (payload.get("blocked_by") or {}).items():
            print(f"BLOCKED {task_id}: {', '.join(str(item) for item in reasons)}")
    return 0


def _cmd_next_instance_id(args: argparse.Namespace) -> int:
    root = Path(args.project_root).expanduser().resolve()
    instance_id = RunRegistry(root).next_instance_id(args.stage, date=args.date)
    if args.json:
        _json({"ok": True, "instance_id": instance_id})
    else:
        print(instance_id)
    return 0


def _cmd_register_run(args: argparse.Namespace) -> int:
    root = Path(args.project_root).expanduser().resolve()
    registry = RunRegistry(root)
    if args.stage not in INSTANCE_STAGE:
        raise ClosedLoopError(f"unknown stage: {args.stage}")
    requirement_ids = (
        [item.strip() for item in args.requirements.split(",") if item.strip()]
        if args.requirements else None
    )
    params = {
        key: value for key, value in {
            "requirement_id": args.requirement,
            "requirement_ids": requirement_ids,
            "task_id": args.task,
            "issue_id": args.issue,
            "change_id": args.change,
            "release_id": args.release,
        }.items() if value not in (None, [])
    }
    existing = registry.get(args.instance)
    if existing is None:
        flow = SimpleNamespace(
            id=args.template,
            version=int(args.template_version),
            stage=args.stage,
        )
        record = registry.create(
            args.instance,
            flow=flow,
            engine=args.engine,
            params=params,
            stage=args.stage,
            requirement_id=args.requirement,
            requirement_ids=requirement_ids,
            task_id=args.task,
            issue_id=args.issue,
            change_id=args.change,
            release_id=args.release,
        )
        if args.engine_run:
            record = registry.update(args.instance, engine_run_id=args.engine_run)
    else:
        updates: dict[str, Any] = {}
        if args.engine_run and not existing.get("engine_run_id"):
            updates["engine_run_id"] = args.engine_run
        for key, value in params.items():
            if value not in (None, []) and not existing.get(key):
                updates[key] = value
        record = registry.update(args.instance, **updates) if updates else existing
    _json({
        "ok": True,
        **{
            key: value for key, value in record.items()
            if not str(key).startswith("_") and key in {
                "instance_id", "engine", "engine_run_id", "template_id",
                "template_version", "stage", "status", "params",
            }
        },
    })
    return 0


def _cmd_close_run(args: argparse.Namespace) -> int:
    root = Path(args.project_root).expanduser().resolve()
    registry = RunRegistry(root)
    record = registry.get(args.instance)
    if record is None:
        raise ClosedLoopError(f"run not found: {args.instance}")
    gates = [
        item for item in (record.get("gate_results") or [])
        if isinstance(item, dict)
    ]
    if args.gate:
        gate_result = {
            "gate": args.gate,
            "status": args.gate_status or "PASS",
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "instance_id": args.instance,
            "failures": [],
        }
        gates = [item for item in gates if item.get("gate") != args.gate] + [gate_result]
    finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    duration = None
    if record.get("started_at"):
        try:
            start = datetime.fromisoformat(str(record["started_at"]).replace("Z", "+00:00"))
            end = datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
            duration = max(0.0, (end - start).total_seconds())
        except ValueError:
            duration = None
    record = registry.update(
        args.instance,
        status=args.status,
        finished_at=finished_at,
        gate_results=gates,
        duration_seconds=duration,
    )
    released = LockManager(root).release_instance(args.instance)
    _json({
        "ok": True,
        "command": "close-run",
        "instance_id": args.instance,
        "status": args.status,
        "released_locks": released,
    })
    return 0


def _gate_payload(result: GateResult) -> dict[str, Any]:
    return {
        "passed": result.passed,
        "rules": [asdict(rule) for rule in result.rules],
        "errors": list(result.errors),
    }


def _cmd_evaluate_rules(args: argparse.Namespace) -> int:
    packs = {}
    if args.include_builtin:
        packs.update(load_builtin_rule_packs())
    if args.rules:
        packs.update(load_rule_packs(args.rules))
    if not packs:
        raise ClosedLoopError("no rule packs selected; pass --rules or --include-builtin")
    data: dict[str, Any] = {}
    if args.document:
        from closed_loop.extract import extract_document

        data = extract_document(args.document)
    if args.data:
        extra = load_data(args.data)
        if not isinstance(extra, dict):
            raise ClosedLoopError("rule evaluation data must be a mapping")
        data = {**data, **extra}
    findings = list(load_findings(args.findings)) if args.findings else []
    if args.check_bindings:
        rules = collect_rules(packs.values(), args.artifact_type)
        findings.extend(
            run_check_adapters(
                rules,
                data,
                load_check_bindings(args.check_bindings),
                artifact_type=args.artifact_type,
            )
        )
    waivers = load_waivers(args.waivers) if args.waivers else ()
    result = evaluate_rules(
        packs.values(),
        data,
        findings=findings,
        waivers=waivers,
        artifact_type=args.artifact_type,
        as_of=_parse_as_of(args.as_of),
    )
    payload = _gate_payload(result)
    if args.json:
        _json(payload)
    else:
        print(f"GATE {'PASS' if result.passed else 'FAIL'}")
        for rule in result.rules:
            print(f"  {rule.status:14} {rule.rule_id}")
        for error in result.errors:
            print(f"  blocking: {error}")
    return 0 if result.passed else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop_runtime")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run a workflow with local command adapters")
    run.add_argument("--workflow", type=Path, required=True)
    run.add_argument("--workflow-id", default=None)
    run.add_argument("--capabilities", type=Path, required=True)
    run.add_argument("--bindings", type=Path, required=True)
    run.add_argument("--workspace", type=Path, default=Path("."))
    run.add_argument("--run-id", default=None)
    run.add_argument("--run-dir", type=Path, default=None)
    run.add_argument("--json", action="store_true")
    run.set_defaults(handler=_cmd_run)

    dispatch = sub.add_parser("dispatch", help="compute ready tasks and per-service queues")
    dispatch.add_argument("--project-root", default=".")
    dispatch.add_argument("--requirement", default=None)
    dispatch.add_argument("--apply", action="store_true")
    dispatch.add_argument("--json", action="store_true")
    dispatch.set_defaults(handler=_cmd_dispatch)

    next_id = sub.add_parser("next-instance-id", help="allocate a logical instance id")
    next_id.add_argument("--project-root", default=".")
    next_id.add_argument("--stage", required=True, choices=sorted(INSTANCE_STAGE))
    next_id.add_argument("--date", default=None)
    next_id.add_argument("--json", action="store_true")
    next_id.set_defaults(handler=_cmd_next_instance_id)

    register = sub.add_parser("register-run", help="record an engine run id")
    register.add_argument("--project-root", default=".")
    register.add_argument("--instance", required=True)
    register.add_argument("--engine-run", default=None)
    register.add_argument("--engine", default="dsh-sop")
    register.add_argument("--template", required=True)
    register.add_argument("--template-version", type=int, default=1)
    register.add_argument("--stage", required=True, choices=sorted(INSTANCE_STAGE))
    register.add_argument("--requirement", default=None)
    register.add_argument("--requirements", default=None)
    register.add_argument("--task", default=None)
    register.add_argument("--issue", default=None)
    register.add_argument("--change", default=None)
    register.add_argument("--release", default=None)
    register.add_argument("--json", action="store_true")
    register.set_defaults(handler=_cmd_register_run)

    close = sub.add_parser("close-run", help="finish a run and release its locks")
    close.add_argument("--project-root", default=".")
    close.add_argument("--instance", required=True)
    close.add_argument("--status", required=True,
                       choices=["queued", "running", "paused", "succeeded", "failed", "aborted", "superseded"])
    close.add_argument("--gate", default=None)
    close.add_argument("--gate-status", default=None)
    close.add_argument("--json", action="store_true")
    close.set_defaults(handler=_cmd_close_run)

    evaluate = sub.add_parser("evaluate-rules", help="run check adapters and evaluate rule packs")
    evaluate.add_argument("--rules", type=Path, default=None)
    evaluate.add_argument("--include-builtin", action="store_true")
    evaluate.add_argument("--document", type=Path, default=None)
    evaluate.add_argument("--data", type=Path, default=None)
    evaluate.add_argument("--artifact-type", default=None)
    evaluate.add_argument("--findings", type=Path, default=None)
    evaluate.add_argument("--check-bindings", type=Path, default=None)
    evaluate.add_argument("--waivers", type=Path, default=None)
    evaluate.add_argument("--as-of", default=None)
    evaluate.add_argument("--json", action="store_true")
    evaluate.set_defaults(handler=_cmd_evaluate_rules)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "schedule":
        from .scheduler import main as schedule_main

        return schedule_main(arguments[1:])
    if arguments and arguments[0] == "lock":
        from .locks import main as lock_main

        return lock_main(arguments[1:])
    parser = _parser()
    args = parser.parse_args(arguments)
    try:
        return int(args.handler(args))
    except ClosedLoopError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
