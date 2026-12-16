from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from closed_loop.definitions import (
    load_bindings,
    load_capabilities,
    load_workflows,
)
from closed_loop.errors import DefinitionError
from closed_loop.workflow import (
    require_valid_workflow,
    topological_order,
    validate_workflow,
)


def _write(path: Path, data: object) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _capabilities(path: Path) -> None:
    _write(
        path,
        {
            "capabilities": [
                {
                    "id": "design.produce",
                    "version": 1,
                    "kind": "propose",
                    "title": "Produce design",
                },
                {
                    "id": "design.check",
                    "version": 1,
                    "kind": "validate",
                    "title": "Check design",
                },
            ]
        },
    )


def _bindings(path: Path, *, skill: bool = False) -> None:
    adapter = (
        {"type": "skill", "name": "sw-service-designer"}
        if skill
        else {"type": "command", "command": ["echo", "ok"]}
    )
    _write(
        path,
        {
            "bindings": [
                {"capability": "design.produce@1", "adapter": adapter},
                {"capability": "design.check@1", "adapter": {"type": "command", "command": ["echo", "ok"]}},
            ]
        },
    )


def _workflow(path: Path, nodes: list[dict]) -> None:
    _write(path, {"id": "design-flow", "version": 1, "nodes": nodes})


def test_loads_capability_and_workflow_contracts(tmp_path: Path) -> None:
    caps_path = tmp_path / "capabilities.yaml"
    wf_path = tmp_path / "workflow.yaml"
    bindings_path = tmp_path / "bindings.yaml"
    _capabilities(caps_path)
    _bindings(bindings_path)
    _workflow(
        wf_path,
        [
            {"id": "produce", "uses": "design.produce@1", "with": {"profile": "x"}},
            {"id": "check", "uses": "design.check@1", "needs": ["produce"]},
        ],
    )

    capabilities = load_capabilities(caps_path)
    workflows = load_workflows(wf_path)
    bindings = load_bindings(bindings_path)

    assert set(capabilities) == {"design.produce@1", "design.check@1"}
    workflow = workflows["design-flow@1"]
    assert [node.id for node in workflow.nodes] == ["produce", "check"]
    assert validate_workflow(workflow, capabilities, bindings) == []

    ordered, remaining = topological_order(workflow)
    assert [node.id for node in ordered] == ["produce", "check"]
    assert remaining == ()


def test_flow_uses_capability_contract_not_skill_name(tmp_path: Path) -> None:
    wf_path = tmp_path / "workflow.yaml"
    _workflow(wf_path, [{"id": "produce", "uses": "sw-service-designer"}])

    with pytest.raises(DefinitionError, match="uses"):
        load_workflows(wf_path)


def test_flow_validation_reports_missing_capability_binding_and_cycle(
    tmp_path: Path,
) -> None:
    caps_path = tmp_path / "capabilities.yaml"
    bindings_path = tmp_path / "bindings.yaml"
    wf_path = tmp_path / "workflow.yaml"
    _capabilities(caps_path)
    _bindings(bindings_path)
    _workflow(
        wf_path,
        [
            {"id": "a", "uses": "design.produce@1", "needs": ["b"]},
            {"id": "b", "uses": "design.check@1", "needs": ["a"]},
            {"id": "c", "uses": "design.missing@1"},
        ],
    )
    capabilities = load_capabilities(caps_path)
    workflow = load_workflows(wf_path)["design-flow@1"]
    problems = validate_workflow(
        workflow,
        capabilities,
        [],
    )
    codes = {problem.code for problem in problems}
    assert "dependency_cycle" in codes
    assert "unknown_capability" in codes
    assert "missing_binding" in codes

    _, remaining = topological_order(workflow)
    assert set(remaining) == {"a", "b"}

    with pytest.raises(Exception, match="校验失败"):
        require_valid_workflow(workflow, capabilities, [])


def test_skill_bindings_are_valid_definitions(tmp_path: Path) -> None:
    caps_path = tmp_path / "capabilities.yaml"
    bindings_path = tmp_path / "bindings.yaml"
    wf_path = tmp_path / "workflow.yaml"
    _capabilities(caps_path)
    _bindings(bindings_path, skill=True)
    _workflow(wf_path, [{"id": "produce", "uses": "design.produce@1"}])

    capabilities = load_capabilities(caps_path)
    bindings = load_bindings(bindings_path)
    workflow = load_workflows(wf_path)["design-flow@1"]
    assert bindings[0].adapter.type == "skill"
    assert bindings[0].adapter.name == "sw-service-designer"
    assert validate_workflow(workflow, capabilities, bindings) == []
