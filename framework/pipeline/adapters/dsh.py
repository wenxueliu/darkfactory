#!/usr/bin/env python3
"""DSH engine adapter: compile neutral flows into DSH SOP template YAML drafts.

Flows live in ``pipeline/flows`` and contain no DSH fields. This adapter resolves
capability tokens through ``pipeline/bindings.yaml`` and emits the YAML accepted
by DSH ``sop_template create``. DSH-specific check packaging (for example the
host's refusal of script checks) is handled here, not in the flow definition.

Usage (source checkout):
    python3 framework/pipeline/adapters/dsh.py --root framework \
      --output framework/pipeline/dsh-templates

Installed projects keep the control plane at ``pipeline/`` and use the same
adapter as ``pipeline/adapters/dsh.py``.
"""

from __future__ import annotations

import argparse
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Mapping

import yaml

FRAMEWORK_ROOT = Path(__file__).resolve().parents[2]
# Source checkout: framework/{kernel,runtime,contracts}. Installed project:
# packages come from wheels and these directories simply do not exist.
for _package_root in (
    FRAMEWORK_ROOT / "kernel",
    FRAMEWORK_ROOT / "runtime",
    FRAMEWORK_ROOT / "contracts",
):
    if _package_root.is_dir() and str(_package_root) not in sys.path:
        sys.path.insert(0, str(_package_root))

from closed_loop.definitions import (
    load_bindings,
    load_capabilities,
    load_workflows,
)
from closed_loop_runtime.engines import BridgeEngine, EngineRequest
from closed_loop.models import AdapterBinding, Workflow
from closed_loop.workflow import validate_workflow


CAPABILITY_TOKEN = re.compile(r"\{\{capability:([a-z][a-z0-9_.-]*)@([0-9]+)\}\}")


def _resolve_tokens(
    text: str,
    capabilities: Mapping[str, Any],
    bindings: Mapping[str, AdapterBinding],
) -> str:
    def replace(match: re.Match[str]) -> str:
        capability = f"{match.group(1)}@{match.group(2)}"
        if capability not in capabilities:
            raise ValueError(f"unknown capability in flow: {capability}")
        binding = bindings.get(capability)
        if binding is None:
            raise ValueError(f"capability has no binding: {capability}")
        adapter = binding.adapter
        if adapter.type != "skill" or not adapter.name:
            raise ValueError(
                f"capability {capability} binding must be a skill adapter to render a prompt"
            )
        return adapter.name

    return CAPABILITY_TOKEN.sub(replace, text)


def _dsh_check(check: Mapping[str, Any]) -> dict[str, Any]:
    kind = check.get("kind")
    if kind == "command":
        run = str(check.get("run") or "")
        on_fail = check.get("on_fail") or {}
        target = on_fail.get("target")
        if not run or not target:
            raise ValueError("command check requires run and on_fail.target")
        return {
            "kind": "model",
            "rubric": (
                "在工作区运行命令：\n"
                f"`{run}`\n"
                "退出码 0 判定为通过；非 0、命令无法执行或输出显示失败判定为不通过。"
                "只运行校验命令；命令自身可能写 gate 结果文件，不要修改其他文件。"
            ),
            "causes": [{
                "id": "command-failed",
                "when": "命令非零退出、无法执行，或输出明确判定失败",
                "target": target,
            }],
        }
    if kind == "judgment":
        rubric = check.get("rubric")
        if not isinstance(rubric, str) or not rubric.strip():
            raise ValueError("judgment check requires rubric")
        result = {"kind": "model", "rubric": rubric}
        if check.get("causes"):
            result["causes"] = check["causes"]
        return result
    raise ValueError(f"unsupported flow check kind: {kind!r}")


