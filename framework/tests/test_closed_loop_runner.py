from __future__ import annotations

import sys
from pathlib import Path
from textwrap import dedent

import yaml

from closed_loop.definitions import load_bindings, load_capabilities, load_workflows
from closed_loop.models import AdapterBinding, AdapterSpec
from closed_loop_runtime.runner import Runner


def _write(path: Path, data: object) -> None:
    path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _script(path: Path, body: str) -> Path:
    path.write_text(dedent(body), encoding="utf-8")
    return path


def _definitions(tmp_path: Path, produce_script: Path, check_script: Path):
    caps = tmp_path / "capabilities.yaml"
    bindings = tmp_path / "bindings.yaml"
    workflow = tmp_path / "workflow.yaml"
    _write(
        caps,
        {
            "capabilities": [
                {"id": "design.produce", "version": 1, "kind": "propose", "title": "Produce"},
                {"id": "design.check", "version": 1, "kind": "validate", "title": "Check"},
            ]
        },
    )
    _write(
        bindings,
        {
            "bindings": [
                {
                    "capability": "design.produce@1",
                    "adapter": {"type": "command", "command": [sys.executable, str(produce_script)]},
                },
                {
                    "capability": "design.check@1",
                    "adapter": {"type": "command", "command": [sys.executable, str(check_script)]},
                },
            ]
        },
    )
    _write(
        workflow,
        {
            "id": "demo-flow",
            "version": 1,
            "nodes": [
                {
                    "id": "produce",
                    "uses": "design.produce@1",
                    "with": {"seed": 7},
                },
                {"id": "check", "uses": "design.check@1", "needs": ["produce"]},
            ],
        },
    )
    return (
        load_capabilities(caps),
        load_bindings(bindings),
        load_workflows(workflow)["demo-flow@1"],
    )


PRODUCE_SCRIPT = """
import json, sys

payload = json.load(sys.stdin)
print(json.dumps({
    "status": "succeeded",
    "outputs": {"value": payload["inputs"]["seed"] + 1},
    "artifacts": [{"path": "design.md"}],
    "evidence": [{"kind": "design_document"}],
}))
"""

CHECK_SCRIPT = """
import json, sys

payload = json.load(sys.stdin)
print(json.dumps({
    "status": "succeeded",
    "outputs": {"checked": payload["upstream"]["produce"]["value"]},
}))
"""


def test_runner_executes_nodes_and_passes_upstream_outputs(tmp_path: Path) -> None:
    produce = _script(tmp_path / "produce.py", PRODUCE_SCRIPT)
    check = _script(tmp_path / "check.py", CHECK_SCRIPT)
    capabilities, bindings, workflow = _definitions(tmp_path, produce, check)
    runner = Runner(
        tmp_path,
        capabilities=capabilities,
        bindings=bindings,
        run_dir=tmp_path / "runs",
    )

    record = runner.run(workflow, "run-001")

    assert record["status"] == "succeeded"
    nodes = {node["id"]: node for node in record["nodes"]}
    assert nodes["produce"]["status"] == "succeeded"
    assert nodes["produce"]["result"]["outputs"] == {"value": 8}
    assert nodes["check"]["status"] == "succeeded"
    assert nodes["check"]["result"]["outputs"] == {"checked": 8}
    assert (tmp_path / "runs" / "run-001.yaml").is_file()
    stored = yaml.safe_load((tmp_path / "runs" / "run-001.yaml").read_text(encoding="utf-8"))
    assert stored["flow"]["id"] == "demo-flow"
    assert stored["bindings"]["design.produce@1"]["type"] == "command"


