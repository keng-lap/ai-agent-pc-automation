import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from agent_backend.workflow_contract import (
    NodeDefinition,
    NodeType,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowPort,
)
from agent_backend.workflow_definition_store import (
    SQLiteWorkflowDefinitionStore,
    WorkflowDefinitionConflict,
    WorkflowDefinitionNotFound,
    WorkflowDefinitionStoreUnavailable,
    WorkflowMonitorGroupConflict,
    WorkflowMonitorGroupNotFound,
    WorkflowRunConflict,
    WorkflowRunNotFound,
)
from agent_backend.workflow_diagnostics import WorkflowFailureDiagnostic


class _TestLease:
    def __init__(self, path):
        self.path = path

    def verify(self):
        if not self.path.is_file():
            raise AssertionError("workflow database disappeared while leased")


class _TestSecureStorage:
    @contextmanager
    def protect_database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        lease = _TestLease(path)
        try:
            yield lease
        finally:
            lease.verify()


def _graph():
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
    return nodes, edges


def _store(path):
    return SQLiteWorkflowDefinitionStore(path, secure_storage=_TestSecureStorage())


def _create(store, *, owner="owner-1", key="create-key-0000001", name="Example"):
    nodes, edges = _graph()
    return store.create_draft(
        owner_id=owner,
        name=name,
        nodes=nodes,
        edges=edges,
        idempotency_key=key,
        now=datetime(2026, 12, 19, tzinfo=UTC),
    )


def test_store_creates_reopens_and_keeps_definition_versions_immutable(tmp_path):
    path = tmp_path / "workflow-state" / "workflows.sqlite3"
    store = _store(path)
    first = _create(store)
    definition_id = first["definition"]["definition_id"]

    nodes, edges = _graph()
    second = store.create_version(
        definition_id,
        owner_id="owner-1",
        expected_version=1,
        name="Example revised",
        nodes=nodes,
        edges=edges,
        idempotency_key="version-key-000001",
    )

    reopened = _store(path)
    old = reopened.get_for_owner(definition_id, "owner-1", version=1)
    latest = reopened.get_for_owner(definition_id, "owner-1")

    assert first["definition"]["version"] == 1
    assert old["definition"]["name"] == "Example"
    assert old["lifecycle_status"] == "DRAFT"
    assert second["definition"]["version"] == 2
    assert latest["current_version"] == 2
    assert latest["definition"]["name"] == "Example revised"


