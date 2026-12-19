"""Fixed backend-owned registry for pure Workflow control nodes.

Capability nodes are deliberately registered as unavailable: this module never
loads plugins, imports handlers dynamically, launches processes, or dispatches
Jobs/Bundles.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from .workflow_contract import NodeDefinition, NodeType, WorkflowDefinition, WorkflowEdge


class NodeRegistryError(ValueError):
    """A workflow contains a node or graph shape the runtime cannot execute."""


@dataclass(frozen=True)
class NodeExecutionResult:
    output_port_id: str | None


@dataclass(frozen=True)
class WorkflowExecutionPlan:
    nodes_by_id: dict[str, NodeDefinition]
    outgoing_by_node: dict[str, tuple[WorkflowEdge, ...]]
    start_node_id: str


def _is_json_scalar(value: object) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _validate_condition_config(config: dict[str, object]) -> None:
    if set(config) != {"left", "operator", "right"}:
        raise NodeRegistryError("condition node requires exactly left, operator and right")
    left = config["left"]
    right = config["right"]
    operator = config["operator"]
    if not _is_json_scalar(left) or not _is_json_scalar(right):
        raise NodeRegistryError("condition operands must be finite JSON scalar values")
    if not isinstance(operator, str) or operator not in {
        "equals",
        "not_equals",
        "greater_than",
        "greater_than_or_equal",
        "less_than",
        "less_than_or_equal",
    }:
        raise NodeRegistryError("condition operator is not registered")
    if operator not in {"equals", "not_equals"}:
        if (
            isinstance(left, bool)
            or isinstance(right, bool)
            or not isinstance(left, (int, float))
            or not isinstance(right, (int, float))
        ):
            raise NodeRegistryError("ordered condition operands must both be numbers")


def validate_registered_node(node: NodeDefinition) -> None:
    """Validate a node against the fixed registry; never trust a supplied handler."""
    if node.type_id in {NodeType.START, NodeType.END}:
        if node.config:
            raise NodeRegistryError("start and end nodes do not accept configuration")
        return
    if node.type_id == NodeType.CONDITION:
        _validate_condition_config(node.config)
        return
    if node.type_id == NodeType.CAPABILITY:
        raise NodeRegistryError("capability nodes are unavailable in this runtime")
    raise NodeRegistryError("node type is not registered")


def build_execution_plan(definition: WorkflowDefinition) -> WorkflowExecutionPlan:
    """Validate the complete graph before any run state is changed."""
    nodes = {node.node_id: node for node in definition.nodes}
    outgoing: dict[str, list[WorkflowEdge]] = {node_id: [] for node_id in nodes}
    incoming: dict[str, list[WorkflowEdge]] = {node_id: [] for node_id in nodes}
    for node in definition.nodes:
        validate_registered_node(node)
    for edge in definition.edges:
        outgoing[edge.source_node_id].append(edge)
        incoming[edge.target_node_id].append(edge)

    starts = [node for node in definition.nodes if node.type_id == NodeType.START]
    if len(starts) != 1:
        raise NodeRegistryError("workflow must contain exactly one registered start node")
    start = starts[0]
    if incoming[start.node_id] or len(outgoing[start.node_id]) != 1:
        raise NodeRegistryError("start node must have no input and exactly one output edge")

    for node in definition.nodes:
        edges = outgoing[node.node_id]
        parents = incoming[node.node_id]
        if node.type_id != NodeType.START and len(parents) != 1:
            raise NodeRegistryError("every non-start node must have exactly one incoming edge")
        if node.type_id == NodeType.END and edges:
            raise NodeRegistryError("end nodes cannot have outgoing edges")
        if node.type_id == NodeType.CONDITION:
            ports = [edge.source_port_id for edge in edges]
            if len(ports) != 2 or set(ports) != {"true", "false"}:
                raise NodeRegistryError("condition nodes require one true and one false edge")
        elif node.type_id not in {NodeType.END} and len(edges) != 1:
            raise NodeRegistryError("non-condition control nodes require exactly one output edge")

    reached: set[str] = set()
    pending = [start.node_id]
    while pending:
        node_id = pending.pop()
        if node_id in reached:
            continue
        reached.add(node_id)
        pending.extend(edge.target_node_id for edge in outgoing[node_id])
    if reached != set(nodes):
        raise NodeRegistryError("workflow contains nodes unreachable from its start node")

    return WorkflowExecutionPlan(
        nodes_by_id=nodes,
        outgoing_by_node={
            node_id: tuple(sorted(edges, key=lambda edge: (edge.source_port_id, edge.edge_id)))
            for node_id, edges in outgoing.items()
        },
        start_node_id=start.node_id,
    )


def execute_registered_node(node: NodeDefinition) -> NodeExecutionResult:
    """Execute one pure control node through a fixed enum-to-function mapping."""
    validate_registered_node(node)
    if node.type_id == NodeType.START:
        return NodeExecutionResult(output_port_id="out")
    if node.type_id == NodeType.END:
        return NodeExecutionResult(output_port_id=None)
    if node.type_id == NodeType.CONDITION:
        left = node.config["left"]
        right = node.config["right"]
        operator: Literal[
            "equals",
            "not_equals",
            "greater_than",
            "greater_than_or_equal",
            "less_than",
            "less_than_or_equal",
        ] = node.config["operator"]  # validated against the fixed set above
        comparisons = {
            "equals": lambda: left == right,
            "not_equals": lambda: left != right,
            "greater_than": lambda: left > right,
            "greater_than_or_equal": lambda: left >= right,
            "less_than": lambda: left < right,
            "less_than_or_equal": lambda: left <= right,
        }
        return NodeExecutionResult(output_port_id="true" if comparisons[operator]() else "false")
    raise NodeRegistryError("node type is not registered")
