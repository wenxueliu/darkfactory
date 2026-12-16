from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

from closed_loop.definitions import load_bindings, load_capabilities


ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"\{\{capability:([a-z][a-z0-9_.-]*)@([0-9]+)\}\}")


def _capabilities():
    return load_capabilities(ROOT / "pipeline" / "capabilities.yaml")


def _bindings():
    return load_bindings(ROOT / "pipeline" / "bindings.yaml")


def _skill_names() -> set[str]:
    return {
        path.name
        for path in (ROOT / "skills").iterdir()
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
        *(path.read_text(encoding="utf-8") for path in (ROOT / "pipeline" / "templates").glob("*.yaml")),
        (ROOT / "pipeline" / "policy.yaml").read_text(encoding="utf-8"),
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
    policy = yaml.safe_load((ROOT / "pipeline" / "policy.yaml").read_text(encoding="utf-8"))
    capabilities = _capabilities()
    for gate in policy["gates"].values():
        owner = gate["owner"]
        assert owner in capabilities, f"gate owner must be a capability contract: {owner}"


def test_exporter_resolves_capability_tokens(tmp_path: Path) -> None:
    output = tmp_path / "dsh"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "pipeline" / "export_dsh_templates.py"),
            "--root",
            str(ROOT),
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
