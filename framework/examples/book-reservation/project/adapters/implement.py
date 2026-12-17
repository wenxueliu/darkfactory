#!/usr/bin/env python3
"""Demo adapter for code.implement@1.

Writes the reference reservation-service package and its stdlib unittest
suite. In a real deployment this capability is bound to sw-tdd-agent (or
another implementation adapter); here the generated files are fixed so the
example runs without an LLM or external engine.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import emit, fail, read_payload, relative, workspace, write_text

SERVICE = Path("services") / "reservation-service"

PYPROJECT = """[project]
name = "reservation-service"
version = "0.1.0"
description = "图书预约服务（框架示例生成）"
requires-python = ">=3.10"
"""

SERVICE_CODE = '''"""In-memory book reservation service (framework example)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable


class ReservationError(Exception):
    """Base error with a stable machine-readable code."""

    code = "RESERVATION_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class BookUnavailableError(ReservationError):
    code = "BOOK_UNAVAILABLE"


class BookAlreadyReservedError(ReservationError):
    code = "BOOK_ALREADY_RESERVED"


class ReservationNotFoundError(ReservationError):
    code = "RESERVATION_NOT_FOUND"


@dataclass(frozen=True)
class Reservation:
    id: str
    book_id: str
    user_id: str
    created_at: datetime
    expires_at: datetime


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ReservationService:
    """Single-process reservation service with injectable clock and TTL."""

    def __init__(
        self,
        available_books: Iterable[str] = (),
        *,
        ttl: timedelta = timedelta(days=3),
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._available = set(available_books)
        self._ttl = ttl
        self._clock = clock
        self._active_by_book: dict[str, Reservation] = {}
        self._active_by_id: dict[str, Reservation] = {}
        self._sequence = 0

    def reserve(self, book_id: str, user_id: str) -> Reservation:
        if book_id not in self._available:
            raise BookUnavailableError(f"book {book_id!r} is not available")
        if book_id in self._active_by_book:
            raise BookAlreadyReservedError(
                f"book {book_id!r} already has an active reservation"
            )
        self._sequence += 1
        created_at = self._clock()
        reservation = Reservation(
            id=f"RES-{self._sequence:04d}",
            book_id=book_id,
            user_id=user_id,
            created_at=created_at,
            expires_at=created_at + self._ttl,
        )
        self._active_by_book[book_id] = reservation
        self._active_by_id[reservation.id] = reservation
        return reservation

    def cancel(self, reservation_id: str) -> Reservation:
        reservation = self._active_by_id.pop(reservation_id, None)
        if reservation is None:
            raise ReservationNotFoundError(
                f"reservation {reservation_id!r} does not exist"
            )
        self._active_by_book.pop(reservation.book_id, None)
        return reservation

    def active_reservation(self, book_id: str) -> Reservation | None:
        return self._active_by_book.get(book_id)
'''

TESTS = '''"""Acceptance tests for the reservation service (stdlib unittest)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from reservation_service import (
    BookAlreadyReservedError,
    BookUnavailableError,
    ReservationNotFoundError,
    ReservationService,
)


class ReservationServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.service = ReservationService(
            ["BOOK-1", "BOOK-2"],
            ttl=timedelta(days=3),
            clock=lambda: self.now,
        )

    def test_reserve_returns_active_reservation(self) -> None:
        reservation = self.service.reserve("BOOK-1", "alice")
        self.assertEqual(reservation.book_id, "BOOK-1")
        self.assertEqual(reservation.user_id, "alice")
        self.assertEqual(reservation.expires_at, self.now + timedelta(days=3))
        self.assertEqual(self.service.active_reservation("BOOK-1"), reservation)

    def test_reserve_rejects_already_reserved_book(self) -> None:
        self.service.reserve("BOOK-1", "alice")
        with self.assertRaises(BookAlreadyReservedError) as context:
            self.service.reserve("BOOK-1", "bob")
        self.assertEqual(context.exception.code, "BOOK_ALREADY_RESERVED")

    def test_cancel_frees_book_for_another_user(self) -> None:
        first = self.service.reserve("BOOK-1", "alice")
        self.service.cancel(first.id)
        self.assertIsNone(self.service.active_reservation("BOOK-1"))
        second = self.service.reserve("BOOK-1", "bob")
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.user_id, "bob")

    def test_reserve_rejects_unavailable_book(self) -> None:
        with self.assertRaises(BookUnavailableError) as context:
            self.service.reserve("BOOK-404", "alice")
        self.assertEqual(context.exception.code, "BOOK_UNAVAILABLE")

    def test_cancel_unknown_reservation_raises(self) -> None:
        with self.assertRaises(ReservationNotFoundError) as context:
            self.service.cancel("RES-9999")
        self.assertEqual(context.exception.code, "RESERVATION_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
'''


def main() -> None:
    payload = read_payload()
    root = workspace(payload)
    if not (root / "knowledge" / "requirements").is_dir():
        fail("missing_knowledge", "工作区缺少 knowledge/requirements/，请确认设计节点已运行")

    files = {
        SERVICE / "pyproject.toml": PYPROJECT,
        SERVICE / "reservation_service" / "__init__.py": SERVICE_CODE,
        SERVICE / "tests" / "__init__.py": "",
        SERVICE / "tests" / "test_reservation_service.py": TESTS,
    }
    for relative_path, content in files.items():
        write_text(root / relative_path, content)

    changed = [relative(payload, root / path) for path in files]
    emit(
        outputs={
            "service_dir": SERVICE.as_posix(),
            "changed_files": changed,
        },
        artifacts=[
            {"kind": "service_manifest", "path": changed[0]},
            {"kind": "service_source", "path": changed[1]},
            {"kind": "unit_tests", "path": changed[3]},
        ],
    )


if __name__ == "__main__":
    main()
