#!/usr/bin/env python3
"""Validate and run the book-reservation end-to-end example.

The driver composes the design-time definitions, the project workspace and the
local runner to demonstrate the full loop:

    validate definitions -> copy project -> run flow -> evaluate rule packs

Copy this directory to build your own example: edit definitions/ and
project/adapters/, then run this script with --output.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

EXAMPLE_DIR = Path(__file__).resolve().parent
PROJECT_SRC = EXAMPLE_DIR / "project"
DEFINITIONS = EXAMPLE_DIR / "definitions"


def _framework_candidates() -> list[Path]:
    candidates: list[Path] = []
    explicit = os.environ.get("HARNESS_FRAMEWORK_ROOT")
    if explicit:
        candidates.append(Path(explicit).expanduser().resolve())
    if len(EXAMPLE_DIR.parents) >= 2:
        inferred = EXAMPLE_DIR.parents[1]
        if inferred not in candidates:
            candidates.append(inferred)
    return candidates


for _candidate in _framework_candidates():
    for _folder, _package in (
        ("contracts", "document_contracts"),
        ("kernel", "closed_loop"),
        ("runtime", "closed_loop_runtime"),
    ):
        _path = _candidate / _folder
        if (_path / _package).is_dir() and str(_path) not in sys.path:
            sys.path.insert(0, str(_path))

try:
    import yaml

    from closed_loop.definitions import (
        load_bindings,
        load_capabilities,
        load_rule_packs,
        load_workflows,
    )
    from closed_loop.errors import ClosedLoopError
    from closed_loop.rules import evaluate_rules
    from closed_loop.workflow import validate_workflow
    from closed_loop_runtime.engines import EngineRequest, LocalEngine
except ModuleNotFoundError as exc:  # pragma: no cover - user-facing guard
    raise SystemExit(
        "无法导入框架包。请先安装框架（python framework/install.py），"
        "或设置 HARNESS_FRAMEWORK_ROOT 指向 framework/ 源码目录。\n"
        f"原始错误: {exc}"
    ) from exc


def _resolve_requirement_id(project: Path, requested: str | None) -> str:
    root = project / "knowledge" / "requirements"
    available = sorted(path.parent.name for path in root.glob("*/intake.md"))
    if requested:
        if requested not in available:
            raise ValueError(
                f"project/knowledge/requirements 下没有 {requested}/intake.md；"
                f"可用: {', '.join(available) or '<空>'}"
            )
        return requested
    if not available:
        raise ValueError("project/knowledge/requirements 下没有 */intake.md")
    if len(available) > 1:
        raise ValueError(
            "存在多个需求，请用 --requirement 指定: " + ", ".join(available)
        )
    return available[0]


def _instance_ids(requirement_id: str) -> tuple[str, str]:
    match = re.fullmatch(r"REQ-(\d{8})-\d{3}", requirement_id)
    if not match:
        raise ValueError(f"requirement_id 不符合 REQ-YYYYMMDD-NNN: {requirement_id!r}")
    date = match.group(1)
    return f"INST-DEV-{date}-001", f"REL-{date}-001"


def _policy_problems(flow, capabilities, policy) -> list[str]:
    problems: list[str] = []
    gates = policy.get("gates")
    if not isinstance(gates, dict) or not gates:
        return ["policy.yaml 缺少 gates 映射"]
    for gate_name in flow.gates:
        if gate_name not in gates:
            problems.append(f"flow 声明了 gate {gate_name}，policy.yaml 中没有定义")
    for gate_name, gate in gates.items():
        if not isinstance(gate, dict):
            problems.append(f"gate {gate_name} 必须是映射")
            continue
        owner = gate.get("owner")
        if owner not in capabilities:
            problems.append(
                f"gate {gate_name} 的 owner {owner!r} 不是 capabilities.yaml 中的能力契约"
            )
        checks = gate.get("checks")
        if not isinstance(checks, list) or not checks:
            problems.append(f"gate {gate_name} 需要非空的 checks 列表")
    return problems


def _validate():
    flows = load_workflows(DEFINITIONS / "flows")
    flow = flows.get("book-reservation@1")
    if flow is None:
        raise ValueError("definitions/flows 中没有 book-reservation@1")
    capabilities = load_capabilities(DEFINITIONS / "capabilities.yaml")
    bindings = load_bindings(DEFINITIONS / "bindings.demo.yaml")
    skills_bindings = load_bindings(DEFINITIONS / "bindings.skills.yaml")
    rule_packs = load_rule_packs(DEFINITIONS / "rules.yaml")
    policy = yaml.safe_load((DEFINITIONS / "policy.yaml").read_text(encoding="utf-8")) or {}

    problems: list[str] = []
    for label, candidate in (("demo", bindings), ("skills", skills_bindings)):
        for problem in validate_workflow(flow, capabilities, candidate):
            problems.append(f"[{label}] {problem.code}: {problem.message}")
    problems.extend(f"[policy] {item}" for item in _policy_problems(flow, capabilities, policy))
    if problems:
        print("定义校验失败:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return None
    print(
        f"定义校验 PASS: flow={flow.id}@{flow.version} "
        f"nodes={len(flow.nodes)} capabilities={len(capabilities)} "
        f"bindings={len(bindings)} (demo) / {len(skills_bindings)} (skills)"
    )
    return flow, capabilities, bindings, rule_packs


def _prepare_workspace(output: Path, force: bool) -> None:
    protected = {
        EXAMPLE_DIR.resolve(),
        EXAMPLE_DIR.parent.resolve(),
        EXAMPLE_DIR.parents[1].resolve(),
    }
    for path in protected:
        if output == path or path.is_relative_to(output):
            raise ValueError(f"输出目录不能是示例/框架/仓库目录或其父目录: {output}")
    if output.exists():
        if not force:
            raise ValueError(
                f"输出目录已存在: {output}\n使用 --force 覆盖，或换一个 --output 目录"
            )
        shutil.rmtree(output)
    shutil.copytree(PROJECT_SRC, output)


def _print_rule_gate(artifact_type: str, gate) -> None:
    print(f"规则评估 [{artifact_type}] GATE {'PASS' if gate.passed else 'FAIL'}")
    for rule in gate.rules:
        print(f"    {rule.status:14} {rule.rule_id}")
        for reason in rule.reasons:
            print(f"      - {reason}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行图书预约端到端案例")
    parser.add_argument(
        "--output",
        default=None,
        help="输出工作区目录（默认: 本案例目录下的 work/）",
    )
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出目录")
    parser.add_argument(
        "--requirement",
        default=None,
        help="需求目录名（默认取 project/knowledge/requirements 下唯一需求）",
    )
    args = parser.parse_args(argv)

    try:
        requirement_id = _resolve_requirement_id(PROJECT_SRC, args.requirement)
        instance_id, release_id = _instance_ids(requirement_id)
        validated = _validate()
    except (ValueError, ClosedLoopError, yaml.YAMLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if validated is None:
        return 1
    flow, capabilities, bindings, rule_packs = validated

    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else (EXAMPLE_DIR / "work").resolve()
    )
    try:
        _prepare_workspace(output, args.force)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    params = {
        "instance_id": instance_id,
        "requirement_id": requirement_id,
        "release_id": release_id,
    }
    try:
        engine = LocalEngine(
            output,
            capabilities=capabilities,
            bindings=bindings,
            run_dir=output / "knowledge" / "pipeline" / "runs",
        )
        result = engine.start(
            EngineRequest(
                instance_id=instance_id,
                workflow=flow,
                params=params,
                workspace=str(output),
            )
        )
    except ClosedLoopError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    record = result.node_record or {}

    print("")
    print(f"流程: {flow.id}@{flow.version}")
    print(f"实例: {instance_id}  需求: {requirement_id}  发布: {release_id}")
    print(f"工作区: {output}")
    print("")
    nodes = record.get("nodes") or []
    for node in nodes:
        status = node.get("status", "unknown")
        print(f"  {status:10} {node['id']:10} {node.get('uses', '')}")
        for diagnostic in (node.get("result") or {}).get("diagnostics") or []:
            print(f"      [{diagnostic.get('code')}] {diagnostic.get('message')}")

    if record.get("status") != "succeeded":
        print("")
        print("流程未通过，工作区保留用于排查。", file=sys.stderr)
        return 1

    rule_ok = True
    print("")
    for artifact_type, relative_path in (
        (
            "requirement",
            Path("knowledge") / "requirements" / requirement_id / "requirement.yaml",
        ),
        (
            "design",
            Path("knowledge") / "requirements" / requirement_id / "design" / "design.yaml",
        ),
    ):
        path = output / relative_path
        if not path.is_file():
            print(f"规则评估 [{artifact_type}] 失败: 缺少 {relative_path}")
            rule_ok = False
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        gate = evaluate_rules(rule_packs.values(), data, artifact_type=artifact_type)
        _print_rule_gate(artifact_type, gate)
        if not gate.passed:
            rule_ok = False
    if not rule_ok:
        print("")
        print("规则评估未通过。", file=sys.stderr)
        return 1

    artifacts: list[str] = []
    for node in nodes:
        for artifact in (node.get("result") or {}).get("artifacts") or []:
            path = artifact.get("path")
            if path and path not in artifacts:
                artifacts.append(path)
    print("")
    print("生成的关键文件:")
    for path in artifacts:
        print(f"  {output / path}")
    print("")
    print("EXAMPLE PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
