"""Skill-independent closed-loop delivery framework kernel.

The package owns versioned capability contracts, workflow validation, rule
pack evaluation, artifact profile compatibility, traceability, gates, and the
run-record contract. Scheduling, service locks, engines, and runners live in
``closed_loop_runtime`` and depend on this kernel; the kernel never imports the
runtime or any skill directory.
"""

from .errors import (
    AdapterError,
    ClosedLoopError,
    DefinitionError,
    FlowValidationError,
    RuleEvaluationError,
)
from .models import (
    AdapterBinding,
    AdapterSpec,
    CapabilityContract,
    CheckBinding,
    CheckContract,
    Finding,
    GateResult,
    Rule,
    RuleEvaluation,
    RulePack,
    ValidationProblem,
    Waiver,
    Workflow,
    WorkflowNode,
)
from .rules import evaluate_rules, resolve_rule_packs, select_rule_packs
from .workflow import topological_order, validate_workflow

__all__ = [
    "AdapterBinding",
    "AdapterError",
    "AdapterSpec",
    "CapabilityContract",
    "CheckBinding",
    "CheckContract",
    "ClosedLoopError",
    "DefinitionError",
    "Finding",
    "FlowValidationError",
    "GateResult",
    "Rule",
    "RuleEvaluation",
    "RuleEvaluationError",
    "RulePack",
    "ValidationProblem",
    "Waiver",
    "Workflow",
    "WorkflowNode",
    "evaluate_rules",
    "resolve_rule_packs",
    "select_rule_packs",
    "topological_order",
    "validate_workflow",
]
