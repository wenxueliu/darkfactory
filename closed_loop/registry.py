"""Durable run registry for engine-neutral flow instances."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .errors import DefinitionError
from .storage import atomic_write, file_mutex, utc_now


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


class RunRegistry:
    """Read and write ``knowledge/pipeline/runs/{instance}.yaml``."""

    def __init__(self, root: str | Path, run_dir: str | Path | None = None) -> None:
        self.root = Path(root).resolve()
        self.run_dir = (
            Path(run_dir)
            if run_dir is not None and Path(run_dir).is_absolute()
            else self.root / (run_dir or "knowledge/pipeline/runs")
        )

    def path(self, instance_id: str) -> Path:
        return self.run_dir / f"{instance_id}.yaml"

    def exists(self, instance_id: str) -> bool:
        return self.path(instance_id).is_file()

    def get(self, instance_id: str) -> dict[str, Any] | None:
        path = self.path(instance_id)
        if not path.is_file():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise DefinitionError(f"run record is not an object: {path}")
        data.setdefault("instance_id", instance_id)
        return data

    def list(self, **filters: Any) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        if not self.run_dir.is_dir():
            return records
        for path in sorted(self.run_dir.glob("*.yaml")):
            if path.name.endswith(".gate.yaml"):
                continue
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("instance_id"):
                continue
            records.append(data)
        return [record for record in records if _matches(record, filters)]

    def next_instance_id(self, stage: str, *, date: str | None = None) -> str:
        if stage not in INSTANCE_STAGE:
            raise DefinitionError(f"unknown instance stage: {stage}")
        day = date or datetime.now(timezone.utc).strftime("%Y%m%d")
        if not re.fullmatch(r"[0-9]{8}", day):
            raise DefinitionError("date must use YYYYMMDD")
        prefix = f"INST-{INSTANCE_STAGE[stage]}-{day}-"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        with file_mutex(self.run_dir / ".instance-allocator"):
            used = 0
            for path in self.run_dir.glob(f"{prefix}*.yaml"):
                suffix = path.stem[len(prefix):]
                if suffix.isdigit():
                    used = max(used, int(suffix))
            return f"{prefix}{used + 1:03d}"

    def create(
        self,
        instance_id: str,
        *,
        flow: Any,
        engine: str,
        params: Mapping[str, Any],
        services: Iterable[str] = (),
        stage: str | None = None,
        requirement_id: str | None = None,
        requirement_ids: Iterable[str] | None = None,
        task_id: str | None = None,
        issue_id: str | None = None,
        change_id: str | None = None,
        release_id: str | None = None,
        parent_instance_id: str | None = None,
        input_instance_ids: Iterable[str] | None = None,
        supersedes: str | None = None,
    ) -> dict[str, Any]:
        if not INSTANCE_ID_PATTERN.match(instance_id):
            raise DefinitionError(f"invalid instance id: {instance_id}")
        if self.exists(instance_id):
            raise DefinitionError(f"run already exists: {instance_id}")
        record: dict[str, Any] = {
            "schema_version": 1,
            "instance_id": instance_id,
            "engine": engine,
            "template_id": getattr(flow, "id", str(flow)),
            "template_version": getattr(flow, "version", 1),
            "stage": stage or getattr(flow, "stage", "") or "",
            "status": "queued",
            "params": dict(params),
            "services": list(services),
            "queued_at": utc_now(),
            "started_at": utc_now(),
            "finished_at": None,
            "engine_run_id": None,
            "engine_status": None,
            "outputs": {},
            "gate_results": [],
            "task_states": [],
            "error": None,
        }
        for key, value in (
            ("requirement_id", requirement_id),
            ("requirement_ids", list(requirement_ids) if requirement_ids else None),
            ("task_id", task_id),
            ("issue_id", issue_id),
            ("change_id", change_id),
            ("release_id", release_id),
            ("parent_instance_id", parent_instance_id),
            ("input_instance_ids", list(input_instance_ids) if input_instance_ids else None),
            ("supersedes", supersedes),
        ):
            if value is not None:
                record[key] = value
        self._save(record)
        return record

    def _save(self, record: Mapping[str, Any]) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(
            self.path(str(record["instance_id"])),
            yaml.safe_dump(dict(record), allow_unicode=True, sort_keys=False),
        )

    def update(self, instance_id: str, **fields: Any) -> dict[str, Any]:
        record = self.get(instance_id)
        if record is None:
            raise DefinitionError(f"run not found: {instance_id}")
        record.update(fields)
        self._save(record)
        return record

    def find_one(
        self,
        *,
        stage: str | None = None,
        instance_id: str | None = None,
        requirement_id: str | None = None,
        task_id: str | None = None,
        issue_id: str | None = None,
        change_id: str | None = None,
        statuses: Iterable[str] | None = None,
    ) -> dict[str, Any] | None:
        filters = {
            key: value for key, value in {
                "stage": stage,
                "instance_id": instance_id,
                "requirement_id": requirement_id,
                "task_id": task_id,
                "issue_id": issue_id,
                "change_id": change_id,
            }.items() if value is not None
        }
        allowed = set(statuses) if statuses is not None else None
        for record in sorted(
            self.list(**filters), key=lambda item: str(item.get("started_at") or "")
        ):
            if allowed is None or record.get("status") in allowed:
                return record
        return None


def _matches(record: Mapping[str, Any], filters: Mapping[str, Any]) -> bool:
    for key, expected in filters.items():
        if expected is None:
            continue
        value = record.get(key)
        if key in {"task_id", "issue_id", "change_id", "requirement_id", "stage"}:
            params = record.get("params") or {}
            if value != expected and not (
                isinstance(params, Mapping) and params.get(key) == expected
            ):
                return False
        elif value != expected:
            return False
    return True
