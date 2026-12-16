"""Exceptions raised by the closed-loop framework."""

from __future__ import annotations


class ClosedLoopError(RuntimeError):
    """Base exception for framework and definition errors."""


class DefinitionError(ClosedLoopError):
    """A capability, workflow, binding, profile, or rule pack is malformed."""


class FlowValidationError(ClosedLoopError):
    """A workflow cannot be executed as defined."""


class AdapterError(ClosedLoopError):
    """A capability adapter failed to invoke or returned an invalid result."""


class RuleEvaluationError(ClosedLoopError):
    """Rules could not be evaluated because the rule set is inconsistent."""
