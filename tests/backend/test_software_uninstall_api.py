from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from agent_backend import software_uninstall_api as api
from agent_backend.software_uninstall_plans import software_uninstall_plan_store
from agent_backend.winget_inventory import InstalledPackage


@pytest.fixture
def client(monkeypatch):
    package = InstalledPackage(
        candidate_id="a" * 32,
        package_id="Example.Editor",
        version="2.4.1",
        source="winget",
        display_name="Example.Editor",
    )
    monkeypatch.setattr(api, "read_installed_packages", lambda: (package,))
    app = FastAPI()

    @app.middleware("http")
    async def principal(request: Request, call_next):
        request.state.principal = SimpleNamespace(owner_sub="owner-1", session_id="session-1")
        request.state.correlation_id = "6f1d8e34-0a7b-4f89-9a13-0c8a4d4b8e21"
        return await call_next(request)

    class FakeStepUp:
        def __init__(self):
            self.created = []
            self.invalidated = []

        def create(self, **kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(
                challenge_id="c" * 32,
                expires_at=datetime.now(UTC).timestamp() + 120,
            )

        def verify_and_consume(self, **kwargs):
            kwargs["secret_loader"]()
            return True

        def get(self, _challenge_id):
            return SimpleNamespace(status="active")

        def invalidate_challenge(self, **kwargs):
            self.invalidated.append(kwargs["challenge_id"])
            return True

        def invalidate_plan(self, **_kwargs):
            return None

    class FakeApprovalStore:
        def __init__(self):
            self.records = []
            self.jobs = []
            self.consumed = set()

        def has_active_approval(self, **kwargs):
            return any(
                item["owner_id"] == kwargs["owner_id"]
                and item["plan_id"] == kwargs["plan_id"]
                for item in self.records
            )

        def create_approval(self, **kwargs):
            if getattr(self, "fail_create", False):
                raise api.UninstallApprovalConflict("simulated uniqueness race")
            self.records.append(kwargs)

        def consume_and_enqueue(self, **kwargs):
            if kwargs["approval_id"] in self.consumed:
                raise api.UninstallApprovalConflict("already consumed")
            self.consumed.add(kwargs["approval_id"])
            self.jobs.append(kwargs)
            return "d" * 32

        def list_jobs(self, *, owner_id, limit):
            return [
                {
                    "reservation_id": "d" * 32,
                    "plan_id": job["plan_id"],
                    "state": "QUEUED",
                    "attempts": 0,
                    "result_code": None,
                    "created_at": "2026-12-02T00:00:00Z",
                    "updated_at": "2026-12-02T00:00:00Z",
                    "binding_json": job["binding_json"],
                }
                for job in self.jobs[:limit]
            ] if owner_id == "owner-1" else []

        def get_job_for_plan(self, **kwargs):
            job = next(item for item in self.jobs if item["plan_id"] == kwargs["plan_id"])
            return {
                "reservation_id": "d" * 32,
                "plan_id": job["plan_id"],
                "state": "QUEUED",
                "attempts": 0,
                "result_code": None,
                "created_at": "2026-12-02T00:00:00Z",
                "updated_at": "2026-12-02T00:00:00Z",
                "binding_json": job["binding_json"],
            }

    app.state.auth_services = SimpleNamespace(
        secret_store=SimpleNamespace(load=lambda **_kwargs: "test-secret"),
        step_up=FakeStepUp(),
    )
    app.state.uninstall_approval_store = FakeApprovalStore()
    app.include_router(api.router)
    return TestClient(app)


def test_proposal_requires_exact_inventory_candidate_and_returns_non_authorizing_plan(client):
    response = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "software.uninstall"
    assert body["package_id"] == "Example.Editor"
    assert body["installed_version"] == "2.4.1"
    assert body["scope"] is None
    assert body["notice"] == "PROPOSAL_ONLY_REQUIRES_SEPARATE_APPROVAL"
    plan = software_uninstall_plan_store.get(body["plan_id"], owner_id="owner-1")
    assert plan.plan_digest == body["plan_digest"]


def test_proposal_rejects_candidate_not_in_fresh_inventory(client):
    response = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "b" * 32},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The selected installed-software candidate is no longer current."
    )


