"""Workflow invariants: capability resolution, dependencies, bindings."""

from __future__ import annotations

import heapq
import re
from typing import Iterable, Mapping

from .errors import FlowValidationError
from .models import (
    AdapterBinding,
    CapabilityContract,
    ValidationProblem,
    Workflow,
    WorkflowNode,
)


TOKEN_PATTERN = re.compile(r"\{\{capability:([a-z][a-z0-9_.-]*)@([0-9]+)\}\}")


def capability_bindings(
    bindings: Iterable[AdapterBinding],
) -> dict[str, list[AdapterBinding]]:
    """Group bindings by capability, preserving declaration order."""
    grouped: dict[str, list[AdapterBinding]] = {}
    for binding in bindings:
        grouped.setdefault(binding.capability, []).append(binding)
    return grouped


def topological_order(
    workflow: Workflow,
) -> tuple[tuple[WorkflowNode, ...], tuple[str, ...]]:
    """Return a deterministic topological order plus any nodes left in cycles."""
    by_id = {node.id: node for node in workflow.nodes}
    order_index = {node.id: index for index, node in enumerate(workflow.nodes)}
    indegree = {node.id: 0 for node in workflow.nodes}
    dependents: dict[str, list[str]] = {node.id: [] for node in workflow.nodes}
    for node in workflow.nodes:
        for dependency in node.needs:
            if dependency in by_id:
                indegree[node.id] += 1
                dependents[dependency].append(node.id)
    ready = [(order_index[node_id], node_id) for node_id, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    ordered: list[WorkflowNode] = []
    while ready:
        _, node_id = heapq.heappop(ready)
        ordered.append(by_id[node_id])
        for dependent in dependents[node_id]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                heapq.heappush(ready, (order_index[dependent], dependent))
    remaining = tuple(
        node.id for node in workflow.nodes if indegree.get(node.id, 0) > 0
    )
    return tuple(ordered), remaining


def validate_workflow(
    workflow: Workflow,
    capabilities: Mapping[str, CapabilityContract],
    bindings: Iterable[AdapterBinding],
) -> list[ValidationProblem]:
    """Validate a workflow as a definition, without executing it."""
    problems: list[ValidationProblem] = []
    grouped_bindings = capability_bindings(bindings)

    node_ids: set[str] = set()
    for node in workflow.nodes:
        if node.id in node_ids:
            problems.append(
                ValidationProblem("duplicate_node", f"节点 ID 重复: {node.id}", node_id=node.id)
            )
        node_ids.add(node.id)

    for node in workflow.nodes:
        refs = []
        if node.uses:
            refs.append(node.uses)
        for ref in node.capabilities:
            if ref not in refs:
                refs.append(ref)
        for ref in refs:
            if ref not in capabilities:
                problems.append(
                    ValidationProblem(
                        "unknown_capability",
                        f"节点 {node.id} 引用了未注册的能力契约 {ref}",
                        node_id=node.id,
                    )
                )
            elif ref not in grouped_bindings:
                problems.append(
                    ValidationProblem(
                        "missing_binding",
                        f"节点 {node.id} 的能力 {ref} 没有可用绑定",
                        node_id=node.id,
                    )
                )
        declared = set(refs)
        for match in TOKEN_PATTERN.finditer(node.instruction):
            ref = f"{match.group(1)}@{match.group(2)}"
            if ref not in declared:
                problems.append(
                    ValidationProblem(
                        "undeclared_capability",
                        f"节点 {node.id} 的 instruction 引用了未在 capabilities 声明的能力 {ref}",
                        node_id=node.id,
                    )
                )
                if ref not in capabilities:
                    problems.append(
                        ValidationProblem(
                            "unknown_capability",
                            f"节点 {node.id} 引用了未注册的能力契约 {ref}",
                            node_id=node.id,
                        )
                    )
                elif ref not in grouped_bindings:
                    problems.append(
                        ValidationProblem(
                            "missing_binding",
                            f"节点 {node.id} 的能力 {ref} 没有可用绑定",
                            node_id=node.id,
                        )
                    )
        for dependency in node.needs:
            if dependency not in node_ids:
                problems.append(
                    ValidationProblem(
                        "unknown_dependency",
                        f"节点 {node.id} 依赖不存在的节点 {dependency}",
                        node_id=node.id,
                    )
                )
            elif dependency == node.id:
                problems.append(
                    ValidationProblem(
                        "self_dependency",
                        f"节点 {node.id} 不能依赖自己",
                        node_id=node.id,
                    )
                )

    ordered, remaining = topological_order(workflow)
    if remaining:
        problems.append(
            ValidationProblem(
                "dependency_cycle",
                "流程依赖图存在环，涉及节点: " + ", ".join(remaining),
            )
        )
    if len(ordered) < len(workflow.nodes) and not remaining:
        problems.append(
            ValidationProblem("dependency_graph", "流程依赖图无法完整排序")
        )
    return problems


def require_valid_workflow(
    workflow: Workflow,
    capabilities: Mapping[str, CapabilityContract],
    bindings: Iterable[AdapterBinding],
) -> None:
    problems = validate_workflow(workflow, capabilities, bindings)
    if problems:
        details = "; ".join(problem.message for problem in problems)
        raise FlowValidationError(f"Flow {workflow.id}@{workflow.version} 校验失败: {details}")
