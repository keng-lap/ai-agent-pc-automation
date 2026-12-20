"""Fixed backend-owned registry for pure Workflow control nodes.

Capability nodes are deliberately registered as unavailable: this module never
loads plugins, imports handlers dynamically, launches processes, or dispatches
Jobs/Bundles.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .workflow_contract import NodeDefinition, NodeType, WorkflowDefinition, WorkflowEdge

NODE_REGISTRY_VERSION = "1.0"


class NodeRegistryPort(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    port_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    direction: Literal["input", "output"]


class NodeRegistryEntry(BaseModel):
    """Public, non-executable metadata for one backend-owned node contract."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    type_id: NodeType
    node_version: str = Field(pattern=r"^[1-9][0-9]*\.[0-9]+$")
    display_name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=240)
    input_schema: dict[str, object] | None
    output_schema: dict[str, object] | None
    input_ports: tuple[NodeRegistryPort, ...]
    output_ports: tuple[NodeRegistryPort, ...]
    supported_platforms: tuple[Literal["windows", "macos", "linux"], ...]
    implementation_status: Literal["IMPLEMENTED", "UNAVAILABLE"]
    side_effect_class: Literal["PURE", "CAPABILITY"]
    required_capabilities: tuple[str, ...]
    availability_note: str = Field(min_length=1, max_length=240)


def _empty_object_schema() -> dict[str, object]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


_NODE_REGISTRY: tuple[NodeRegistryEntry, ...] = (
    NodeRegistryEntry(
        type_id=NodeType.START,
        node_version="1.0",
        display_name="Start",
        description="Pure workflow entry control node.",
        input_schema=_empty_object_schema(),
        output_schema={
            "type": "object",
            "properties": {"port": {"const": "out"}},
            "required": ["port"],
            "additionalProperties": False,
        },
        input_ports=(),
        output_ports=(NodeRegistryPort(port_id="out", direction="output"),),
        supported_platforms=("windows", "macos", "linux"),
        implementation_status="IMPLEMENTED",
        side_effect_class="PURE",
        required_capabilities=(),
        availability_note="OS-neutral pure control logic; runtime storage must also be available.",
    ),
    NodeRegistryEntry(
        type_id=NodeType.END,
        node_version="1.0",
        display_name="End",
        description="Pure workflow terminal control node.",
        input_schema=_empty_object_schema(),
        output_schema=_empty_object_schema(),
        input_ports=(NodeRegistryPort(port_id="in", direction="input"),),
        output_ports=(),
        supported_platforms=("windows", "macos", "linux"),
        implementation_status="IMPLEMENTED",
        side_effect_class="PURE",
        required_capabilities=(),
        availability_note="OS-neutral pure control logic; runtime storage must also be available.",
    ),
    NodeRegistryEntry(
        type_id=NodeType.CONDITION,
        node_version="1.0",
        display_name="Condition",
        description="Compares two finite JSON scalar literals and selects a fixed branch.",
        input_schema={
            "type": "object",
            "properties": {
                "left": {"type": ["string", "number", "integer", "boolean", "null"]},
                "operator": {
                    "type": "string",
                    "enum": [
                        "equals",
                        "not_equals",
                        "greater_than",
                        "greater_than_or_equal",
                        "less_than",
                        "less_than_or_equal",
                    ],
                },
                "right": {"type": ["string", "number", "integer", "boolean", "null"]},
            },
            "required": ["left", "operator", "right"],
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "properties": {"selected_port": {"type": "string", "enum": ["true", "false"]}},
            "required": ["selected_port"],
            "additionalProperties": False,
        },
        input_ports=(NodeRegistryPort(port_id="in", direction="input"),),
        output_ports=(
            NodeRegistryPort(port_id="true", direction="output"),
            NodeRegistryPort(port_id="false", direction="output"),
        ),
        supported_platforms=("windows", "macos", "linux"),
        implementation_status="IMPLEMENTED",
        side_effect_class="PURE",
        required_capabilities=(),
        availability_note="Literal-only evaluation; no expressions, variables or dynamic handlers.",
    ),
    NodeRegistryEntry(
        type_id=NodeType.CAPABILITY,
        node_version="1.0",
        display_name="Capability request",
        description="Reserved contract identity for a future capability-backed node.",
        input_schema=None,
        output_schema=None,
        input_ports=(NodeRegistryPort(port_id="in", direction="input"),),
        output_ports=(NodeRegistryPort(port_id="out", direction="output"),),
        supported_platforms=(),
        implementation_status="UNAVAILABLE",
        side_effect_class="CAPABILITY",
        required_capabilities=(),
        availability_note="No provider, policy or exact-action approval implementation is enabled.",
    ),
)


def list_node_registry() -> tuple[NodeRegistryEntry, ...]:
    """Return the fixed catalog; entries contain metadata only, never handlers."""
    return _NODE_REGISTRY


def get_node_registry_entry(type_id: NodeType) -> NodeRegistryEntry | None:
    return next((entry for entry in _NODE_REGISTRY if entry.type_id == type_id), None)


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
    if operator not in {"equals", "not_equals"} and (
        isinstance(left, bool)
        or isinstance(right, bool)
        or not isinstance(left, (int, float))
        or not isinstance(right, (int, float))
    ):
        raise NodeRegistryError("ordered condition operands must both be numbers")


def validate_registered_node(node: NodeDefinition) -> None:
    """Validate version and configuration against the fixed backend-owned registry."""
    entry = get_node_registry_entry(node.type_id)
    if entry is None:
        raise NodeRegistryError("node type is not registered")
    if node.node_version != entry.node_version:
        raise NodeRegistryError("node version is not supported")
    if entry.implementation_status != "IMPLEMENTED" or entry.side_effect_class != "PURE":
        if node.type_id == NodeType.CAPABILITY:
            raise NodeRegistryError("capability nodes are unavailable in this runtime")
        raise NodeRegistryError("node implementation is unavailable in this runtime")
    if node.type_id in {NodeType.START, NodeType.END}:
        if node.config:
            raise NodeRegistryError("start and end nodes do not accept configuration")
        return
    if node.type_id == NodeType.CONDITION:
        _validate_condition_config(node.config)
        return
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
        operator = node.config["operator"]
        if operator == "equals":
            matched = left == right
        elif operator == "not_equals":
            matched = left != right
        elif operator == "greater_than":
            matched = left > right
        elif operator == "greater_than_or_equal":
            matched = left >= right
        elif operator == "less_than":
            matched = left < right
        else:
            matched = left <= right
        return NodeExecutionResult(output_port_id="true" if matched else "false")
    raise NodeRegistryError("node type is not registered")