def test_proposal_rejects_client_supplied_package_identity(client):
    response = client.post(
        "/api/software/uninstall/proposals",
        json={
            "candidate_id": "a" * 32,
            "package_id": "Attacker.Package",
            "version": "9.9",
        },
    )

    assert response.status_code == 422


def test_proposal_fails_closed_when_inventory_unavailable(client, monkeypatch):
    def unavailable():
        raise api.WinGetInventoryError("do not expose")

    monkeypatch.setattr(api, "read_installed_packages", unavailable)
    response = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    )

    assert response.status_code == 503
    assert "do not expose" not in response.text


def test_uninstall_approval_challenge_is_bound_to_exact_plan_and_persisted(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    response = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["plan_id"] == proposal["plan_id"]
    assert body["package_id"] == "Example.Editor"
    assert body["notice"] == "EXACT_ACTION_TOTP_REQUIRED"
    assert len(body["approval_digest"]) == 64
    record = client.app.state.uninstall_approval_store.records[0]
    assert record["approval_id"] == body["challenge_id"]
    assert record["plan_id"] == proposal["plan_id"]
    assert record["plan_digest"] == proposal["plan_digest"]
    assert record["action_digest"] == body["approval_digest"]


def test_duplicate_uninstall_approval_does_not_invalidate_original_challenge(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    path = f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval"
    first = client.post(path)
    second = client.post(path)

    assert first.status_code == 200
    assert second.status_code == 409
    assert len(client.app.state.auth_services.step_up.created) == 1
    assert len(client.app.state.uninstall_approval_store.records) == 1


def test_totp_confirmation_atomically_queues_exact_uninstall_job(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    challenge = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval",
    ).json()

    response = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval/confirm",
        json={"challenge_id": challenge["challenge_id"], "totp_code": "123456"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["execution_state"] == "QUEUED"
    assert body["notice"] == "APPROVED_QUEUED_NOT_YET_EXECUTED"
    assert body["package_id"] == "Example.Editor"
    job = client.app.state.uninstall_approval_store.jobs[0]
    assert job["plan_id"] == proposal["plan_id"]
    assert job["action_digest"] == challenge["approval_digest"]
    assert "Example.Editor" in job["binding_json"]


def test_uninstall_job_status_is_owner_scoped(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    challenge = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval",
    ).json()
    client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval/confirm",
        json={"challenge_id": challenge["challenge_id"], "totp_code": "123456"},
    )

    response = client.get(f"/api/software/uninstall/proposals/{proposal['plan_id']}/job")

    assert response.status_code == 200
    assert response.json()["state"] == "QUEUED"
    assert response.json()["reservation_id"] == "d" * 32
    assert response.json()["package_id"] == "Example.Editor"
    assert response.json()["version"] == "2.4.1"
    assert "binding_json" not in response.json()


def test_uninstall_job_history_is_authenticated_and_bounded(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    challenge = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval",
    ).json()
    client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval/confirm",
        json={"challenge_id": challenge["challenge_id"], "totp_code": "123456"},
    )

    response = client.get("/api/software/uninstall/jobs?limit=10")

    assert response.status_code == 200
    assert len(response.json()["jobs"]) == 1
    assert response.json()["jobs"][0]["state"] == "QUEUED"
    assert response.json()["jobs"][0]["package_id"] == "Example.Editor"
    assert response.json()["jobs"][0]["version"] == "2.4.1"
    assert "binding_json" not in response.json()["jobs"][0]
    assert client.get("/api/software/uninstall/jobs?limit=101").status_code == 422


def test_approval_persistence_race_invalidates_only_new_challenge(client):
    proposal = client.post(
        "/api/software/uninstall/proposals",
        json={"candidate_id": "a" * 32},
    ).json()
    client.app.state.uninstall_approval_store.fail_create = True

    response = client.post(
        f"/api/software/uninstall/proposals/{proposal['plan_id']}/approval",
    )

    assert response.status_code == 409
    assert client.app.state.auth_services.step_up.invalidated == ["c" * 32]
