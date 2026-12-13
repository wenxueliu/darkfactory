from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml


SCRIPT = Path(__file__).resolve().parents[1] / "kb_ingest.py"
SPEC = importlib.util.spec_from_file_location("harness_kb_ingest", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
kb_ingest = importlib.util.module_from_spec(SPEC)
sys.modules["harness_kb_ingest"] = kb_ingest
SPEC.loader.exec_module(kb_ingest)


def _workspace(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "knowledge" / "base").mkdir(parents=True)
    (project / "knowledge" / "decisions").mkdir(parents=True)
    (project / "knowledge" / "patterns").mkdir(parents=True)
    (project / "knowledge" / "services" / "order").mkdir(parents=True)
    (project / "knowledge" / "requirements" / "REQ-1").mkdir(parents=True)
    (project / "knowledge" / "decisions" / "ADR-0001.md").write_text(
        "# ADR 1\nuse postgres\n", encoding="utf-8"
    )
    (project / "knowledge" / "patterns" / "retry.md").write_text(
        "# Retry\nbackoff\n", encoding="utf-8"
    )
    (project / "knowledge" / "services" / "order" / "overview.md").write_text(
        "# Order service\n", encoding="utf-8"
    )
    (project / "knowledge" / "services" / "order" / "decisions").mkdir()
    (project / "knowledge" / "services" / "order" / "decisions" / "dec-1.md").write_text(
        "# Decision\n", encoding="utf-8"
    )
    (project / "knowledge" / "requirements" / "REQ-1" / "requirement.md").write_text(
        "# not knowledge\n", encoding="utf-8"
    )
    return project


def test_plan_reports_new_files_and_categories(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)

    assert kb_ingest.main(["--project-root", str(project), "plan", "--json", "--no-write"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"] == {"new": 4, "modified": 0, "unchanged": 0}
    categories = {item["path"]: item["category"] for item in payload["items"]}
    assert categories["knowledge/decisions/ADR-0001.md"] == "decisions"
    assert categories["knowledge/patterns/retry.md"] == "patterns"
    assert categories["knowledge/services/order/overview.md"] == "systems"
    assert categories["knowledge/services/order/decisions/dec-1.md"] == "decisions"
    assert not any("requirements/" in path for path in categories)


def test_plan_writes_plan_and_mark_tracks_hashes(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)

    assert kb_ingest.main(["--project-root", str(project), "plan", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    plan_path = Path(payload["plan_path"])
    assert plan_path.is_file()
    assert yaml.safe_load(plan_path.read_text(encoding="utf-8"))["counts"]["new"] == 4

    assert kb_ingest.main(["--project-root", str(project), "mark", "--all", "--json"]) == 0
    capsys.readouterr()
    assert (project / "knowledge" / ".kb-ingest" / "harness-ingest-manifest.json").is_file()

    assert kb_ingest.main(["--project-root", str(project), "plan", "--json", "--check"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"] == {"new": 0, "modified": 0, "unchanged": 4}


def test_modified_file_is_pending_again(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert kb_ingest.main(["--project-root", str(project), "mark", "--all", "--json"]) == 0
    capsys.readouterr()
    (project / "knowledge" / "decisions" / "ADR-0001.md").write_text(
        "# ADR 1\nuse mysql\n", encoding="utf-8"
    )

    assert kb_ingest.main(["--project-root", str(project), "plan", "--json", "--check"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["modified"] == 1
    assert payload["pending"] == 1


def test_status_and_missing_vault(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    assert kb_ingest.main(["--project-root", str(project), "status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["new"] == 4
    assert payload["recorded"] == 0

    (project / "knowledge" / "base").rmdir()
    assert kb_ingest.main(["--project-root", str(project), "plan"]) == 2
