"""Small persistence helpers shared by the runtime and control plane."""

from __future__ import annotations

import contextlib
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


@contextlib.contextmanager
def file_mutex(path: Path, *, timeout_seconds: float = 10.0,
               stale_seconds: float = 30.0) -> Iterator[None]:
    """Serialize read-modify-write cycles using an atomic directory lock.

    ``os.mkdir`` is atomic on every supported platform. A guard left behind by a
    crashed process is reclaimed once it is older than ``stale_seconds``.
    """
    guard = path.with_name(path.name + ".guard")
    guard.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            os.mkdir(guard)
            break
        except FileExistsError:
            try:
                age = time.time() - guard.stat().st_mtime
            except OSError:
                age = 0.0
            if age > stale_seconds:
                with contextlib.suppress(OSError):
                    os.rmdir(guard)
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"cannot acquire file guard {guard}")
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.rmdir(guard)
