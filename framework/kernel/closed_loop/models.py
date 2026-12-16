"""Framework-neutral data structures for the closed-loop control plane."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping


@dataclass(frozen=True)
class ValidationProblem:
    """One machine-readable definition problem."""

    code: str
    message: str
    node_id: str | None = None
    path: str | None = None


@dataclass(frozen=True)
class CapabilityContract:
    """A stable, versioned capability responsibility."""

    id: str
    version: int
    kind: str
    title: str
    description: str = ""
    inputs: Mapping[str, Any] = field(default_factory=dict)
    outputs: Mapping[str, Any] = field(default_factory=dict)
    evidence: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    idempotent: bool = False

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class WorkflowNode:
    """One node in a business workflow.

    ``uses`` is the primary capability slot for simple workflows. Richer flows
    may instead declare a ``capabilities`` list plus an engine-neutral
    ``instruction`` and/or checks. Inline instruction/check nodes have no domain
    capability and are executed by the engine's agent runtime.
    """

    id: str
    uses: str = ""
    needs: tuple[str, ...] = ()
    inputs: Mapping[str, Any] = field(default_factory=dict)
    title: str = ""
    instruction: str = ""
    capabilities: tuple[str, ...] = ()
    output: str | None = None
    human: bool = False
    retry: Mapping[str, Any] = field(default_factory=dict)
    checks: tuple[Mapping[str, Any], ...] = ()
    max_returns: int | None = None


@dataclass(frozen=True)
class Workflow:
    """A business-defined orchestration over capability contracts."""

    id: str
    version: int
    title: str
    nodes: tuple[WorkflowNode, ...]
    description: str = ""
    stage: str = ""
    owner: str = ""
    consumes: tuple[str, ...] = ()
    produces: tuple[str, ...] = ()
    gates: tuple[str, ...] = ()
    human_gates: tuple[str, ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AdapterSpec:
    """How a capability contract is implemented in one deployment."""

    type: str
    name: str | None = None
    command: tuple[str, ...] = ()
    timeout_seconds: float | None = None
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AdapterBinding:
    """Bind one capability contract to one adapter implementation."""

    capability: str
    adapter: AdapterSpec


@dataclass(frozen=True)
class Rule:
    """One declarative domain rule."""

    id: str
    statement: str
    severity: str = "error"
    applies_when: Mapping[str, Any] = field(default_factory=dict)
    evidence_slots: tuple[str, ...] = ()
    verify: tuple[str, ...] = ()
    guidance: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RulePack:
    """A versioned set of domain rules."""

    id: str
    version: int
    rules: tuple[Rule, ...]
    title: str = ""
    applies_to: tuple[str, ...] = ()

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class CheckContract:
    """A versioned check contract referenced by rule packs."""

    id: str
    version: int
    kind: str
    title: str
    description: str = ""

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class CheckBinding:
    """Bind a check contract to a concrete adapter implementation."""

    contract: str
    adapter: AdapterSpec


@dataclass(frozen=True)
class Finding:
    """A check result for one rule and one check contract."""

    rule_id: str
    check: str
    status: str
    message: str = ""
    evidence: tuple[str, ...] = ()
    severity: str | None = None
    checker: str | None = None


@dataclass(frozen=True)
class Waiver:
    """A human-approved, expiring waiver for a rule."""

    rule_id: str
    reason: str
    approved_by: str
    expires_at: datetime
    scope: str | None = None


@dataclass(frozen=True)
class RuleEvaluation:
    """The outcome of evaluating one rule."""

    rule_id: str
    severity: str
    status: str
    reasons: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    applicable: bool = True
    waived: bool = False


@dataclass(frozen=True)
class GateResult:
    """Aggregated rule evaluation result."""

    passed: bool
    rules: tuple[RuleEvaluation, ...]
    errors: tuple[str, ...] = ()
