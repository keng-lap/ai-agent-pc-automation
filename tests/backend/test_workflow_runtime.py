from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event

import pytest

from agent_backend.workflow_contract import (
    NodeDefinition,
    NodeRunState,
    NodeType,
    WorkflowEdge,
    WorkflowPort,
    WorkflowRunState,
)
from agent_backend.workflow_definition_store import (
    SQLiteWorkflowDefinitionStore,
    WorkflowDefinitionStoreUnavailable,
    WorkflowRunConflict,
)
from agent_backend.workflow_executor import WorkflowRuntimeWorker
from agent_backend.workflow_node_registry import (
    NodeExecutionResult,
    NodeRegistryError,
    build_execution_plan,
    execute_registered_node,
)


class _Lease:
    def __init__(self, path):
        self.path = path

    def verify(self):
        if not self.path.is_file():
            raise AssertionError("workflow database disappeared while leased")


class _SecureStorage:
    @contextmanager
    def protect_database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        lease = _Lease(path)
        try:
            yield lease
        finally:
            lease.verify()


def _store(path):
    return SQLiteWorkflowDefinitionStore(path, secure_storage=_SecureStorage())


def _node(node_id, node_type, ports, config=None):
    return NodeDefinition(
        node_id=node_id,
        type_id=node_type,
        label=node_id,
        config=config or {},
        ports=tuple(WorkflowPort(port_id=port_id, direction=direction) for port_id, direction in ports),
    )


def _linear_graph():
    nodes = (
        _node("start", NodeType.START, (("out", "output"),)),
        _node("finish", NodeType.END, (("in", "input"),)),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-start-end",
            source_node_id="start",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    return nodes, edges


def _conditional_graph(left=True):
    nodes = (
        _node("start", NodeType.START, (("out", "output"),)),
        _node(
            "condition",
            NodeType.CONDITION,
            (("in", "input"), ("true", "output"), ("false", "output")),
            {"left": left, "operator": "equals", "right": True},
        ),
        _node("true-end", NodeType.END, (("in", "input"),)),
        _node("false-end", NodeType.END, (("in", "input"),)),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-start-condition",
            source_node_id="start",
            source_port_id="out",
            target_node_id="condition",
            target_port_id="in",
        ),
        WorkflowEdge(
            edge_id="edge-condition-true",
            source_node_id="condition",
            source_port_id="true",
            target_node_id="true-end",
            target_port_id="in",
        ),
        WorkflowEdge(
            edge_id="edge-condition-false",
            source_node_id="condition",
            source_port_id="false",
            target_node_id="false-end",
            target_port_id="in",
        ),
    )
    return nodes, edges


def _active_run(store, nodes=None, edges=None):
    if nodes is None or edges is None:
        nodes, edges = _linear_graph()
    created = store.create_draft(
        owner_id="owner-1",
        name="Runtime test",
        nodes=nodes,
        edges=edges,
        idempotency_key="runtime-definition-key-01",
        now=datetime(2026, 12, 20, tzinfo=UTC),
    )
    definition_id = created["definition"]["definition_id"]
    store.publish(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0
    )
    store.activate(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1
    )
    return store.create_run(
        definition_id,
        1,
        owner_id="owner-1",
        idempotency_key="runtime-run-key-0001",
    )


def _queue(store, run):
    return store.transition_run_state(
        run["workflow_run"]["workflow_run_id"],
        WorkflowRunState.QUEUED,
        owner_id="owner-1",
        expected_version=0,
    )


def test_fixed_registry_executes_only_core_control_nodes():
    nodes, edges = _conditional_graph()
    plan = build_execution_plan(
        _definition_for_registry(nodes, edges)
    )
    assert plan.start_node_id == "start"
    assert execute_registered_node(plan.nodes_by_id["start"]).output_port_id == "out"
    assert execute_registered_node(plan.nodes_by_id["condition"]).output_port_id == "true"
    assert execute_registered_node(plan.nodes_by_id["true-end"]).output_port_id is None


def _definition_for_registry(nodes, edges):
    from datetime import datetime
    from uuid import uuid4

    from agent_backend.workflow_contract import WorkflowDefinition

    return WorkflowDefinition(
        definition_id=uuid4().hex,
        owner_id="owner-1",
        version=1,
        name="Registry test",
        nodes=nodes,
        edges=edges,
        updated_at=datetime.now(UTC),
    )


