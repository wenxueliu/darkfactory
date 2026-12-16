#!/usr/bin/env python3
"""Export the six source specs as DSH `sop_template` drafts.

The DSH host in this profile refuses script checks by default, so every script
check is wrapped in a model check whose rubric runs the same command and judges
by exit code. Source specs use capability tokens such as
`{{capability:design.service@1}}`; this exporter resolves each token through
`pipeline/bindings.yaml` and embeds the concrete, resolved task prompt.

Usage:
    python3 pipeline/export_dsh_templates.py --output pipeline/dsh-templates
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from closed_loop.definitions import load_bindings, load_capabilities


TEMPLATES = {
    "01-design.pipeline.yaml": ("sw-design", "T1 设计：需求澄清→设计→拆分→materialize→G1"),
    "02-development.pipeline.yaml": ("sw-develop", "T2 开发：读任务→实现→审查→UT/API/UI→提交→G2"),
    "03-integration-test.pipeline.yaml": ("sw-verify", "T3 集成测试：合并→环境→用例→执行→triage→G3"),
    "04-issue-fix.pipeline.yaml": ("sw-fix", "T4 Issue 修复：复现→根因→修复→守卫→回归→G4"),
    "05-release.pipeline.yaml": ("sw-release", "T5 发布：就绪→批准→版本→Notes→回滚→G5→推送"),
    "06-change.pipeline.yaml": ("sw-change", "T6 变更：影响闭包→批准→应用→刷新→验证→关闭"),
}


def _model_check(run: str, target: str, reason: str) -> dict:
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


CAPABILITY_TOKEN = re.compile(r"\{\{capability:([a-z][a-z0-9_.-]*)@([0-9]+)\}\}")


def _resolve_value(value, capabilities, bindings):
    if isinstance(value, str):
        def replace(match):
            capability = f"{match.group(1)}@{match.group(2)}"
            if capability not in capabilities:
                raise ValueError(f"unknown capability in template: {capability}")
            binding = bindings.get(capability)
            if binding is None:
                raise ValueError(f"capability has no binding: {capability}")
            adapter = binding.adapter
            if adapter.type != "skill" or not adapter.name:
                raise ValueError(
                    f"capability {capability} binding must be a skill adapter to render a prompt"
                )
            return adapter.name

        return CAPABILITY_TOKEN.sub(replace, value)
    if isinstance(value, list):
        return [_resolve_value(item, capabilities, bindings) for item in value]
    if isinstance(value, dict):
        return {
            key: _resolve_value(item, capabilities, bindings)
            for key, item in value.items()
        }
    return value


def export_one(path: Path, capabilities=None, bindings=None) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    if capabilities is not None or bindings is not None:
        spec = _resolve_value(spec, capabilities or {}, bindings or {})
    name, description = TEMPLATES[path.name]
    tasks: list[dict] = []
    for raw in spec["spec"]["tasks"]:
        task: dict = {"id": raw["id"]}
        if raw.get("do"):
            task["do"] = (
                f"【{name}/{raw['id']}】{raw.get('title') or raw['id']}\n\n"
                f"{raw['do'].strip()}\n\n"
                "运行参数从 `input.params` 读取；文中 `{xxx}` 或 `{{xxx}}` 是规格占位，"
                "替换为 `input.params.xxx`，DSH 不会自动渲染。不要只复述规格。"
            )
        if raw.get("checks"):
            checks: list[dict] = []
            for check in raw["checks"]:
                if check["kind"] == "script":
                    target = check["on_fail"]["target"]
                    reason = check["on_fail"].get("reason", "")
                    checks.append(_model_check(check["run"], target, reason))
                else:
                    checks.append(check)
            task["checks"] = checks
        if raw.get("depends_on"):
            task["depends_on"] = raw["depends_on"]
        if raw.get("output"):
            task["output"] = raw["output"].replace("{{", "{").replace("}}", "}")
        if raw.get("human"):
            task["human"] = True
        if raw.get("retry"):
            task["retry"] = raw["retry"]
        tasks.append(task)
    return {"name": name, "description": description, "tasks": tasks}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="pipeline/dsh-templates")
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    source = root / "pipeline" / "templates"
    capabilities = load_capabilities(root / "pipeline" / "capabilities.yaml")
    bindings_by_contract = {
        binding.capability: binding
        for binding in load_bindings(root / "pipeline" / "bindings.yaml")
    }
    output = Path(args.output)
    if not output.is_absolute():
        output = root / output
    output.mkdir(parents=True, exist_ok=True)
    for filename, (name, _) in TEMPLATES.items():
        value = export_one(
            source / filename,
            capabilities=capabilities,
            bindings=bindings_by_contract,
        )
        (output / f"{name}.yaml").write_text(
            yaml.safe_dump(
                value,
                allow_unicode=True,
                sort_keys=False,
                width=1000,
            ),
            encoding="utf-8",
        )
        print(f"{name}: {len(value['tasks'])} tasks -> {output / (name + '.yaml')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
