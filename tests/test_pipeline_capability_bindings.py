from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

from closed_loop.definitions import load_bindings, load_capabilities


REPO_ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK_ROOT = REPO_ROOT / "framework"
TOKEN = re.compile(r"\{\{capability:([a-z][a-z0-9_.-]*)@([0-9]+)\}\}")


def _capabilities():
    return load_capabilities(FRAMEWORK_ROOT / "pipeline" / "capabilities.yaml")


def _bindings():
    return load_bindings(FRAMEWORK_ROOT / "pipeline" / "bindings.yaml")


def _skill_names() -> set[str]:
    return {
        path.name
        for path in (REPO_ROOT / "skills").iterdir()
        if path.is_dir() and path.name.startswith("sw-")
    }


def test_every_capability_has_a_skill_binding_that_exists() -> None:
    capabilities = _capabilities()
    bindings = _bindings()

    assert bindings
    for binding in bindings:
        assert binding.capability in capabilities
        if binding.adapter.type == "skill":
            assert binding.adapter.name in _skill_names()
    assert {binding.capability for binding in bindings} == set(capabilities)


def test_pipeline_templates_and_policy_use_capabilities_not_skill_names() -> None:
    skills = _skill_names()
    texts = [
        *(path.read_text(encoding="utf-8") for path in (FRAMEWORK_ROOT / "pipeline" / "flows").glob("*.yaml")),
        (FRAMEWORK_ROOT / "pipeline" / "policy.yaml").read_text(encoding="utf-8"),
    ]
    for text in texts:
        found = set(re.findall(r"sw-[a-z0-9-]+", text)) & skills
        assert not found, f"skill names leaked into flow/policy: {sorted(found)}"

    capabilities = _capabilities()
    binding_refs = {binding.capability for binding in _bindings()}
    tokens = {
        f"{match.group(1)}@{match.group(2)}"
        for text in texts
        for match in TOKEN.finditer(text)
    }
    assert tokens
    assert tokens <= set(capabilities)
    assert tokens <= binding_refs


def test_policy_gate_owners_are_capability_contracts() -> None:
    policy = yaml.safe_load((FRAMEWORK_ROOT / "pipeline" / "policy.yaml").read_text(encoding="utf-8"))
    capabilities = _capabilities()
    for gate in policy["gates"].values():
        owner = gate["owner"]
        assert owner in capabilities, f"gate owner must be a capability contract: {owner}"


def test_exporter_resolves_capability_tokens(tmp_path: Path) -> None:
    output = tmp_path / "dsh"
    completed = subprocess.run(
        [
            sys.executable,
            str(FRAMEWORK_ROOT / "pipeline" / "adapters" / "dsh.py"),
            "--root",
            str(FRAMEWORK_ROOT),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr

    data = yaml.safe_load((output / "sw-design.yaml").read_text(encoding="utf-8"))
    serialized = yaml.safe_dump(data, allow_unicode=True)
    assert "{{capability:" not in serialized
    clarify = next(task for task in data["tasks"] if task["id"] == "clarify")
    assert "sw-requirements-clarifier" in clarify["do"]


def test_dsh_engine_compiles_flow_and_delegates_to_bridge(tmp_path: Path) -> None:
    import importlib.util
    import json

    from closed_loop.definitions import load_bindings, load_capabilities, load_workflows
    from closed_loop_runtime.engines import EngineRequest

    capture = tmp_path / "capture.json"
    bridge = tmp_path / "bridge.py"
    bridge.write_text(
        "import json, pathlib, sys\n"
        "payload = json.load(sys.stdin)\n"
        "pathlib.Path(sys.argv[1]).write_text(json.dumps(payload), encoding='utf-8')\n"
        "print(json.dumps({'status': 'succeeded', 'engine_run_id': 'engine-1'}))\n",
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location(
        "test_dsh_adapter", FRAMEWORK_ROOT / "pipeline" / "adapters" / "dsh.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    capabilities = load_capabilities(FRAMEWORK_ROOT / "pipeline" / "capabilities.yaml")
    bindings = {binding.capability: binding for binding in load_bindings(
        FRAMEWORK_ROOT / "pipeline" / "bindings.yaml"
    )}
    engine = module.DshEngine(
        FRAMEWORK_ROOT,
        capabilities=capabilities,
        bindings=bindings,
        bridge_command=[sys.executable, str(bridge), str(capture)],
    )
    flow = load_workflows(FRAMEWORK_ROOT / "pipeline" / "flows")["sw-develop@1"]
    result = engine.start(EngineRequest(
        instance_id="INST-DEV-20261216-001",
        workflow=flow,
        params={"instance_id": "INST-DEV-20261216-001", "task_id": "TASK-1"},
        workspace=str(FRAMEWORK_ROOT),
    ))
    assert result.status == "succeeded"
    payload = json.loads(capture.read_text(encoding="utf-8"))
    assert payload["engine"] == "dsh-sop"
    assert payload["action"] == "start"
    assert payload["template"]["name"] == flow.id
    rendered = yaml.safe_dump(payload["template"], allow_unicode=True)
    assert "{{capability:" not in rendered
    assert "sw-tdd-agent" in rendered


def test_local_engine_refuses_agent_flow_before_creating_a_run(tmp_path: Path) -> None:
    from closed_loop_runtime.engines import LocalEngine
    from closed_loop_runtime.scheduler import Scheduler
    from closed_loop.errors import DefinitionError
    from closed_loop.definitions import load_workflows
    import pytest

    capabilities = load_capabilities(FRAMEWORK_ROOT / "pipeline" / "capabilities.yaml")
    bindings = load_bindings(FRAMEWORK_ROOT / "pipeline" / "bindings.yaml")
    flows = load_workflows(FRAMEWORK_ROOT / "pipeline" / "flows")
    engine = LocalEngine(
        tmp_path,
        capabilities=capabilities,
        bindings=bindings,
    )
    scheduler = Scheduler(
        tmp_path,
        flows=flows,
        capabilities=capabilities,
        bindings=bindings,
        engine=engine,
    )
    with pytest.raises(DefinitionError):
        scheduler.submit(
            flows["sw-develop@1"],
            params={"requirement_id": "REQ-1", "task_id": "TASK-1"},
        )
    assert not (tmp_path / "knowledge" / "pipeline" / "runs").exists()
