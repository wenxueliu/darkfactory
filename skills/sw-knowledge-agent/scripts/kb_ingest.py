#!/usr/bin/env python3
"""Plan and record the mechanical part of authoring → vault ingestion.

The canonical knowledge vault is ``{project-root}/knowledge/base``. Authoring
files under ``knowledge/{decisions,patterns,lessons,contracts,domains,services}``
must be compiled into that vault by the standard ``graph-wiki`` workflow.

This script does **not** compile pages. It keeps a hash manifest so a human or
agent can see what is new/modified/unchanged, maps each file to a vault
category, and records a file as ingested after the standard workflow completes.

Commands:

    kb_ingest.py plan [--json] [--no-write] [--check]
    kb_ingest.py mark --path knowledge/decisions/ADR-0001.md [...]
    kb_ingest.py mark --all
    kb_ingest.py status

Exit codes: 0 = ok, 1 = pending changes with --check, 2 = usage/IO error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise RuntimeError("kb_ingest.py requires PyYAML >= 6.0") from exc


SCHEMA_VERSION = 1
DEFAULT_VAULT = Path("knowledge") / "base"
MANIFEST_NAME = "harness-ingest-manifest.json"
PLAN_NAME = "harness-ingest-plan.yaml"

# Authoring directory -> vault category (software-knowledge pack).
SOURCE_CATEGORIES = {
    "decisions": "decisions",
    "patterns": "patterns",
    "lessons": "quality",
    "contracts": "interfaces",
    "domains": "domains",
}
SERVICE_FILES = {
    "overview.md": "systems",
    "api-endpoints.md": "interfaces",
    "db-schema.md": "models",
}
class IngestError(RuntimeError):
    """Raised for unusable inputs."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _vault(project_root: Path, value: str | None) -> Path:
    vault = (project_root / (value or DEFAULT_VAULT)).resolve()
    if not vault.is_dir():
        raise IngestError(
            f"knowledge vault not found: {vault}; run graph-wiki setup first"
        )
    return vault


def _manifest_path(project_root: Path) -> Path:
    return project_root / "knowledge" / ".kb-ingest" / MANIFEST_NAME


