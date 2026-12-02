"""API tests for exact evidence-bound software approval without execution."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from agent_backend import software_approval_api as api
from agent_backend.auth_audit import AUTH_AUDIT_SINK
from agent_backend.software_approval import VerifiedPackageEvidence, build_install_approval_binding
from agent_backend.software_evidence import EvidenceNotFound

NOW = datetime.now(UTC)
PLAN_ID = "1" * 32
PLAN_DIGEST = "a" * 64


def make_binding():
    evidence = VerifiedPackageEvidence(
        evidence_id="e" * 32,
        package_id="DBeaver.DBeaver.Community",
        package_name="DBeaver Community Edition",
        publisher="DBeaver Corp",
        version="26.2.4",
        source="winget",
        installer_type="exe",
        installer_silent_switch="/S",
        installer_url="https://github.com/dbeaver/dbeaver/releases/download/26.2.4/dbeaver.exe",
        official_release_url="https://github.com/dbeaver/dbeaver/releases/tag/26.2.4",
        manifest_source_url="https://github.com/microsoft/winget-pkgs/tree/cccccccccccccccccccccccccccccccccccccccc",
        repository_commit="c" * 40,
        installer_sha256="b" * 64,
        manifest_sha256="c" * 64,
        signer_subject="CN=DBeaver, O=DBeaver Corp",
        signer_certificate_sha256="e" * 64,
        architecture="x64",
        scope="user",
        verified_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )
    return build_install_approval_binding(plan_digest=PLAN_DIGEST, evidence=evidence)


def setup_context(monkeypatch, *, owner="owner-1", session="session-1", accepted=True):
    class StepUp:
        def __init__(self):
            self.created = []
            self.verified = []
            self.invalidated = []

        def create(self, **kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(challenge_id="f" * 32, expires_at=NOW.timestamp() + 120)

        def invalidate_plan(self, **kwargs):
            self.invalidated.append(kwargs)
            return 1

        def verify_and_consume(self, **kwargs):
            self.verified.append(kwargs)
            if "secret_loader" in kwargs:
                self.loaded_secret = kwargs["secret_loader"]()
            return accepted

        def get(self, _challenge_id):
            return SimpleNamespace(status="active")

    step_up = StepUp()
    principal = SimpleNamespace(owner_sub=owner, session_id=session)
    class ReservationStore:
        def __init__(self):
            self.created = []
            self.reserved = []
            self.revoked = []
            self.revoke_conflict = False

        def create_approval(self, **kwargs):
            self.created.append(kwargs)

        def revoke_active_approvals_for_plan(self, **kwargs):
            self.revoked.append(kwargs)
            if self.revoke_conflict:
                from agent_backend.approval_reservation_store import ApprovalReservationConflict
                raise ApprovalReservationConflict("already queued")
            return 1

        def reserve(self, **kwargs):
            self.reserved.append(kwargs)
            return SimpleNamespace(reservation_id="reservation-123", state="RESERVED")

    reservation_store = ReservationStore()
    monkeypatch.setattr(api, "_reservation_store", lambda _request: reservation_store)
    services = SimpleNamespace(
        step_up=step_up,
        secret_store=SimpleNamespace(load=lambda owner_sub: "test-secret"),
    )
    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda _request, **_kwargs: (services, principal, "test-secret"),
    )
    monkeypatch.setattr(
        api,
        "_get_install_plan",
        lambda _plan_id, **_kwargs: SimpleNamespace(
            plan_id=PLAN_ID,
            plan_digest=PLAN_DIGEST,
            evidence_id="e" * 32,
            package_id="DBeaver.DBeaver.Community",
            package_name="DBeaver Community Edition",
            publisher="DBeaver Corp",
            version="26.2.4",
            architecture="x64",
            scope="user",
        ),
    )
    api._bindings.clear()
    api._consumed_bindings.clear()
    return step_up, principal, reservation_store


def test_scope_change_revokes_pending_approval_evidence_and_plan(monkeypatch):
    step_up, principal, reservation_store = setup_context(monkeypatch)
    revoked_evidence = []
    revoked_plans = []
    monkeypatch.setattr(api.software_evidence_registry, "revoke", revoked_evidence.append)
    monkeypatch.setattr(
        api.software_install_plan_store,
        "revoke",
        lambda plan_id, **kwargs: revoked_plans.append((plan_id, kwargs["owner_id"])),
    )

    response = api.revoke_software_install_proposal(PLAN_ID, request=object())

    assert response == {"revoked": True, "revoked_approvals": 1}
    assert reservation_store.revoked == [{"plan_id": PLAN_ID, "owner_id": principal.owner_sub}]
    assert step_up.invalidated == [{
        "owner_sub": principal.owner_sub,
        "session_id": principal.session_id,
        "plan_id": PLAN_ID,
    }]
    assert revoked_evidence == ["e" * 32]
    assert revoked_plans == [(PLAN_ID, principal.owner_sub)]
    assert PLAN_ID not in api._bindings


def test_scope_change_refuses_to_revoke_proposal_after_install_is_queued(monkeypatch):
    _step_up, _principal, reservation_store = setup_context(monkeypatch)
    reservation_store.revoke_conflict = True
    revoked_evidence = []
    revoked_plans = []
    monkeypatch.setattr(api.software_evidence_registry, "revoke", revoked_evidence.append)
    monkeypatch.setattr(
        api.software_install_plan_store,
        "revoke",
        lambda *args, **kwargs: revoked_plans.append(args),
    )

    from fastapi import HTTPException
    with pytest.raises(HTTPException) as captured:
        api.revoke_software_install_proposal(PLAN_ID, request=object())

    assert captured.value.status_code == 409
    assert revoked_evidence == []
    assert revoked_plans == []


def test_challenge_binds_exact_evidence_digest_and_returns_no_execution(monkeypatch):
    binding = make_binding()
    step_up, _principal, reservation_store = setup_context(monkeypatch)
    monkeypatch.setattr(
        api.software_evidence_registry,
        "bind_to_plan",
        lambda **_kwargs: binding,
    )

    response = api.create_software_approval_challenge(
        PLAN_ID,
        api.SoftwareApprovalChallengeRequest(evidence_id="e" * 32),
        request=object(),
    )

    assert response.approval_digest == binding.approval_digest
    assert response.package_id == binding.evidence.package_id
    assert response.package_name == binding.evidence.package_name
    assert response.publisher == binding.evidence.publisher
    assert response.installer_sha256 == binding.evidence.installer_sha256
    assert response.manifest_sha256 == binding.evidence.manifest_sha256
    assert response.official_release_url == binding.evidence.official_release_url
    assert response.manifest_source_url == binding.evidence.manifest_source_url
    assert response.repository_commit == binding.evidence.repository_commit
    assert response.installer_type == binding.evidence.installer_type
    assert response.notice == "APPROVAL_REQUIRED_FOR_REAL_INSTALL"
    assert reservation_store.created[0]["approval_id"] == "f" * 32
    assert reservation_store.created[0]["action_digest"] == binding.approval_digest
    assert step_up.created[0]["action_digest"] == binding.approval_digest
    assert step_up.created[0]["plan_id"] == PLAN_ID



def test_generic_publisher_approval_challenge_allows_no_vendor_release_url(monkeypatch):
    base = make_binding().evidence
    evidence = base.model_copy(update={
        "package_id": "Discord.Discord",
        "package_name": "Discord",
        "publisher": "Discord Inc",
        "installer_url": "https://stable.dl2.discordapp.net/DiscordSetup.exe",
        "official_release_url": None,
    })
    binding = build_install_approval_binding(plan_digest=PLAN_DIGEST, evidence=evidence)
    setup_context(monkeypatch)
    monkeypatch.setattr(
        api,
        "_get_install_plan",
        lambda *_args, **_kwargs: SimpleNamespace(
            plan_id=PLAN_ID,
            plan_digest=PLAN_DIGEST,
            evidence_id=evidence.evidence_id,
            package_id=evidence.package_id,
            package_name=evidence.package_name,
            publisher=evidence.publisher,
            version=evidence.version,
            architecture=evidence.architecture,
            scope=evidence.scope,
        ),
    )
    monkeypatch.setattr(
        api.software_evidence_registry,
        "bind_to_plan",
        lambda **_kwargs: binding,
    )
    response = api.create_software_approval_challenge(
        PLAN_ID,
        api.SoftwareApprovalChallengeRequest(evidence_id=evidence.evidence_id),
        request=object(),
    )
    assert response.package_id == "Discord.Discord"
    assert response.official_release_url is None
    assert response.approval_digest == binding.approval_digest


def test_confirm_consumes_exact_digest_and_persists_queued_install(monkeypatch):
    binding = make_binding()
    step_up, _principal, reservation_store = setup_context(monkeypatch)
    monkeypatch.setattr(
        api.software_evidence_registry,
        "bind_to_plan",
        lambda **_kwargs: binding,
    )
    api._bindings[PLAN_ID] = ("owner-1", "session-1", binding)
    requested_plan_owners = []
    original_get_plan = api._get_install_plan

    def get_plan_for_owner(plan_id, *, owner_id):
        requested_plan_owners.append((plan_id, owner_id))
        return original_get_plan(plan_id, owner_id=owner_id)

    monkeypatch.setattr(api, "_get_install_plan", get_plan_for_owner)

    response = api.confirm_software_approval(
        PLAN_ID,
        api.SoftwareApprovalProofRequest(challenge_id="f" * 32, totp_code="123456"),
        request=object(),
    )

    assert requested_plan_owners == [(PLAN_ID, "owner-1")]
    assert response.approved is True
    assert response.notice == "APPROVED_QUEUED_NOT_YET_EXECUTED"
    assert response.execution_state == "QUEUED"
    assert response.reservation_id == "reservation-123"
    assert reservation_store.reserved[0]["approval_id"] == "f" * 32
    assert reservation_store.reserved[0]["binding_json"] == binding.model_dump_json()
    assert reservation_store.reserved[0]["workflow_id"] == "unknown"
    assert reservation_store.reserved[0]["correlation_id"] == "unknown"
    assert response.approval_digest == binding.approval_digest
    assert step_up.verified[0]["action_digest"] == binding.approval_digest
    assert step_up.verified[0]["code"] == "123456"
    assert callable(step_up.verified[0]["secret_loader"])
    assert step_up.loaded_secret == "test-secret"


def test_confirm_rejects_binding_from_another_session(monkeypatch):
    binding = make_binding()
    setup_context(monkeypatch, owner="owner-2", session="session-2")
    api._bindings[PLAN_ID] = ("owner-1", "session-1", binding)

    with pytest.raises(Exception) as error:
        api.confirm_software_approval(
            PLAN_ID,
            api.SoftwareApprovalProofRequest(challenge_id="f" * 32, totp_code="123456"),
            request=object(),
        )
    assert getattr(error.value, "status_code", None) == 403


def test_confirm_rejects_expired_or_revoked_evidence(monkeypatch):
    binding = make_binding()
    setup_context(monkeypatch)
    def expired(**_kwargs):
        raise EvidenceNotFound("expired")
    monkeypatch.setattr(api.software_evidence_registry, "bind_to_plan", expired)
    api._bindings[PLAN_ID] = ("owner-1", "session-1", binding)

    with pytest.raises(Exception) as error:
        api.confirm_software_approval(
            PLAN_ID,
            api.SoftwareApprovalProofRequest(challenge_id="f" * 32, totp_code="123456"),
            request=object(),
        )
    assert getattr(error.value, "status_code", None) == 409
    assert PLAN_ID not in api._bindings


def test_invalid_totp_never_returns_approval(monkeypatch):
    AUTH_AUDIT_SINK.clear()
    binding = make_binding()
    step_up, _principal, reservation_store = setup_context(monkeypatch, accepted=False)
    monkeypatch.setattr(api.software_evidence_registry, "bind_to_plan", lambda **_kwargs: binding)
    api._bindings[PLAN_ID] = ("owner-1", "session-1", binding)

    with pytest.raises(Exception) as error:
        api.confirm_software_approval(
            PLAN_ID,
            api.SoftwareApprovalProofRequest(challenge_id="f" * 32, totp_code="000000"),
            request=object(),
        )
    assert getattr(error.value, "status_code", None) == 403
    assert step_up.verified[0]["action_digest"] == binding.approval_digest
    events = AUTH_AUDIT_SINK.snapshot()
    assert len(events) == 1
    assert events[0].reason == "invalid_software_approval"
    assert events[0].outcome == "denied"
    assert reservation_store.reserved == []


def test_successful_confirmation_consumes_plan_binding_and_rejects_replay(monkeypatch):
    binding = make_binding()
    step_up, _principal, _store = setup_context(monkeypatch)
    monkeypatch.setattr(api.software_evidence_registry, "bind_to_plan", lambda **_kwargs: binding)
    api._bindings[PLAN_ID] = ("owner-1", "session-1", binding)
    payload = api.SoftwareApprovalProofRequest(challenge_id="f" * 32, totp_code="123456")

    first = api.confirm_software_approval(PLAN_ID, payload, request=object())
    assert first.approved is True
    assert first.execution_state == "QUEUED"
    assert api._consumed_bindings[PLAN_ID] == binding.evidence.expires_at

    with pytest.raises(Exception) as error:
        api.confirm_software_approval(PLAN_ID, payload, request=object())
    assert getattr(error.value, "status_code", None) == 409
    assert len(step_up.verified) == 1


def test_consumed_binding_cannot_create_another_challenge(monkeypatch):
    binding = make_binding()
    setup_context(monkeypatch)
    monkeypatch.setattr(api.software_evidence_registry, "bind_to_plan", lambda **_kwargs: binding)
    api._consumed_bindings[PLAN_ID] = binding.evidence.expires_at

    with pytest.raises(Exception) as error:
        api.create_software_approval_challenge(
            PLAN_ID,
            api.SoftwareApprovalChallengeRequest(evidence_id="e" * 32),
            request=object(),
        )
    assert getattr(error.value, "status_code", None) == 409



def test_install_job_history_is_owner_scoped_and_returns_safe_package_summary(monkeypatch):
    from types import SimpleNamespace

    binding = make_binding()
    requested = []

    class Store:
        def list_install_jobs(self, *, owner_id, limit):
            requested.append((owner_id, limit))
            return [{
                "reservation_id": "a" * 32,
                "plan_id": PLAN_ID,
                "state": "RUNNING",
                "attempts": 1,
                "version": 3,
                "result_code": None,
                "lease_expires_at": "2026-11-22T00:10:00Z",
                "created_at": "2026-11-22T00:00:00Z",
                "updated_at": "2026-11-22T00:05:00Z",
                "binding_json": binding.model_dump_json(),
                "events": [{
                    "sequence": 1,
                    "state": "QUEUED",
                    "occurred_at": "2026-11-22T00:00:00Z",
                    "outcome": "success",
                    "result_code": None,
                }],
            }]

    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda *_args, **_kwargs: (None, SimpleNamespace(owner_sub="owner-1"), None),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        approval_reservation_store=Store(),
    )))

    response = api.list_software_install_jobs(request, limit=10)

    assert requested == [("owner-1", 10)]
    assert response.jobs[0].package_id == binding.evidence.package_id
    assert response.jobs[0].package_name == binding.evidence.package_name
    assert response.jobs[0].version == binding.evidence.version
    assert response.jobs[0].state == "RUNNING"
    assert response.jobs[0].events[0].state == "QUEUED"
    assert not hasattr(response.jobs[0], "binding_json")
    assert not hasattr(response.jobs[0], "lease_token")
    assert not hasattr(response.jobs[0], "action_digest")


def test_install_job_status_is_owner_scoped_and_exposes_only_safe_fields(monkeypatch):
    from types import SimpleNamespace

    from agent_backend import software_approval_api as api

    requested = []
    job = SimpleNamespace(
        reservation_id="a" * 32,
        state="RUNNING",
        attempts=1,
        version=4,
        result_code=None,
        lease_expires_at="2026-11-22T00:10:00Z",
        owner_id="owner-1",
        action_digest="f" * 64,
        binding_json="private-binding",
        worker_id="worker-1",
        lease_token="lease-value",
    )

    class Store:
        def get_install_job(self, *, reservation_id, owner_id):
            requested.append((reservation_id, owner_id))
            return job

    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda *_args, **_kwargs: (None, SimpleNamespace(owner_sub="owner-1"), None),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        approval_reservation_store=Store(),
    )))

    response = api.get_software_install_job_status("a" * 32, request)

    assert requested == [("a" * 32, "owner-1")]
    assert response.state == "RUNNING"
    assert response.attempts == 1
    assert not hasattr(response, "binding_json")
    assert not hasattr(response, "lease_token")
    assert not hasattr(response, "action_digest")



def test_install_job_status_accepts_canonical_uuid_reservation_id(monkeypatch):
    from types import SimpleNamespace

    from agent_backend import software_approval_api as api

    reservation_id = "12345678-1234-5678-1234-567812345678"
    requested = []

    class Store:
        def get_install_job(self, *, reservation_id, owner_id):
            requested.append((reservation_id, owner_id))
            return SimpleNamespace(
                reservation_id=reservation_id,
                state="QUEUED",
                attempts=0,
                version=1,
                result_code=None,
                lease_expires_at=None,
            )

    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda *_args, **_kwargs: (None, SimpleNamespace(owner_sub="owner-1"), None),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        approval_reservation_store=Store(),
    )))

    response = api.get_software_install_job_status(reservation_id, request)

    assert requested == [(reservation_id, "owner-1")]
    assert response.reservation_id == reservation_id
    assert response.state == "QUEUED"


def test_install_job_status_hides_other_owners_jobs(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from agent_backend import software_approval_api as api
    from agent_backend.approval_reservation_store import ApprovalReservationNotFound

    class Store:
        def get_install_job(self, **_kwargs):
            raise ApprovalReservationNotFound("not found")

    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda *_args, **_kwargs: (None, SimpleNamespace(owner_sub="owner-1"), None),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        approval_reservation_store=Store(),
    )))

    with pytest.raises(HTTPException) as error:
        api.get_software_install_job_status("b" * 32, request)

    assert error.value.status_code == 404


def test_owner_can_recover_committed_install_job_by_plan_without_new_approval(monkeypatch):
    from types import SimpleNamespace

    job = SimpleNamespace(
        reservation_id="12345678-1234-5678-1234-567812345678",
        state="RUNNING",
        attempts=1,
        version=3,
        result_code=None,
        lease_expires_at="2026-11-23T13:00:00Z",
    )
    requested = []

    class Store:
        def get_install_job_for_plan(self, *, plan_id, owner_id):
            requested.append((plan_id, owner_id))
            return job

    monkeypatch.setattr(
        api,
        "_authenticated_context",
        lambda *_args, **_kwargs: (None, SimpleNamespace(owner_sub="owner-1"), None),
    )
    monkeypatch.setattr(api, "_get_install_plan", lambda plan_id, *, owner_id: SimpleNamespace(plan_id=plan_id))
    monkeypatch.setattr(api, "_reservation_store", lambda _request: Store())

    response = api.get_software_install_job_for_plan(PLAN_ID, request=object())

    assert requested == [(PLAN_ID, "owner-1")]
    assert response.reservation_id == job.reservation_id
    assert response.state == "RUNNING"
    assert response.attempts == 1
