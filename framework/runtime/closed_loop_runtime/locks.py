"""Durable per-service write locks for the scheduler.

The lock file is derived state at ``knowledge/pipeline/locks.yaml``. A service
is held by at most one instance at a time; expiry and heartbeat follow
``pipeline/policy.yaml``. Mutations are serialized with an atomic directory
guard so two schedulers cannot both claim the same service.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from closed_loop.errors import ClosedLoopError
from closed_loop.storage import file_mutex, utc_now


DEFAULT_LOCK_TTL_MINUTES = 120.0


class LockError(ClosedLoopError):
    """A service lock could not be acquired or was not owned."""


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _is_active(lock: Any, now: datetime) -> bool:
    if not isinstance(lock, Mapping):
        return False
    expires = _parse_time(lock.get("expires_at"))
    return expires is None or expires > now


class LockManager:
    """Read, acquire, renew, and release service write locks."""

    def __init__(self, root: str | Path, *, lock_file: str | Path | None = None,
                 ttl_minutes: float | None = None) -> None:
        self.root = Path(root).resolve()
        self.path = (
            Path(lock_file)
            if lock_file is not None and Path(lock_file).is_absolute()
            else self.root / (lock_file or "knowledge/pipeline/locks.yaml")
        )
        self.ttl_minutes = float(ttl_minutes or DEFAULT_LOCK_TTL_MINUTES)

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"schema_version": 1, "services": {}}
        try:
            data = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise LockError(f"cannot read lock file {self.path}: {exc}") from exc
        if not isinstance(data, dict):
            return {"schema_version": 1, "services": {}}
        data.setdefault("schema_version", 1)
        data.setdefault("services", {})
        if not isinstance(data["services"], dict):
            data["services"] = {}
        return data

    def _write(self, data: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(
            yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def read(self) -> dict[str, Any]:
        return self._read()

    def active(self) -> dict[str, dict[str, Any]]:
        now = datetime.now(timezone.utc)
        services = self._read().get("services") or {}
        return {
            str(service): dict(lock)
            for service, lock in services.items()
            if _is_active(lock, now)
        }

    def get(self, service_id: str) -> dict[str, Any] | None:
        return self.active().get(service_id)

    def acquire_many(
        self,
        service_ids: Iterable[str],
        instance_id: str,
        *,
        ttl_minutes: float | None = None,
        **metadata: Any,
    ) -> tuple[list[str], dict[str, dict[str, Any]]]:
        """Acquire every service or none; return (acquired, conflicts)."""
        services = [str(item) for item in dict.fromkeys(service_ids) if str(item)]
        if not services:
            return [], {}
        with file_mutex(self.path):
            data = self._read()
            now = datetime.now(timezone.utc)
            locks = data.setdefault("services", {})
            conflicts: dict[str, dict[str, Any]] = {}
            for service in services:
                lock = locks.get(service)
                if _is_active(lock, now) and lock.get("instance_id") != instance_id:
                    conflicts[service] = dict(lock)
            if conflicts:
                return [], conflicts
            ttl = float(
                ttl_minutes if ttl_minutes is not None else self.ttl_minutes
            )
            expires = now + timedelta(minutes=ttl)
            acquired: list[str] = []
            for service in services:
                existing = locks.get(service)
                if _is_active(existing, now) and existing.get("instance_id") == instance_id:
                    lock = dict(existing)
                    lock["heartbeat_at"] = now.isoformat().replace("+00:00", "Z")
                    lock["expires_at"] = expires.isoformat().replace("+00:00", "Z")
                    locks[service] = lock
                    acquired.append(service)
                    continue
                lock = {
                    "instance_id": instance_id,
                    "acquired_at": now.isoformat().replace("+00:00", "Z"),
                    "heartbeat_at": now.isoformat().replace("+00:00", "Z"),
                    "expires_at": expires.isoformat().replace("+00:00", "Z"),
                }
                for key, value in metadata.items():
                    if value is not None:
                        lock[key] = value
                locks[service] = lock
                acquired.append(service)
            data["updated_at"] = now.isoformat().replace("+00:00", "Z")
            self._write(data)
            return acquired, {}

    def acquire(self, service_id: str, instance_id: str, **kwargs: Any) -> dict[str, Any]:
        acquired, conflicts = self.acquire_many([service_id], instance_id, **kwargs)
        if conflicts:
            holder = conflicts.get(service_id, {}).get("instance_id")
            raise LockError(
                f"service {service_id} is already held by {holder}"
            )
        return self.active().get(service_id, {})

    def renew(self, service_id: str, instance_id: str,
              *, ttl_minutes: float | None = None) -> dict[str, Any]:
        with file_mutex(self.path):
            data = self._read()
            locks = data.setdefault("services", {})
            lock = locks.get(service_id)
            now = datetime.now(timezone.utc)
            if not isinstance(lock, dict) or not _is_active(lock, now):
                raise LockError(f"service {service_id} has no active lock")
            if lock.get("instance_id") != instance_id:
                raise LockError(
                    f"service {service_id} is held by {lock.get('instance_id')}, not {instance_id}"
                )
            ttl = float(ttl_minutes if ttl_minutes is not None else self.ttl_minutes)
            lock["heartbeat_at"] = now.isoformat().replace("+00:00", "Z")
            lock["expires_at"] = (
                now + timedelta(minutes=ttl)
            ).isoformat().replace("+00:00", "Z")
            self._write(data)
            return dict(lock)

    def release(self, service_id: str, instance_id: str) -> bool:
        with file_mutex(self.path):
            data = self._read()
            locks = data.setdefault("services", {})
            lock = locks.get(service_id)
            if not isinstance(lock, dict):
                return False
            if lock.get("instance_id") != instance_id:
                return False
            del locks[service_id]
            data["updated_at"] = utc_now()
            self._write(data)
            return True

    def release_instance(self, instance_id: str) -> list[str]:
        with file_mutex(self.path):
            data = self._read()
            locks = data.setdefault("services", {})
            released = [
                service for service, lock in list(locks.items())
                if isinstance(lock, dict) and lock.get("instance_id") == instance_id
            ]
            for service in released:
                del locks[service]
            if released:
                data["updated_at"] = utc_now()
                self._write(data)
            return released

    def recover_stale(self) -> list[str]:
        with file_mutex(self.path):
            data = self._read()
            now = datetime.now(timezone.utc)
            locks = data.setdefault("services", {})
            removed = [
                service for service, lock in list(locks.items())
                if isinstance(lock, Mapping) and not _is_active(lock, now)
            ]
            for service in removed:
                del locks[service]
            if removed:
                data["updated_at"] = utc_now()
                self._write(data)
            return removed


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m closed_loop_runtime lock")
    parser.add_argument("--project-root", default=".")
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status", help="show active service locks")
    status.add_argument("--json", action="store_true")
    release = sub.add_parser("release", help="release one service lock")
    release.add_argument("--service", required=True)
    release.add_argument("--instance", required=True)
    release.add_argument("--json", action="store_true")
    recover = sub.add_parser("recover", help="remove expired locks")
    recover.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.project_root).expanduser().resolve()
    manager = LockManager(root)
    try:
        if args.command == "status":
            payload = {"ok": True, "locks": manager.active()}
        elif args.command == "release":
            payload = {
                "ok": manager.release(args.service, args.instance),
                "service": args.service,
                "instance_id": args.instance,
            }
        else:
            payload = {"ok": True, "removed": manager.recover_stale()}
    except LockError as exc:
        payload = {"ok": False, "error": str(exc)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