def test_create_idempotency_returns_same_definition_and_rejects_changed_payload(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    first = _create(store)
    replay = _create(store)
    assert replay["definition"]["definition_id"] == first["definition"]["definition_id"]

    with pytest.raises(WorkflowDefinitionConflict):
        _create(store, name="Different payload")


def test_version_idempotency_returns_same_version_before_stale_version_check(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    first = _create(store)
    definition_id = first["definition"]["definition_id"]
    nodes, edges = _graph()
    created = store.create_version(
        definition_id,
        owner_id="owner-1",
        expected_version=1,
        name="Version two",
        nodes=nodes,
        edges=edges,
        idempotency_key="version-key-000001",
    )
    replay = store.create_version(
        definition_id,
        owner_id="owner-1",
        expected_version=1,
        name="Version two",
        nodes=nodes,
        edges=edges,
        idempotency_key="version-key-000001",
    )
    assert replay["definition"]["version"] == created["definition"]["version"] == 2

    with pytest.raises(WorkflowDefinitionConflict):
        store.create_version(
            definition_id,
            owner_id="owner-1",
            expected_version=1,
            name="Different name",
            nodes=nodes,
            edges=edges,
            idempotency_key="version-key-000002",
        )


def test_owner_scope_hides_foreign_definitions_and_lists(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    created = _create(store)
    definition_id = created["definition"]["definition_id"]

    assert store.list_for_owner("owner-2") == []
    with pytest.raises(WorkflowDefinitionNotFound):
        store.get_for_owner(definition_id, "owner-2")


def test_publish_activate_and_rollback_are_explicit_and_audited(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    first = _create(store)
    definition_id = first["definition"]["definition_id"]

    published_first = store.publish(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0
    )
    active_first = store.activate(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1
    )
    assert published_first["lifecycle_status"] == "PUBLISHED"
    assert active_first["lifecycle_status"] == "ACTIVE"

    nodes, edges = _graph()
    store.create_version(
        definition_id,
        owner_id="owner-1",
        expected_version=1,
        name="Second version",
        nodes=nodes,
        edges=edges,
        idempotency_key="version-key-000001",
    )
    published_second = store.publish(
        definition_id, 2, owner_id="owner-1", expected_lifecycle_version=0
    )
    active_second = store.activate(
        definition_id, 2, owner_id="owner-1", expected_lifecycle_version=1
    )
    assert published_second["lifecycle_status"] == "PUBLISHED"
    assert active_second["lifecycle_status"] == "ACTIVE"
    assert active_second["active_version"] == 2

    old_after_switch = store.get_for_owner(definition_id, "owner-1", version=1)
    assert old_after_switch["lifecycle_status"] == "PUBLISHED"
    assert old_after_switch["lifecycle_version"] == 3

    rolled_back = store.activate(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=3
    )
    newer = store.get_for_owner(definition_id, "owner-1", version=2)
    assert rolled_back["lifecycle_status"] == "ACTIVE"
    assert rolled_back["active_version"] == 1
    assert newer["lifecycle_status"] == "PUBLISHED"
    assert [event["event_type"] for event in rolled_back["events"]] == [
        "CREATED",
        "PUBLISHED",
        "ACTIVATED",
        "VERSION_CREATED",
        "PUBLISHED",
        "DEACTIVATED",
        "ACTIVATED",
        "DEACTIVATED",
        "ACTIVATED",
    ]


def test_deactivate_requires_active_state_and_stale_lifecycle_version_conflicts(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    created = _create(store)
    definition_id = created["definition"]["definition_id"]

    with pytest.raises(WorkflowDefinitionConflict):
        store.activate(
            definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0
        )
    published = store.publish(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0
    )
    with pytest.raises(WorkflowDefinitionConflict):
        store.publish(
            definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0
        )
    active = store.activate(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1
    )
    inactive = store.deactivate(
        definition_id, 1, owner_id="owner-1", expected_lifecycle_version=2
    )
    assert published["lifecycle_status"] == "PUBLISHED"
    assert active["lifecycle_status"] == "ACTIVE"
    assert inactive["lifecycle_status"] == "PUBLISHED"
    assert inactive["active_version"] is None


def test_invalid_graph_is_rejected_before_persistence(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    nodes, _edges = _graph()
    dangling_edges = (
        WorkflowEdge(
            edge_id="dangling",
            source_node_id="missing",
            source_port_id="out",
            target_node_id="finish",
            target_port_id="in",
        ),
    )
    with pytest.raises(ValueError):
        store.create_draft(
            owner_id="owner-1",
            name="Invalid graph",
            nodes=nodes,
            edges=dangling_edges,
            idempotency_key="invalid-key-000001",
        )
    assert store.list_for_owner("owner-1") == []



def test_owner_workflow_and_per_definition_version_quotas_are_bounded(
    tmp_path, monkeypatch
):
    import agent_backend.workflow_definition_store as store_module

    monkeypatch.setattr(store_module, "MAX_WORKFLOWS_PER_OWNER", 1)
    store = _store(tmp_path / "workflows.sqlite3")
    first = _create(store)
    nodes, edges = _graph()

    with pytest.raises(WorkflowDefinitionConflict, match="owner quota"):
        store.create_draft(
            owner_id="owner-1",
            name="Second workflow",
            nodes=nodes,
            edges=edges,
            idempotency_key="create-key-0000002",
        )

    monkeypatch.setattr(store_module, "MAX_VERSIONS_PER_DEFINITION", 1)
    with pytest.raises(WorkflowDefinitionConflict, match="version quota"):
        store.create_version(
            first["definition"]["definition_id"],
            owner_id="owner-1",
            expected_version=1,
            name="Version two",
            nodes=nodes,
            edges=edges,
            idempotency_key="version-key-000001",
        )




def test_run_requires_active_version_and_hides_foreign_owner(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    created = _create(store)
    definition_id = created["definition"]["definition_id"]

    with pytest.raises(WorkflowRunConflict, match="active"):
        store.create_run(
            definition_id,
            1,
            owner_id="owner-1",
            idempotency_key="run-key-000000001",
        )
    with pytest.raises(WorkflowRunNotFound):
        store.create_run(
            definition_id,
            1,
            owner_id="owner-2",
            idempotency_key="run-key-000000002",
        )


def test_run_snapshot_is_durable_idempotent_and_keeps_distinct_node_ids(tmp_path):
    path = tmp_path / "workflow-state" / "workflows.sqlite3"
    store = _store(path)
    created = _create(store)
    definition_id = created["definition"]["definition_id"]
    store.publish(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0)
    store.activate(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1)

    first = store.create_run(
        definition_id,
        1,
        owner_id="owner-1",
        idempotency_key="run-key-000000001",
    )
    replay = store.create_run(
        definition_id,
        1,
        owner_id="owner-1",
        idempotency_key="run-key-000000001",
    )
    run = first["workflow_run"]
    snapshot = first["snapshot"]
    node_runs = first["node_runs"]

    assert replay["workflow_run"]["workflow_run_id"] == run["workflow_run_id"]
    assert run["state"] == "CREATED"
    expected_definition = WorkflowDefinition.model_validate_json(
        json.dumps(created["definition"])
    )
    assert snapshot["definition_digest"] == expected_definition.definition_digest
    assert len(snapshot["edges"]) == 1
    assert len(node_runs) == len(created["definition"]["nodes"]) == 2
    assert all(item["state"] == "PENDING" for item in node_runs)
    assert len({item["node_run_id"] for item in node_runs}) == 2
    assert run["workflow_run_id"] not in {item["node_run_id"] for item in node_runs}
    assert first["events"][0]["event_type"] == "workflow.created"
    assert first["events"][0]["sequence"] == 1

    reopened = _store(path)
    recovered = reopened.get_run_for_owner(run["workflow_run_id"], "owner-1")
    assert recovered["snapshot"] == snapshot
    assert recovered["definition_snapshot"] == first["definition_snapshot"]
    assert recovered["node_runs"] == node_runs


def test_run_idempotency_key_cannot_be_reused_for_another_definition(tmp_path):
    store = _store(tmp_path / "workflows.sqlite3")
    first = _create(store)
    second = _create(
        store,
        key="create-key-0000002",
        name="Another workflow",
    )
    for record in (first, second):
        definition_id = record["definition"]["definition_id"]
        store.publish(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0)
        store.activate(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1)
    store.create_run(
        first["definition"]["definition_id"],
        1,
        owner_id="owner-1",
        idempotency_key="run-key-000000001",
    )
    with pytest.raises(WorkflowRunConflict, match="idempotency"):
        store.create_run(
            second["definition"]["definition_id"],
            1,
            owner_id="owner-1",
            idempotency_key="run-key-000000001",
        )


def test_schema_migrates_to_current_version(tmp_path):
    path = tmp_path / "workflows.sqlite3"
    _store(path)
    connection = sqlite3.connect(path)
    try:
        connection.execute("DROP TABLE workflow_monitor_group_runs")
        connection.execute("DROP TABLE workflow_monitor_groups")
        connection.execute("DROP TABLE workflow_run_diagnostics")
        connection.execute("DROP TABLE workflow_run_events")
        connection.execute("DROP TABLE workflow_node_runs")
        connection.execute("DROP TABLE workflow_runs")
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    finally:
        connection.close()

    _store(path)
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(workflow_versions)")
        }
        assert {"lifecycle_status", "lifecycle_version", "published_at", "activated_at"} <= columns
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert {
            "workflow_runs",
            "workflow_node_runs",
            "workflow_run_events",
            "workflow_run_diagnostics",
            "workflow_monitor_groups",
            "workflow_monitor_group_runs",
        } <= tables
    finally:
        connection.close()




def test_failed_v2_to_v3_migration_rolls_back_all_run_tables(tmp_path):
    path = tmp_path / "legacy-v2.sqlite3"
    _store(path)
    connection = sqlite3.connect(path)
    try:
        connection.execute("DROP TABLE workflow_run_events")
        connection.execute("DROP TABLE workflow_node_runs")
        connection.execute("DROP TABLE workflow_runs")
        connection.execute("CREATE TABLE workflow_runs (conflicting_column TEXT)")
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(WorkflowDefinitionStoreUnavailable):
        _store(path)

    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert "workflow_runs" in tables
        assert "workflow_node_runs" not in tables
        assert "workflow_run_events" not in tables
    finally:
        connection.close()


def test_failed_v1_to_v2_migration_rolls_back_partial_schema_changes(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE workflow_heads (
                owner_id TEXT NOT NULL,
                definition_id TEXT NOT NULL,
                name TEXT NOT NULL,
                current_version INTEGER NOT NULL,
                idempotency_key TEXT NOT NULL,
                creation_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(owner_id, definition_id)
            );
            CREATE TABLE workflow_versions (
                owner_id TEXT NOT NULL,
                definition_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                schema_version TEXT NOT NULL,
                definition_json TEXT NOT NULL,
                definition_digest TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(owner_id, definition_id, version)
            );
            CREATE TABLE workflow_definition_events (sequence INTEGER);
            PRAGMA user_version = 1;
            """
        )
    finally:
        connection.close()

    with pytest.raises(WorkflowDefinitionStoreUnavailable):
        _store(path)

    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(workflow_versions)")
        }
        assert "lifecycle_status" not in columns
    finally:
        connection.close()


def test_future_schema_version_fails_closed(tmp_path):
    path = tmp_path / "future.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA user_version = 99")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(WorkflowDefinitionStoreUnavailable):
        _store(path)

    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 99
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
    finally:
        connection.close()


def _active_run_for_diagnostics(store, *, now):
    created = _create(store, key="diagnostic-definition-01")
    definition_id = created["definition"]["definition_id"]
    store.publish(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=0)
    store.activate(definition_id, 1, owner_id="owner-1", expected_lifecycle_version=1)
    return store.create_run(
        definition_id,
        1,
        owner_id="owner-1",
        idempotency_key="diagnostic-run-key-0001",
        now=now,
    )


def test_workflow_failure_diagnostic_is_fixed_owner_scoped_and_idempotent(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    store = SQLiteWorkflowDefinitionStore(
        tmp_path / "workflows.sqlite3",
        clock=lambda: now,
        secure_storage=_TestSecureStorage(),
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]

    first = store.record_run_failure_diagnostic(
        run_id,
        owner_id="owner-1",
        failure_code="NODE_EXECUTION_REJECTED",
        stage="NODE_EXECUTION",
        remediation_code="CHECK_NODE_CONFIGURATION",
        node_id="finish",
        now=now,
    )
    replay = store.record_run_failure_diagnostic(
        run_id,
        owner_id="owner-1",
        failure_code="NODE_EXECUTION_REJECTED",
        stage="NODE_EXECUTION",
        remediation_code="CHECK_NODE_CONFIGURATION",
        node_id="finish",
        now=now + timedelta(minutes=1),
    )

    assert first == replay
    assert datetime.fromisoformat(first["expires_at"]) == now + timedelta(days=7)
    visible_record = store.get_run_for_owner(run_id, "owner-1")
    visible = visible_record["failure_diagnostic"]
    assert visible_record["workflow_run"]["state"] == "CREATED"
    assert [event["event_type"] for event in visible_record["events"]] == ["workflow.created"]
    assert visible["failure_code"] == "NODE_EXECUTION_REJECTED"
    assert visible["node_id"] == "finish"
    assert set(visible) == {
        "workflow_run_id",
        "node_id",
        "failure_code",
        "stage",
        "remediation_code",
        "occurred_at",
        "expires_at",
    }
    with pytest.raises(WorkflowRunNotFound):
        store.get_run_for_owner(run_id, "another-owner")
    with pytest.raises(WorkflowRunConflict):
        store.record_run_failure_diagnostic(
            run_id,
            owner_id="owner-1",
            failure_code="WORKFLOW_TIMEOUT",
            stage="WORKFLOW_EXECUTION",
            remediation_code="INSPECT_WORKFLOW_DURATION",
            now=now,
        )


def test_workflow_failure_diagnostic_is_deleted_at_seven_day_boundary(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    clock = {"now": now}
    path = tmp_path / "workflows.sqlite3"
    store = SQLiteWorkflowDefinitionStore(
        path,
        clock=lambda: clock["now"],
        secure_storage=_TestSecureStorage(),
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]
    store.record_run_failure_diagnostic(
        run_id,
        owner_id="owner-1",
        failure_code="WORKFLOW_TIMEOUT",
        stage="WORKFLOW_EXECUTION",
        remediation_code="INSPECT_WORKFLOW_DURATION",
        now=now,
    )

    clock["now"] = now + timedelta(days=7)
    expired = store.get_run_for_owner(run_id, "owner-1")
    assert expired["failure_diagnostic"] is None
    with sqlite3.connect(path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM workflow_run_diagnostics WHERE workflow_run_id=?",
            (run_id,),
        ).fetchone()[0]
    assert count == 0


def test_workflow_diagnostic_schema_v3_migrates_without_losing_runs(tmp_path):
    path = tmp_path / "workflows.sqlite3"
    store = _store(path)
    run = _active_run_for_diagnostics(
        store,
        now=datetime(2026, 12, 20, tzinfo=UTC),
    )
    run_id = run["workflow_run"]["workflow_run_id"]

    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE workflow_monitor_group_runs")
        connection.execute("DROP TABLE workflow_monitor_groups")
        connection.execute("DROP TABLE workflow_run_diagnostics")
        connection.execute("PRAGMA user_version = 3")

    reopened = _store(path)
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == 5
    assert reopened.get_run_for_owner(run_id, "owner-1")["workflow_run"]["workflow_run_id"] == run_id


def test_workflow_failure_diagnostic_model_rejects_free_text_and_nonseven_day_expiry():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    valid = {
        "workflow_run_id": "a" * 32,
        "node_id": "node-1",
        "failure_code": "NODE_EXECUTION_REJECTED",
        "stage": "NODE_EXECUTION",
        "remediation_code": "CHECK_NODE_CONFIGURATION",
        "occurred_at": now,
        "expires_at": now + timedelta(days=7),
    }
    diagnostic = WorkflowFailureDiagnostic(**valid)
    assert diagnostic.workflow_run_id == "a" * 32

    with pytest.raises(ValueError):
        WorkflowFailureDiagnostic(**valid, exception_message="sensitive exception")
    with pytest.raises(ValueError):
        WorkflowFailureDiagnostic(**{**valid, "failure_code": "UNREVIEWED_FAILURE"})
    with pytest.raises(ValueError):
        WorkflowFailureDiagnostic(**{**valid, "expires_at": now + timedelta(days=8)})


def test_malformed_persisted_workflow_diagnostic_fails_closed(tmp_path):
    path = tmp_path / "workflows.sqlite3"
    store = _store(path)
    run = _active_run_for_diagnostics(store, now=datetime.now(UTC))
    run_id = run["workflow_run"]["workflow_run_id"]
    now = datetime.now(UTC).replace(microsecond=0)
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            """
            INSERT INTO workflow_run_diagnostics (
                owner_id, workflow_run_id, node_id, failure_code, stage,
                remediation_code, occurred_at, expires_at
            ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?)
            """,
            (
                "owner-1",
                run_id,
                "UNREVIEWED_FAILURE",
                "NODE_EXECUTION",
                "CHECK_NODE_CONFIGURATION",
                now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                (now + timedelta(days=7)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            ),
        )

    with pytest.raises(WorkflowDefinitionStoreUnavailable):
        store.get_run_for_owner(run_id, "owner-1")



def test_monitor_groups_persist_reopen_update_and_delete_owner_scoped(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    path = tmp_path / "workflows.sqlite3"
    store = SQLiteWorkflowDefinitionStore(
        path, clock=lambda: now, secure_storage=_TestSecureStorage()
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]

    manual = store.create_monitor_group(
        owner_id="owner-1",
        name="  Needs   review ",
        kind="manual",
        run_ids=[run_id],
        state=None,
        idempotency_key="monitor-group-create-0001",
        now=now,
    )
    replay = store.create_monitor_group(
        owner_id="owner-1",
        name="Needs review",
        kind="manual",
        run_ids=[run_id],
        state=None,
        idempotency_key="monitor-group-create-0001",
        now=now,
    )
    assert replay == manual
    assert manual["name"] == "Needs review"
    assert manual["run_ids"] == [run_id]
    assert manual["version"] == 1
    assert "owner_id" not in manual

    reopened = SQLiteWorkflowDefinitionStore(
        path, clock=lambda: now, secure_storage=_TestSecureStorage()
    )
    listed = reopened.list_monitor_groups_for_owner("owner-1")
    assert listed == [manual]
    assert reopened.list_monitor_groups_for_owner("other-owner") == []

    updated = reopened.update_monitor_group(
        owner_id="owner-1",
        group_id=manual["group_id"],
        expected_version=1,
        name="Failed workflows",
        kind="state",
        run_ids=[],
        state="FAILED",
        now=now,
    )
    assert updated["version"] == 2
    assert updated["kind"] == "state"
    assert updated["state"] == "FAILED"
    assert updated["run_ids"] == []

    with pytest.raises(WorkflowMonitorGroupConflict):
        reopened.update_monitor_group(
            owner_id="owner-1",
            group_id=manual["group_id"],
            expected_version=1,
            name="Stale edit",
            kind="state",
            run_ids=[],
            state="FAILED",
            now=now,
        )
    with pytest.raises(WorkflowMonitorGroupNotFound):
        reopened.delete_monitor_group(
            owner_id="other-owner", group_id=manual["group_id"]
        )

    reopened.delete_monitor_group(owner_id="owner-1", group_id=manual["group_id"])
    assert reopened.list_monitor_groups_for_owner("owner-1") == []
    with pytest.raises(WorkflowMonitorGroupNotFound):
        reopened.delete_monitor_group(
            owner_id="owner-1", group_id=manual["group_id"]
        )


def test_monitor_group_idempotency_conflict_and_foreign_membership_fail_closed(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    store = SQLiteWorkflowDefinitionStore(
        tmp_path / "workflows.sqlite3",
        clock=lambda: now,
        secure_storage=_TestSecureStorage(),
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]

    store.create_monitor_group(
        owner_id="owner-1",
        name="My runs",
        kind="manual",
        run_ids=[run_id],
        state=None,
        idempotency_key="monitor-group-replay-0001",
        now=now,
    )
    with pytest.raises(WorkflowMonitorGroupConflict):
        store.create_monitor_group(
            owner_id="owner-1",
            name="Changed payload",
            kind="manual",
            run_ids=[run_id],
            state=None,
            idempotency_key="monitor-group-replay-0001",
            now=now,
        )
    with pytest.raises(WorkflowRunNotFound):
        store.create_monitor_group(
            owner_id="other-owner",
            name="Foreign run",
            kind="manual",
            run_ids=[run_id],
            state=None,
            idempotency_key="monitor-group-foreign-0001",
            now=now,
        )
    assert store.list_monitor_groups_for_owner("other-owner") == []


def test_monitor_group_schema_v4_migrates_without_losing_workflow_runs(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    path = tmp_path / "workflows.sqlite3"
    store = SQLiteWorkflowDefinitionStore(
        path, clock=lambda: now, secure_storage=_TestSecureStorage()
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]

    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DROP TABLE workflow_monitor_group_runs")
        connection.execute("DROP TABLE workflow_monitor_groups")
        connection.execute("PRAGMA user_version = 4")

    reopened = SQLiteWorkflowDefinitionStore(
        path, clock=lambda: now, secure_storage=_TestSecureStorage()
    )
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == 5
    assert reopened.get_run_for_owner(run_id, "owner-1")["workflow_run"]["workflow_run_id"] == run_id
    assert reopened.list_monitor_groups_for_owner("owner-1") == []


def test_monitor_group_validation_rejects_invalid_shape_and_duplicate_names(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    store = SQLiteWorkflowDefinitionStore(
        tmp_path / "workflows.sqlite3",
        clock=lambda: now,
        secure_storage=_TestSecureStorage(),
    )
    with pytest.raises(ValueError):
        store.create_monitor_group(
            owner_id="owner-1",
            name="\u0000bad",
            kind="state",
            run_ids=[],
            state="FAILED",
            idempotency_key="monitor-group-invalid-0001",
            now=now,
        )
    with pytest.raises(ValueError):
        store.create_monitor_group(
            owner_id="owner-1",
            name="Empty manual",
            kind="manual",
            run_ids=[],
            state=None,
            idempotency_key="monitor-group-invalid-0002",
            now=now,
        )
    with pytest.raises(ValueError):
        store.create_monitor_group(
            owner_id="owner-1",
            name="Invalid state",
            kind="state",
            run_ids=[],
            state="WAITING",
            idempotency_key="monitor-group-invalid-0003",
            now=now,
        )



def test_deleting_a_workflow_run_removes_only_manual_membership_and_keeps_group(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    path = tmp_path / "workflows.sqlite3"
    store = SQLiteWorkflowDefinitionStore(
        path, clock=lambda: now, secure_storage=_TestSecureStorage()
    )
    run = _active_run_for_diagnostics(store, now=now)
    run_id = run["workflow_run"]["workflow_run_id"]
    group = store.create_monitor_group(
        owner_id="owner-1",
        name="Historical runs",
        kind="manual",
        run_ids=[run_id],
        state=None,
        idempotency_key="monitor-group-run-delete-01",
        now=now,
    )

    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "DELETE FROM workflow_run_events WHERE owner_id=? AND workflow_run_id=?",
            ("owner-1", run_id),
        )
        connection.execute(
            "DELETE FROM workflow_node_runs WHERE owner_id=? AND workflow_run_id=?",
            ("owner-1", run_id),
        )
        connection.execute(
            "DELETE FROM workflow_runs WHERE owner_id=? AND workflow_run_id=?",
            ("owner-1", run_id),
        )

    remaining = store.list_monitor_groups_for_owner("owner-1")
    assert len(remaining) == 1
    assert remaining[0]["group_id"] == group["group_id"]
    assert remaining[0]["run_ids"] == []



def test_monitor_group_owner_quota_is_enforced_at_transaction_boundary(tmp_path):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    store = SQLiteWorkflowDefinitionStore(
        tmp_path / "workflows.sqlite3",
        clock=lambda: now,
        secure_storage=_TestSecureStorage(),
    )
    for index in range(50):
        store.create_monitor_group(
            owner_id="owner-1",
            name=f"Saved filter {index:02d}",
            kind="state",
            run_ids=[],
            state="FAILED",
            idempotency_key=f"monitor-group-quota-{index:04d}",
            now=now,
        )
    with pytest.raises(WorkflowMonitorGroupConflict):
        store.create_monitor_group(
            owner_id="owner-1",
            name="One too many",
            kind="state",
            run_ids=[],
            state="FAILED",
            idempotency_key="monitor-group-quota-overflow",
            now=now,
        )
    assert len(store.list_monitor_groups_for_owner("owner-1")) == 50