def test_registry_rejects_capability_nodes_and_invalid_graphs_before_execution():
    capability = _node(
        "capability",
        NodeType.CAPABILITY,
        (("in", "input"), ("out", "output")),
    )
    start = _node("start", NodeType.START, (("out", "output"),))
    finish = _node("finish", NodeType.END, (("in", "input"),))
    edges = (
        WorkflowEdge(
            edge_id="edge-1",
            source_node_id="start",
            source_port_id="out",
            target_node_id="capability",
            target_port_id="in",
        ),
        WorkflowEdge(
            edge_id="edge-2",
            source_node_id="capability",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    with pytest.raises(NodeRegistryError, match="capability nodes are unavailable"):
        build_execution_plan(_definition_for_registry((start, capability, finish), edges))

    disconnected = _node("orphan", NodeType.END, (("in", "input"),))
    linear_nodes, linear_edges = _linear_graph()
    with pytest.raises(NodeRegistryError, match="exactly one incoming edge"):
        build_execution_plan(
            _definition_for_registry((*linear_nodes, disconnected), linear_edges)
        )


@pytest.mark.parametrize(
    ("left", "expected_selected", "expected_skipped"),
    [
        (True, "true-end", "false-end"),
        (False, "false-end", "true-end"),
    ],
)
def test_sequential_executor_runs_one_condition_branch_and_skips_the_other(
    tmp_path, left, expected_selected, expected_skipped
):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store, *_conditional_graph(left))
    queued = _queue(store, run)
    assert queued["workflow_run"]["state"] == "QUEUED"

    worker = WorkflowRuntimeWorker(store, stop_event=Event())
    assert worker.run_once() is True

    completed = store.get_run_for_owner(
        run["workflow_run"]["workflow_run_id"], "owner-1"
    )
    assert completed["workflow_run"]["state"] == "SUCCEEDED"
    states = {item["node_id"]: item["state"] for item in completed["node_runs"]}
    assert states["start"] == "SUCCEEDED"
    assert states["condition"] == "SUCCEEDED"
    assert states[expected_selected] == "SUCCEEDED"
    assert states[expected_skipped] == "SKIPPED"
    assert completed["events"][-1]["event_type"] == "workflow.succeeded"


def test_worker_does_not_execute_created_runs_until_explicitly_queued(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    worker = WorkflowRuntimeWorker(store, stop_event=Event())

    assert worker.run_once() is False
    unchanged = store.get_run_for_owner(
        run["workflow_run"]["workflow_run_id"], "owner-1"
    )
    assert unchanged["workflow_run"]["state"] == "CREATED"
    assert all(item["state"] == "PENDING" for item in unchanged["node_runs"])


def test_cancellation_before_queue_is_durable_and_skips_all_nodes(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]

    cancelled = store.request_run_cancellation(run_id, owner_id="owner-1")
    assert cancelled["workflow_run"]["state"] == "CANCELLED"
    assert all(item["state"] == "SKIPPED" for item in cancelled["node_runs"])
    assert cancelled["events"][-1]["event_type"] == "workflow.cancelled"
    with pytest.raises(WorkflowRunConflict):
        store.transition_run_state(
            run_id,
            WorkflowRunState.QUEUED,
            owner_id="owner-1",
            expected_version=cancelled["workflow_run"]["version"],
        )


def test_running_cancellation_is_recorded_and_worker_settles_remaining_nodes(tmp_path, monkeypatch):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]
    _queue(store, run)
    running = store.transition_run_state(
        run_id, WorkflowRunState.RUNNING, owner_id="owner-1", expected_version=1
    )
    requested = store.request_run_cancellation(run_id, owner_id="owner-1")
    assert requested["workflow_run"]["state"] == "RUNNING"
    assert requested["events"][-1]["event_type"] == "workflow.cancel_requested"

    worker = WorkflowRuntimeWorker(store, stop_event=Event())
    worker._finish_cancelled(run_id, "owner-1", set())
    cancelled = store.get_run_for_owner(run_id, "owner-1")
    assert cancelled["workflow_run"]["state"] == "CANCELLED"
    assert all(item["state"] == "SKIPPED" for item in cancelled["node_runs"])
    assert cancelled["workflow_run"]["version"] == running["workflow_run"]["version"] + 1


def test_crash_recovery_marks_running_and_unfinished_nodes_unknown_without_retry(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]
    _queue(store, run)
    store.transition_run_state(
        run_id, WorkflowRunState.RUNNING, owner_id="owner-1", expected_version=1
    )
    node_run = run["node_runs"][0]
    store.transition_node_run_state(
        run_id, node_run["node_run_id"], NodeRunState.READY,
        owner_id="owner-1", expected_version=0,
    )
    store.transition_node_run_state(
        run_id, node_run["node_run_id"], NodeRunState.RUNNING,
        owner_id="owner-1", expected_version=1,
    )

    assert store.recover_interrupted_runs() == 1
    recovered = store.get_run_for_owner(run_id, "owner-1")
    assert recovered["workflow_run"]["state"] == "UNKNOWN"
    assert all(item["state"] == "UNKNOWN" for item in recovered["node_runs"])
    assert recovered["failure_diagnostic"]["failure_code"] == "WORKER_INTERRUPTED"
    assert recovered["failure_diagnostic"]["remediation_code"] == "REVIEW_UNKNOWN_RUN"
    assert store.list_queued_runs() == []
    assert WorkflowRuntimeWorker(store, stop_event=Event()).run_once() is False


def test_timeout_marks_run_unknown_instead_of_retrying(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]
    _queue(store, run)
    clock_values = iter([0.0, 0.0, 0.0, 2.0])
    worker = WorkflowRuntimeWorker(
        store, stop_event=Event(), monotonic=lambda: next(clock_values)
    )

    assert worker.run_once() is True
    timed_out = store.get_run_for_owner(run_id, "owner-1")
    assert timed_out["workflow_run"]["state"] == "UNKNOWN"
    assert all(item["state"] == "UNKNOWN" for item in timed_out["node_runs"])
    assert timed_out["failure_diagnostic"]["failure_code"] == "NODE_TIMEOUT"
    assert timed_out["failure_diagnostic"]["node_id"] == "start"
    assert store.list_queued_runs() == []



def test_shutdown_between_nodes_marks_unfinished_run_unknown(tmp_path, monkeypatch):
    import agent_backend.workflow_executor as executor_module

    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]
    _queue(store, run)
    stop_event = Event()

    def stop_after_first_node(node):
        stop_event.set()
        return NodeExecutionResult(output_port_id="out")

    monkeypatch.setattr(executor_module, "execute_registered_node", stop_after_first_node)
    worker = WorkflowRuntimeWorker(store, stop_event=stop_event)
    assert worker.run_once() is True

    stopped = store.get_run_for_owner(run_id, "owner-1")
    assert stopped["workflow_run"]["state"] == "UNKNOWN"
    states = {item["node_id"]: item["state"] for item in stopped["node_runs"]}
    assert states == {"start": "SUCCEEDED", "finish": "UNKNOWN"}


