"""Extract a canonical artifact model from a template-rendered document."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import ClosedLoopError


def extract_markdown(text: str) -> dict[str, Any]:
    """Turn stable section IDs in Markdown into the canonical evidence map.

    Templates remain presentation. The only fields exposed to rules are stable
    ``section-id`` contracts; this extractor is deliberately unaware of the
    prose, headings, or layout inside a section.
    """
    try:
        from document_contracts import parse_markdown
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise ClosedLoopError(
            "Markdown extraction requires the document_contracts package"
        ) from exc

    parsed = parse_markdown(text)
    return {
        section.identifier: section.content
        for section in parsed.sections
        if section.explicit
    }


def extract_document(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise ClosedLoopError(f"Cannot read document {source}: {exc}") from exc
    return extract_markdown(text)
