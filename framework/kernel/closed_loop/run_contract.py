"""Kernel-owned run-record contract and read helpers.

Run records are control-plane facts. The runtime writes them through its
registry, but the schema, status set, instance-id shape, and read/validation
helpers belong to the kernel so any caller can verify them without importing
the runtime package.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

import yaml


INSTANCE_STAGE = {
    "design": "DESIGN",
    "dev": "DEV",
    "verify": "VERIFY",
    "fix": "FIX",
    "release": "RELEASE",
    "change": "CHANGE",
}
INSTANCE_ID_PATTERN = re.compile(
    r"^INST-(DESIGN|DEV|VERIFY|FIX|RELEASE|CHANGE)-[0-9]{8}-[0-9]{3}$"
)
RUN_STATUSES = {
    "queued",
    "running",
    "paused",
    "succeeded",
    "failed",
    "aborted",
    "superseded",
}


def run_dir_for(root: str | Path, run_dir: str | Path | None = None) -> Path:
    root_path = Path(root).resolve()
    if run_dir is not None and Path(run_dir).is_absolute():
        return Path(run_dir)
    return root_path / (run_dir or "knowledge/pipeline/runs")


def run_path(root: str | Path, instance_id: str,
             run_dir: str | Path | None = None) -> Path:
    return run_dir_for(root, run_dir) / f"{instance_id}.yaml"


def read_run_records(root: str | Path,
                     run_dir: str | Path | None = None) -> list[dict[str, Any]]:
    directory = run_dir_for(root, run_dir)
    if not directory.is_dir():
        return []
    records: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.yaml")):
        if path.name.endswith(".gate.yaml"):
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and data.get("instance_id"):
            records.append(data)
    return records


def read_run_record(root: str | Path, instance_id: str,
                    run_dir: str | Path | None = None) -> dict[str, Any] | None:
    path = run_path(root, instance_id, run_dir)
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def validate_run_record(record: Mapping[str, Any]) -> list[str]:
    """Return schema problems for one run record (empty when consistent)."""
    problems: list[str] = []
    instance_id = record.get("instance_id")
    if not isinstance(instance_id, str) or not INSTANCE_ID_PATTERN.match(instance_id):
        problems.append("instance_id must match INST-<STAGE>-<YYYYMMDD>-<NNN>")
    if not isinstance(record.get("engine"), str) or not record.get("engine"):
        problems.append("engine must be a non-empty string")
    if not isinstance(record.get("template_id"), str) or not record.get("template_id"):
        problems.append("template_id must be a non-empty string")
    template_version = record.get("template_version")
    if (
        isinstance(template_version, bool)
        or not isinstance(template_version, int)
        or template_version < 1
    ):
        problems.append("template_version must be a positive integer")
    if record.get("stage") not in INSTANCE_STAGE:
        problems.append("stage must be a known instance stage")
    if record.get("status") not in RUN_STATUSES:
        problems.append("status must be a known run status")
    if not isinstance(record.get("params"), Mapping):
        problems.append("params must be a mapping")
    started_at = record.get("started_at")
    if started_at is not None and not isinstance(started_at, str):
        problems.append("started_at must be a timestamp string")
    return problems
