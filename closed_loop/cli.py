"""Command line entry point for the closed-loop framework."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .definitions import (
    load_bindings,
    load_builtin_check_contracts,
    load_builtin_rule_packs,
    load_capabilities,
    load_check_bindings,
    load_check_contracts,
    load_data,
    load_findings,
    load_rule_packs,
    load_waivers,
    load_workflows,
    parse_datetime,
)
from .errors import ClosedLoopError
from .models import GateResult, ValidationProblem, Workflow
from .rules import collect_rules, evaluate_rules
from .runner import Runner
from .workflow import validate_workflow


def _emit(payload: dict[str, Any], args: argparse.Namespace) -> None:
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    for line in _human_lines(payload):
        print(line)


def _human_lines(payload: dict[str, Any]) -> list[str]:
    if "error" in payload:
        return [f"ERROR: {payload['error']}"]
    if "workflows" in payload:
        lines: list[str] = []
        for item in payload["workflows"]:
            lines.append(
                f"{'PASS' if item['valid'] else 'FAIL'} {item['workflow']}"
            )
            for problem in item["problems"]:
                lines.append(f"  [{problem['code']}] {problem['message']}")
        return lines
    if "run" in payload:
        run = payload["run"]
        lines = [f"RUN {run['run_id']} {run['status']}"]
        for node in run["nodes"]:
            lines.append(f"  {node['status']:10} {node['id']} ({node['uses']})")
        lines.append(f"  record: {payload['record_path']}")
        return lines
    if "rules" in payload:
        lines = [f"GATE {'PASS' if payload['passed'] else 'FAIL'}"]
        for rule in payload["rules"]:
            lines.append(f"  {rule['status']:14} {rule['rule_id']}")
            for reason in rule.get("reasons", []):
                lines.append(f"    - {reason}")
        for error in payload.get("errors", []):
            lines.append(f"  blocking: {error}")
        return lines
    if "problems" in payload:
        lines = [
            f"{'PASS' if payload['ok'] else 'FAIL'} "
            f"{payload['document_type']}/{payload['variant']}"
        ]
        for problem in payload["problems"]:
            lines.append(f"  [{problem['code']}] {problem['message']}")
        return lines
    return json.dumps(payload, ensure_ascii=False, indent=2).splitlines()


def _cmd_validate_flow(args: argparse.Namespace) -> int:
    workflows = load_workflows(args.workflow)
    capabilities = load_capabilities(args.capabilities)
    bindings = load_bindings(args.bindings)
    results = []
    for ref, workflow in workflows.items():
        problems = validate_workflow(workflow, capabilities, bindings)
        results.append(
            {
                "workflow": ref,
                "valid": not problems,
                "problems": [asdict(problem) for problem in problems],
            }
        )
    ok = all(item["valid"] for item in results)
    _emit({"ok": ok, "workflows": results}, args)
    return 0 if ok else 1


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
    _emit(payload, args)
    return 0 if payload["ok"] else 1


def _parse_as_of(value: str | None) -> datetime | None:
    if value is None:
        return None
    return parse_datetime(value, Path("<--as-of>"), "as-of")


def _cmd_evaluate_rules(args: argparse.Namespace) -> int:
    packs = {}
    if args.include_builtin:
        packs.update(load_builtin_rule_packs())
    if args.rules:
        packs.update(load_rule_packs(args.rules))
    if not packs:
        raise ClosedLoopError("no rule packs selected; pass --rules or --include-builtin")

    data = {}
    if args.document:
        from .extract import extract_document

        data = extract_document(args.document)
    if args.data:
        extra = load_data(args.data)
        if not isinstance(extra, dict):
            raise ClosedLoopError("rule evaluation data must be a mapping")
        data = {**data, **extra}
    findings = list(load_findings(args.findings)) if args.findings else []
    if args.check_bindings:
        from .check_runner import run_check_adapters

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
    _emit(_gate_payload(result), args)
    return 0 if result.passed else 1


def _gate_payload(result: GateResult) -> dict[str, Any]:
    return {
        "passed": result.passed,
        "rules": [asdict(rule) for rule in result.rules],
        "errors": list(result.errors),
    }


def _cmd_trace(args: argparse.Namespace) -> int:
    from .traceability import main as trace_main

    return trace_main(args.arguments)


def _cmd_issue(args: argparse.Namespace) -> int:
    from .issues import main as issue_main

    return issue_main(args.arguments)


def _cmd_control(args: argparse.Namespace) -> int:
    from .control import main as control_main

    return control_main(args.arguments)


def _cmd_change(args: argparse.Namespace) -> int:
    from .changes import main as change_main

    return change_main(args.arguments)


def _cmd_validate_profile(args: argparse.Namespace) -> int:
    try:
        from document_contracts import DefinitionResolver, ResourceRoot
        from document_contracts.errors import DocumentContractError
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ClosedLoopError(
            "validate-profile requires the document_contracts package"
        ) from exc

    from .profiles import validate_profile

    roots = [ResourceRoot(scope, path) for scope, path in args.root]
    try:
        definition = DefinitionResolver(roots).resolve(
            args.document_type, args.variant
        )
    except DocumentContractError as exc:
        raise ClosedLoopError(str(exc)) from exc
    rule_packs = load_builtin_rule_packs()
    if args.rules:
        rule_packs.update(load_rule_packs(args.rules))
    check_contracts = load_builtin_check_contracts()
    if args.checks:
        check_contracts.update(load_check_contracts(args.checks))
    problems: list[ValidationProblem] = validate_profile(
        definition, rule_packs, check_contracts
    )
    payload = {
        "ok": not problems,
        "document_type": definition.document_type,
        "variant": definition.variant,
        "contract": definition.contract,
        "version": definition.version,
        "rule_packs": list(definition.rule_packs),
        "evidence_slots": list(definition.evidence_slots),
        "problems": [asdict(problem) for problem in problems],
    }
    _emit(payload, args)
    return 0 if payload["ok"] else 1


def _cmd_extract(args: argparse.Namespace) -> int:
    from .extract import extract_document

    _emit(extract_document(args.document), args)
    return 0


def _root(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError(
            "root must use SCOPE=PATH, for example project=./knowledge/templates"
        )
    scope, raw_path = value.split("=", 1)
    if not scope.strip() or not raw_path.strip():
        raise argparse.ArgumentTypeError("root must use non-empty SCOPE=PATH")
    return scope.strip(), Path(raw_path).resolve()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m closed_loop")
    sub = parser.add_subparsers(dest="command", required=True)

    validate_flow = sub.add_parser(
        "validate-flow", help="validate workflow capabilities, dependencies, and bindings"
    )
    validate_flow.add_argument("--workflow", type=Path, required=True)
    validate_flow.add_argument("--capabilities", type=Path, required=True)
    validate_flow.add_argument("--bindings", type=Path, required=True)
    validate_flow.add_argument("--json", action="store_true")
    validate_flow.set_defaults(handler=_cmd_validate_flow)

    run = sub.add_parser(
        "run", help="run a workflow with local command adapters"
    )
    run.add_argument("--workflow", type=Path, required=True)
    run.add_argument("--workflow-id", default=None)
    run.add_argument("--capabilities", type=Path, required=True)
    run.add_argument("--bindings", type=Path, required=True)
    run.add_argument("--workspace", type=Path, default=Path("."))
    run.add_argument("--run-id", default=None)
    run.add_argument("--run-dir", type=Path, default=None)
    run.add_argument("--json", action="store_true")
    run.set_defaults(handler=_cmd_run)

    evaluate = sub.add_parser(
        "evaluate-rules", help="evaluate rule packs against a canonical artifact model"
    )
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

    validate_profile = sub.add_parser(
        "validate-profile", help="resolve a profile and verify its rule packs"
    )
    validate_profile.add_argument("--document-type", required=True)
    validate_profile.add_argument("--variant", default="default")
    validate_profile.add_argument(
        "--root", action="append", type=_root, required=True
    )
    validate_profile.add_argument("--rules", type=Path, default=None)
    validate_profile.add_argument("--checks", type=Path, default=None)
    validate_profile.add_argument("--json", action="store_true")
    validate_profile.set_defaults(handler=_cmd_validate_profile)

    extract = sub.add_parser(
        "extract", help="extract stable section IDs from a Markdown artifact"
    )
    extract.add_argument("--document", type=Path, required=True)
    extract.add_argument("--json", action="store_true")
    extract.set_defaults(handler=_cmd_extract)

    trace = sub.add_parser(
        "trace", help="requirement / AC / test-case traceability and case results"
    )
    trace.add_argument("arguments", nargs=argparse.REMAINDER)
    trace.set_defaults(handler=_cmd_trace)

    issue = sub.add_parser(
        "issue", help="defect lifecycle, guard binding, and issue records"
    )
    issue.add_argument("arguments", nargs=argparse.REMAINDER)
    issue.set_defaults(handler=_cmd_issue)

    control = sub.add_parser(
        "control", help="deterministic control-plane commands (gates, change apply, dispatch)"
    )
    control.add_argument("arguments", nargs=argparse.REMAINDER)
    control.set_defaults(handler=_cmd_control)

    change = sub.add_parser(
        "change", help="create, assess, approve, and validate CHG change requests"
    )
    change.add_argument("arguments", nargs=argparse.REMAINDER)
    change.set_defaults(handler=_cmd_change)

    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    # These commands own their nested argument grammar. Route them before the
    # outer parser so option-like arguments (e.g. ``--project-root``) are not
    # consumed or rejected by the framework parser.
    if arguments and arguments[0] == "trace":
        from .traceability import main as trace_main

        return trace_main(arguments[1:])
    if arguments and arguments[0] == "issue":
        from .issues import main as issue_main

        return issue_main(arguments[1:])
    if arguments and arguments[0] == "control":
        from .control import main as control_main

        return control_main(arguments[1:])
    if arguments and arguments[0] == "change":
        from .changes import main as change_main

        return change_main(arguments[1:])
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
        payload = {"ok": False, "error": str(exc)}
        if getattr(args, "json", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
