from contextlib import contextmanager
from datetime import UTC, datetime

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
    WorkflowRunConflict,
    WorkflowRunNotFound,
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


def _active_run(store):
    nodes = (
        NodeDefinition(
            node_id="start",
            type_id=NodeType.START,
            label="Start",
            ports=(WorkflowPort(port_id="out", direction="output"),),
        ),
        NodeDefinition(
            node_id="finish",
            type_id=NodeType.END,
            label="Finish",
            ports=(WorkflowPort(port_id="in", direction="input"),),
        ),
    )
    edges = (
        WorkflowEdge(
            edge_id="edge-1",
            source_node_id="start",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    created = store.create_draft(
        owner_id="owner-1",
        name="State transition test",
        nodes=nodes,
        edges=edges,
        idempotency_key="definition-create-0001",
        now=datetime(2026, 12, 19, tzinfo=UTC),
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
        idempotency_key="workflow-run-create-0001",
    )


def _start_run(store, run_id):
    queued = store.transition_run_state(
        run_id, WorkflowRunState.QUEUED, owner_id="owner-1", expected_version=0
    )
    running = store.transition_run_state(
        run_id, WorkflowRunState.RUNNING, owner_id="owner-1", expected_version=1
    )
    return queued, running


def test_workflow_run_transitions_are_durable_and_append_ordered_events(tmp_path):
    path = tmp_path / "workflow.sqlite3"
    store = _store(path)
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]

    queued, running = _start_run(store, run_id)
    assert queued["workflow_run"]["state"] == "QUEUED"
    assert queued["workflow_run"]["version"] == 1
    assert running["workflow_run"]["state"] == "RUNNING"
    assert running["workflow_run"]["version"] == 2
    assert [event["event_type"] for event in running["events"]] == [
        "workflow.created",
        "workflow.queued",
        "workflow.running",
    ]
    assert [event["sequence"] for event in running["events"]] == [1, 2, 3]

    reopened = _store(path).get_run_for_owner(run_id, "owner-1")
    assert reopened["workflow_run"] == running["workflow_run"]
    assert reopened["snapshot"] == running["snapshot"]
    assert reopened["events"] == running["events"]


def test_workflow_run_rejects_stale_versions_invalid_transitions_and_foreign_owner(
    tmp_path,
):
    store = _store(tmp_path / "workflow.sqlite3")
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]

    with pytest.raises(WorkflowRunNotFound):
        store.transition_run_state(
            run_id,
            WorkflowRunState.QUEUED,
            owner_id="owner-2",
            expected_version=0,
        )

    with pytest.raises(WorkflowRunConflict):
        store.transition_run_state(
            run_id,
            WorkflowRunState.RUNNING,
            owner_id="owner-1",
            expected_version=0,
        )

    queued = store.transition_run_state(
        run_id, WorkflowRunState.QUEUED, owner_id="owner-1", expected_version=0
    )
    with pytest.raises(WorkflowRunConflict):
        store.transition_run_state(
            run_id,
            WorkflowRunState.RUNNING,
            owner_id="owner-1",
            expected_version=0,
        )
    unchanged = store.get_run_for_owner(run_id, "owner-1")
    assert unchanged["workflow_run"]["version"] == 1
    assert unchanged["workflow_run"]["state"] == "QUEUED"
    assert len(unchanged["events"]) == len(queued["events"]) == 2


def test_node_run_transitions_require_running_parent_and_exact_run_identity(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]
    node_run_id = created["node_runs"][0]["node_run_id"]

    with pytest.raises(WorkflowRunConflict):
        store.transition_node_run_state(
            run_id,
            node_run_id,
            NodeRunState.READY,
            owner_id="owner-1",
            expected_version=0,
        )

    with pytest.raises(WorkflowRunNotFound):
        store.transition_node_run_state(
            run_id,
            "f" * 32,
            NodeRunState.READY,
            owner_id="owner-1",
            expected_version=0,
        )

    _start_run(store, run_id)
    ready = store.transition_node_run_state(
        run_id,
        node_run_id,
        NodeRunState.READY,
        owner_id="owner-1",
        expected_version=0,
    )
    running = store.transition_node_run_state(
        run_id,
        node_run_id,
        NodeRunState.RUNNING,
        owner_id="owner-1",
        expected_version=1,
    )
    succeeded = store.transition_node_run_state(
        run_id,
        node_run_id,
        NodeRunState.SUCCEEDED,
        owner_id="owner-1",
        expected_version=2,
    )

    assert ready["node_runs"][0]["state"] == "READY"
    assert running["node_runs"][0]["state"] == "RUNNING"
    assert succeeded["node_runs"][0]["state"] == "SUCCEEDED"
    node_events = [
        event for event in succeeded["events"] if event["node_run_id"] == node_run_id
    ]
    assert [event["event_type"] for event in node_events] == [
        "node.ready",
        "node.running",
        "node.succeeded",
    ]
    assert all(event["message"] != node_run_id for event in node_events)