def _load_manifest(project_root: Path) -> dict[str, Any]:
    path = _manifest_path(project_root)
    if not path.is_file():
        return {"schema_version": SCHEMA_VERSION, "entries": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise IngestError(f"cannot read ingest manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
        raise IngestError(f"invalid ingest manifest: {path}")
    return data


def _write_manifest(project_root: Path, manifest: dict[str, Any]) -> None:
    path = _manifest_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _category_for(relative: Path) -> str | None:
    parts = relative.parts
    if not parts:
        return None
    if parts[0] in SOURCE_CATEGORIES and len(parts) >= 2:
        return SOURCE_CATEGORIES[parts[0]]
    if parts[0] == "services" and len(parts) >= 4:
        service_subdir = parts[2]
        if service_subdir in SOURCE_CATEGORIES:
            return SOURCE_CATEGORIES[service_subdir]
    if parts[0] == "services" and len(parts) >= 3:
        return SERVICE_FILES.get(parts[-1], "components")
    return None


def _iter_sources(project_root: Path) -> Iterable[tuple[Path, str]]:
    knowledge = project_root / "knowledge"
    if not knowledge.is_dir():
        return
    for root in ("decisions", "patterns", "lessons", "contracts", "domains", "services"):
        directory = knowledge / root
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.md")):
            if not path.is_file():
                continue
            relative = path.relative_to(project_root)
            if any(part.startswith(".") for part in relative.parts):
                continue
            category = _category_for(relative.relative_to("knowledge"))
            if category is None:
                continue
            yield path, category


def build_plan(project_root: Path, vault: Path) -> dict[str, Any]:
    manifest = _load_manifest(project_root)
    entries = manifest.get("entries") or {}
    items: list[dict[str, Any]] = []
    for path, category in _iter_sources(project_root):
        relative = path.relative_to(project_root).as_posix()
        digest = _sha256(path)
        recorded = entries.get(relative) or {}
        if not recorded:
            status = "new"
        elif recorded.get("sha256") == digest:
            status = "unchanged"
        else:
            status = "modified"
        items.append({
            "path": relative,
            "category": category,
            "sha256": digest,
            "status": status,
            "recorded_at": recorded.get("recorded_at"),
        })
    counts = {"new": 0, "modified": 0, "unchanged": 0}
    for item in items:
        counts[item["status"]] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "vault": str(vault),
        "counts": counts,
        "items": items,
        "pending": counts["new"] + counts["modified"],
    }


def _write_plan(project_root: Path, plan: dict[str, Any]) -> Path:
    path = project_root / "knowledge" / ".kb-ingest" / PLAN_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(plan, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return path


def cmd_plan(project_root: Path, vault: Path, as_json: bool, no_write: bool,
             check: bool) -> int:
    plan = build_plan(project_root, vault)
    if not no_write:
        plan["plan_path"] = str(_write_plan(project_root, plan))
    if as_json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print(f"vault: {vault}")
        print(
            f"new={plan['counts']['new']} modified={plan['counts']['modified']} "
            f"unchanged={plan['counts']['unchanged']}"
        )
        for item in plan["items"]:
            if item["status"] != "unchanged":
                print(f"  [{item['status']}] {item['path']} -> {item['category']}")
        if plan.get("plan_path"):
            print(f"plan: {plan['plan_path']}")
    return 1 if check and plan["pending"] else 0


def cmd_mark(project_root: Path, vault: Path, paths: list[str], all_: bool,
             as_json: bool) -> int:
    manifest = _load_manifest(project_root)
    entries = manifest.setdefault("entries", {})
    known = {
        path.relative_to(project_root).as_posix(): path
        for path, _ in _iter_sources(project_root)
    }
    targets = sorted(known) if all_ else list(dict.fromkeys(paths))
    missing = [item for item in targets if item not in known]
    if missing:
        raise IngestError(f"not an authoring knowledge file: {', '.join(missing)}")
    if not targets:
        raise IngestError("mark requires --path or --all")
    for relative in targets:
        path = known[relative]
        entries[relative] = {
            "sha256": _sha256(path),
            "category": _category_for(Path(relative).relative_to("knowledge")),
            "recorded_at": _now(),
        }
    manifest["schema_version"] = SCHEMA_VERSION
    manifest["updated_at"] = _now()
    _write_manifest(project_root, manifest)
    payload = {"marked": targets, "total": len(entries),
               "manifest": str(_manifest_path(project_root))}
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"marked {len(targets)} file(s); manifest now has {len(entries)} entries")
    return 0


def cmd_status(project_root: Path, vault: Path, as_json: bool) -> int:
    manifest = _load_manifest(project_root)
    plan = build_plan(project_root, vault)
    payload = {
        "vault": str(vault),
        "manifest": str(_manifest_path(project_root)),
        "recorded": len(manifest.get("entries") or {}),
        "counts": plan["counts"],
        "pending": plan["pending"],
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            f"recorded={payload['recorded']} new={plan['counts']['new']} "
            f"modified={plan['counts']['modified']} "
            f"unchanged={plan['counts']['unchanged']}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kb_ingest.py",
        description="Plan and record authoring knowledge → knowledge/base ingestion",
    )
    parser.add_argument("--project-root", type=Path, default=Path("."))
    parser.add_argument("--vault", default=None,
                        help="vault path relative to project root (default: knowledge/base)")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="report new/modified/unchanged authoring files")
    plan.add_argument("--json", action="store_true")
    plan.add_argument("--no-write", action="store_true")
    plan.add_argument("--check", action="store_true",
                      help="exit 1 when pending changes exist")

    mark = sub.add_parser("mark", help="record files as ingested after the wiki workflow")
    mark.add_argument("--path", action="append", default=[])
    mark.add_argument("--all", action="store_true")
    mark.add_argument("--json", action="store_true")

    status = sub.add_parser("status", help="show manifest and pending counts")
    status.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    project_root = args.project_root.resolve()
    try:
        vault = _vault(project_root, args.vault)
        if args.command == "plan":
            return cmd_plan(project_root, vault, args.json, args.no_write, args.check)
        if args.command == "mark":
            return cmd_mark(project_root, vault, args.path, args.all, args.json)
        return cmd_status(project_root, vault, args.json)
    except IngestError as exc:
        print(f"kb_ingest: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