def test_worker_waits_and_recovers_after_transient_poll_storage_error():
    class _RecoveringStore:
        def __init__(self):
            self.calls = 0

        def list_queued_runs(self, *, limit):
            self.calls += 1
            if self.calls == 1:
                raise WorkflowDefinitionStoreUnavailable("synthetic storage outage")
            return []

    class _StopAfterTwoWaits:
        def __init__(self):
            self.waits = 0

        def is_set(self):
            return self.waits >= 2

        def wait(self, _interval):
            self.waits += 1
            return self.waits >= 2

    store = _RecoveringStore()
    stop_event = _StopAfterTwoWaits()
    worker = WorkflowRuntimeWorker(
        store, stop_event=stop_event, poll_interval=0.001
    )

    worker.run_forever()
    assert store.calls == 2
    assert stop_event.waits == 2



def test_node_failure_is_terminal_and_remaining_nodes_are_skipped(tmp_path, monkeypatch):
    import agent_backend.workflow_executor as executor_module

    store = _store(tmp_path / "workflow.sqlite3")
    run = _active_run(store)
    run_id = run["workflow_run"]["workflow_run_id"]
    _queue(store, run)

    def fail_node(_node):
        raise NodeRegistryError("synthetic fixed-handler failure")

    monkeypatch.setattr(executor_module, "execute_registered_node", fail_node)
    worker = WorkflowRuntimeWorker(store, stop_event=Event())
    assert worker.run_once() is True

    failed = store.get_run_for_owner(run_id, "owner-1")
    assert failed["workflow_run"]["state"] == "FAILED"
    assert failed["failure_diagnostic"]["failure_code"] == "NODE_EXECUTION_REJECTED"
    assert failed["failure_diagnostic"]["node_id"] == "start"
    assert "synthetic fixed-handler failure" not in str(failed["failure_diagnostic"])
    states = {item["node_id"]: item["state"] for item in failed["node_runs"]}
    assert states == {"start": "FAILED", "finish": "SKIPPED"}
    assert store.list_queued_runs() == []

def test_node_registry_exposes_versioned_typed_platform_metadata_and_rejects_mismatch():
    from agent_backend.workflow_node_registry import (
        NODE_REGISTRY_VERSION,
        get_node_registry_entry,
        list_node_registry,
    )

    assert NODE_REGISTRY_VERSION == "1.0"
    entries = {entry.type_id: entry for entry in list_node_registry()}
    assert set(entries) == set(NodeType)

    start = entries[NodeType.START]
    assert start.node_version == "1.0"
    assert start.implementation_status == "IMPLEMENTED"
    assert start.side_effect_class == "PURE"
    assert start.supported_platforms == ("windows", "macos", "linux")
    assert start.input_schema == {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }

    condition = get_node_registry_entry(NodeType.CONDITION)
    assert condition is not None
    assert condition.input_schema["required"] == ["left", "operator", "right"]
    assert condition.input_schema["additionalProperties"] is False
    assert condition.output_schema["properties"]["selected_port"]["enum"] == [
        "true",
        "false",
    ]

    capability = entries[NodeType.CAPABILITY]
    assert capability.implementation_status == "UNAVAILABLE"
    assert capability.side_effect_class == "CAPABILITY"
    assert capability.input_schema is None
    assert capability.output_schema is None
    assert capability.supported_platforms == ()
    assert not hasattr(capability, "handler")

    nodes, edges = _linear_graph()
    unsupported_version = nodes[0].model_copy(update={"node_version": "2.0"})
    with pytest.raises(NodeRegistryError, match="node version is not supported"):
        build_execution_plan(
            _definition_for_registry((unsupported_version, nodes[1]), edges)
        )