def test_node_run_rejects_stale_and_terminal_transitions_without_event(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]
    node_run_id = created["node_runs"][0]["node_run_id"]
    _start_run(store, run_id)

    ready = store.transition_node_run_state(
        run_id,
        node_run_id,
        NodeRunState.READY,
        owner_id="owner-1",
        expected_version=0,
    )
    with pytest.raises(WorkflowRunConflict):
        store.transition_node_run_state(
            run_id,
            node_run_id,
            NodeRunState.RUNNING,
            owner_id="owner-1",
            expected_version=0,
        )
    current = store.get_run_for_owner(run_id, "owner-1")
    assert current["node_runs"][0]["version"] == 1
    assert len(current["events"]) == len(ready["events"])


def test_transition_event_failure_rolls_back_state_and_snapshot(tmp_path, monkeypatch):
    store = _store(tmp_path / "workflow.sqlite3")
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]
    before = store.get_run_for_owner(run_id, "owner-1")

    def fail_append(*args, **kwargs):
        raise WorkflowRunConflict("event quota reached")

    monkeypatch.setattr(
        SQLiteWorkflowDefinitionStore, "_append_run_event", staticmethod(fail_append)
    )
    with pytest.raises(WorkflowRunConflict, match="event quota"):
        store.transition_run_state(
            run_id, WorkflowRunState.QUEUED, owner_id="owner-1", expected_version=0
        )

    monkeypatch.undo()
    after = store.get_run_for_owner(run_id, "owner-1")
    assert after["workflow_run"] == before["workflow_run"]
    assert after["snapshot"] == before["snapshot"]
    assert after["events"] == before["events"]


def test_workflow_terminal_states_require_consistent_node_outcomes(tmp_path):
    store = _store(tmp_path / "workflow.sqlite3")
    created = _active_run(store)
    run_id = created["workflow_run"]["workflow_run_id"]
    _start_run(store, run_id)

    with pytest.raises(WorkflowRunConflict, match="all node runs"):
        store.transition_run_state(
            run_id,
            WorkflowRunState.SUCCEEDED,
            owner_id="owner-1",
            expected_version=2,
        )
    with pytest.raises(WorkflowRunConflict, match="failed node"):
        store.transition_run_state(
            run_id,
            WorkflowRunState.FAILED,
            owner_id="owner-1",
            expected_version=2,
        )
    with pytest.raises(WorkflowRunConflict, match="settled"):
        store.transition_run_state(
            run_id,
            WorkflowRunState.CANCELLED,
            owner_id="owner-1",
            expected_version=2,
        )

    unchanged = store.get_run_for_owner(run_id, "owner-1")
    assert unchanged["workflow_run"]["state"] == "RUNNING"
    assert unchanged["workflow_run"]["version"] == 2

    first_node = created["node_runs"][0]
    second_node = created["node_runs"][1]
    store.transition_node_run_state(
        run_id,
        first_node["node_run_id"],
        NodeRunState.READY,
        owner_id="owner-1",
        expected_version=0,
    )
    store.transition_node_run_state(
        run_id,
        first_node["node_run_id"],
        NodeRunState.RUNNING,
        owner_id="owner-1",
        expected_version=1,
    )
    failed_nodes = store.transition_node_run_state(
        run_id,
        first_node["node_run_id"],
        NodeRunState.FAILED,
        owner_id="owner-1",
        expected_version=2,
    )
    failed_nodes = store.transition_node_run_state(
        run_id,
        second_node["node_run_id"],
        NodeRunState.SKIPPED,
        owner_id="owner-1",
        expected_version=0,
    )
    failed = store.transition_run_state(
        run_id,
        WorkflowRunState.FAILED,
        owner_id="owner-1",
        expected_version=2,
    )
    assert failed["workflow_run"]["state"] == "FAILED"
    assert failed["workflow_run"]["version"] == 3
    assert failed["events"][-1]["event_type"] == "workflow.failed"