def test_swapping_implementation_does_not_change_workflow(tmp_path: Path) -> None:
    produce = _script(tmp_path / "produce.py", PRODUCE_SCRIPT)
    check = _script(tmp_path / "check.py", CHECK_SCRIPT)
    capabilities, bindings, workflow = _definitions(tmp_path, produce, check)
    alternate = _script(
        tmp_path / "produce-alt.py",
        """
        import json, sys
        payload = json.load(sys.stdin)
        print(json.dumps({
            "status": "succeeded",
            "outputs": {"value": 42},
        }))
        """,
    )
    alternate_bindings = [
        binding
        for binding in bindings
        if binding.capability != "design.produce@1"
    ] + [
        AdapterBinding(
            capability="design.produce@1",
            adapter=AdapterSpec(
                type="command",
                command=(sys.executable, str(alternate)),
            ),
        )
    ]

    first = Runner(
        tmp_path, capabilities=capabilities, bindings=bindings, run_dir=tmp_path / "runs"
    ).run(workflow, "run-001")
    second = Runner(
        tmp_path, capabilities=capabilities, bindings=alternate_bindings,
        run_dir=tmp_path / "runs",
    ).run(workflow, "run-002")

    assert first["nodes"][0]["result"]["outputs"]["value"] == 8
    assert second["nodes"][0]["result"]["outputs"]["value"] == 42
    assert workflow.nodes[0].uses == "design.produce@1"


def test_failed_node_stops_workflow_instead_of_continuing(tmp_path: Path) -> None:
    produce = _script(
        tmp_path / "produce.py",
        """
        import json, sys
        json.load(sys.stdin)
        print(json.dumps({
            "status": "failed",
            "diagnostics": [{"code": "design_incomplete", "message": "missing decision"}],
            "next_actions": ["complete the design"],
        }))
        """,
    )
    check = _script(tmp_path / "check.py", CHECK_SCRIPT)
    capabilities, bindings, workflow = _definitions(tmp_path, produce, check)
    runner = Runner(
        tmp_path, capabilities=capabilities, bindings=bindings, run_dir=tmp_path / "runs"
    )

    record = runner.run(workflow, "run-fail")

    assert record["status"] == "failed"
    nodes = {node["id"]: node for node in record["nodes"]}
    assert nodes["produce"]["status"] == "failed"
    assert nodes["check"]["status"] == "pending"
    assert nodes["produce"]["result"]["diagnostics"][0]["code"] == "design_incomplete"


def test_invalid_adapter_result_is_recorded_as_failure(tmp_path: Path) -> None:
    produce = _script(
        tmp_path / "produce.py",
        """
        import json, sys
        json.load(sys.stdin)
        print("not json")
        """,
    )
    check = _script(tmp_path / "check.py", CHECK_SCRIPT)
    capabilities, bindings, workflow = _definitions(tmp_path, produce, check)
    runner = Runner(
        tmp_path, capabilities=capabilities, bindings=bindings, run_dir=tmp_path / "runs"
    )

    record = runner.run(workflow, "run-invalid")

    assert record["status"] == "failed"
    result = record["nodes"][0]["result"]
    assert result["status"] == "failed"
    assert result["diagnostics"][0]["code"] == "invalid_result_json"


def test_runner_retries_failed_node_and_records_attempts(tmp_path: Path) -> None:
    state = tmp_path / "attempt.txt"
    produce = _script(
        tmp_path / "flaky.py",
        f"""
        import json, pathlib, sys
        json.load(sys.stdin)
        path = pathlib.Path({str(state)!r})
        attempt = int(path.read_text()) if path.exists() else 0
        path.write_text(str(attempt + 1))
        if attempt == 0:
            print(json.dumps({{"status": "failed", "diagnostics": [{{"code": "flaky"}}]}}))
        else:
            print(json.dumps({{"status": "succeeded", "outputs": {{"ok": True}}}}))
        """,
    )
    check = _script(tmp_path / "check.py", CHECK_SCRIPT)
    capabilities, bindings, _ = _definitions(tmp_path, produce, check)
    workflow_path = tmp_path / "retry.yaml"
    _write(workflow_path, {
        "id": "retry-flow",
        "version": 1,
        "nodes": [{
            "id": "produce",
            "uses": "design.produce@1",
            "retry": {"max_attempts": 2, "backoff_ms": 1},
        }],
    })
    workflow = load_workflows(workflow_path)["retry-flow@1"]
    record = Runner(
        tmp_path,
        capabilities=capabilities,
        bindings=bindings,
        run_dir=tmp_path / "runs",
    ).run(workflow, "run-retry")

    assert record["status"] == "succeeded"
    assert record["nodes"][0]["attempts"] == 2