def compile_flow(
    flow: Workflow,
    capabilities: Mapping[str, Any],
    bindings: Mapping[str, AdapterBinding],
) -> dict[str, Any]:
    """Compile one neutral Flow to the DSH SOP-template creation payload."""
    tasks: list[dict[str, Any]] = []
    for node in flow.nodes:
        task: dict[str, Any] = {"id": node.id}
        if node.instruction:
            resolved = _resolve_tokens(node.instruction, capabilities, bindings)
            task["do"] = (
                f"【{flow.id}/{node.id}】{node.title or node.id}\n\n"
                f"{resolved.strip()}\n\n"
                "运行参数从 `input.params` 读取；文中 `{xxx}` 或 `{{xxx}}` 是规格占位，"
                "替换为 `input.params.xxx`，DSH 不会自动渲染。不要只复述规格。"
            )
        if node.checks:
            task["checks"] = [_dsh_check(check) for check in node.checks]
        if node.needs:
            task["depends_on"] = list(node.needs)
        if node.output:
            task["output"] = node.output.replace("{{", "{").replace("}}", "}")
        if node.human:
            task["human"] = True
        if node.retry:
            task["retry"] = dict(node.retry)
        if node.max_returns is not None:
            task["max_returns"] = node.max_returns
        tasks.append(task)
    return {
        "name": flow.id,
        "description": flow.description or flow.title,
        "tasks": tasks,
    }


class DshEngine(BridgeEngine):
    """DSH runtime adapter over a host bridge command.

    The neutral flow is compiled into the SOP template payload, then the bridge
    command owns DSH-specific interactions: ``sop_template preview/create`` and
    ``sop_run start/get``. A bridge response with ``status: running`` must
    include an ``engine_run_id`` that the scheduler can poll with ``status``.
    """

    name = "dsh-sop"

    def __init__(
        self,
        root: str | Path,
        *,
        capabilities: Mapping[str, Any],
        bindings: Mapping[str, AdapterBinding],
        bridge_command: Any,
        timeout_seconds: float | None = None,
    ) -> None:
        root_path = Path(root).resolve()
        command = (
            tuple(shlex.split(bridge_command))
            if isinstance(bridge_command, str)
            else tuple(bridge_command)
        )
        super().__init__(
            command,
            workspace=root_path,
            timeout_seconds=timeout_seconds,
        )
        self.root = root_path
        self.capabilities = dict(capabilities)
        self.bindings = dict(bindings)

    def build_request(self, action: str, request: EngineRequest,
                      engine_run_id: str | None = None) -> dict[str, Any]:
        payload = super().build_request(action, request, engine_run_id)
        payload["engine"] = "dsh-sop"
        if action == "start":
            payload["template"] = compile_flow(
                request.workflow,
                self.capabilities,
                self.bindings,
            )
        return payload


def compile_flows(root: Path) -> dict[str, dict[str, Any]]:
    root = root.resolve()
    flows = load_workflows(root / "pipeline" / "flows")
    capabilities = load_capabilities(root / "pipeline" / "capabilities.yaml")
    bindings = {binding.capability: binding for binding in load_bindings(
        root / "pipeline" / "bindings.yaml"
    )}
    compiled: dict[str, dict[str, Any]] = {}
    for ref, flow in sorted(flows.items()):
        problems = validate_workflow(flow, capabilities, list(bindings.values()))
        if problems:
            details = "; ".join(problem.message for problem in problems)
            raise ValueError(f"flow {ref} is invalid: {details}")
        compiled[flow.id] = compile_flow(flow, capabilities, bindings)
    return compiled


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile neutral flows to DSH SOP YAML drafts")
    parser.add_argument("--root", default=".")
    parser.add_argument("--output", default="pipeline/dsh-templates")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    output = Path(args.output)
    if not output.is_absolute():
        output = root / output
    output.mkdir(parents=True, exist_ok=True)
    compiled = compile_flows(root)
    for name, value in sorted(compiled.items()):
        (output / f"{name}.yaml").write_text(
            yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=1000),
            encoding="utf-8",
        )
        print(f"{name}: {len(value['tasks'])} tasks -> {output / (name + '.yaml')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
