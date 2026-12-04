"""Tests for Windows-local verified install proposal creation."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from agent_backend import software_install_api as api
from agent_backend.software_approval import VerifiedPackageEvidence
from agent_backend.software_discovery import InstallerCandidate
from agent_backend.software_staging import StagedInstaller

NOW = datetime.now(UTC)


def make_candidate(**changes):
    values = {
        "package_id": "DBeaver.DBeaver.Community",
        "package_name": "DBeaver Community Edition",
        "publisher": "DBeaver Corp",
        "version": "26.2.5",
        "architecture": "x64",
        "scope": "user",
        "installer_type": "exe",
        "installer_silent_switch": "/S",
        "installer_url": "https://github.com/dbeaver/dbeaver/releases/download/26.2.5/dbeaver-ce-26.2.5-windows-x86_64.exe",
        "installer_domain": "github.com",
        "installer_sha256": "a" * 64,
        "manifest_sha256": "b" * 64,
        "repository_commit": "c" * 40,
        "manifest_source_url": "https://github.com/microsoft/winget-pkgs/tree/c",
        "checked_at": NOW.isoformat(),
        "publisher_verification": "NOT_CHECKED",
        "official_version": None,
        "official_release_url": None,
        "official_asset_sha256": None,
        "official_asset_id": None,
        "limitations": (),
    }
    values.update(changes)
    return InstallerCandidate(**values)


def make_evidence():
    return VerifiedPackageEvidence(
        evidence_id="e" * 32,
        package_id="DBeaver.DBeaver.Community",
        package_name="DBeaver Community Edition",
        publisher="DBeaver Corp",
        version="26.2.5",
        source="winget",
        installer_type="exe",
        installer_silent_switch="/S",
        installer_url="https://github.com/dbeaver/dbeaver/releases/download/26.2.5/dbeaver-ce-26.2.5-windows-x86_64.exe",
        official_release_url=None,
        manifest_source_url="https://github.com/microsoft/winget-pkgs/tree/c",
        repository_commit="c" * 40,
        installer_sha256="a" * 64,
        manifest_sha256="b" * 64,
        signer_subject="CN=DBeaver, O=DBeaver Corp",
        signer_certificate_sha256="d" * 64,
        architecture="x64",
        scope="user",
        verified_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )


def make_request(tmp_path):
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(
            job_store_path=tmp_path / "jobs.sqlite",
            install_worker_thread=SimpleNamespace(is_alive=lambda: True),
        )),
        state=SimpleNamespace(principal=SimpleNamespace(owner_sub="owner-1")),
    )


def test_verified_candidate_creates_an_exact_install_plan_and_cleans_staged_file(monkeypatch, tmp_path):
    candidate = make_candidate()
    staged_path = tmp_path / "installer.exe"
    staged_path.write_bytes(b"verified installer")
    staged = StagedInstaller(
        package_id=candidate.package_id,
        version=candidate.version,
        architecture=candidate.architecture,
        file_path=str(staged_path),
        file_size=18,
        sha256="a" * 64,
        authenticode_valid=True,
        signature_subject="CN=DBeaver Corporation",
        signature_sha256="d" * 64,
        official_release_url=candidate.official_release_url,
        staged_at=NOW.isoformat(),
    )
    evidence = make_evidence()
    emitted = []
    monkeypatch.setattr(api, "emit_event", lambda **kwargs: emitted.append(kwargs))
    monkeypatch.setattr(api.sys, "platform", "win32")
    monkeypatch.setattr(api._repository, "discover", lambda **_kwargs: SimpleNamespace(status="CONDITIONAL", candidate=candidate))
    monkeypatch.setattr(api._stager, "stage", lambda *_args, **_kwargs: staged)
    monkeypatch.setattr(api.software_evidence_registry, "register_staged_candidate", lambda **_kwargs: evidence)

    response = api.create_software_install_proposal(
        api.SoftwareInstallProposalRequest(
            package_id=candidate.package_id,
            version=candidate.version,
            architecture="x64",
        ),
        request=make_request(tmp_path),
    )

    plan = api.software_install_plan_store.get(response.plan_id, owner_id="owner-1")
    assert response.evidence_id == evidence.evidence_id
    assert response.package_id == evidence.package_id
    assert response.version == evidence.version
    assert response.notice == "VERIFIED_PROPOSAL_REQUIRES_EXACT_ACTION_TOTP"
    assert plan.evidence_id == evidence.evidence_id
    assert plan.plan_digest
    event_codes = [event["event_code"] for event in emitted]
    assert event_codes.index("INSTALLER_VERIFICATION_COMPLETED") < event_codes.index(
        "INSTALL_PROPOSAL_CREATED"
    )
    verification_event = next(
        event for event in emitted
        if event["event_code"] == "INSTALLER_VERIFICATION_COMPLETED"
    )
    assert verification_event["fields"] == {
        "manifest_sha256_verified": True,
        "authenticode_chain_verified": True,
        "publisher_identity_check": "NOT_PERFORMED_BY_POLICY",
        "signer_fingerprint_bound": True,
    }
    from agent_backend.software_install_plans import InstallPlanNotFound

    with pytest.raises(InstallPlanNotFound):
        api.software_install_plan_store.get(response.plan_id, owner_id="different-owner")
    assert not staged_path.exists()



def test_generic_package_proposal_uses_publisher_independent_sha256_trust_path(monkeypatch, tmp_path):
    candidate = make_candidate(
        package_id="Acme.Editor",
        package_name="Acme Editor",
        publisher="Acme Inc",
        installer_url="https://downloads.acme.example/editor.exe",
        installer_domain="downloads.acme.example",
        publisher_verification="NOT_CHECKED",
        official_version=None,
        official_release_url=None,
        official_asset_sha256=None,
        official_asset_id=None,
    )
    staged_path = tmp_path / "generic-installer.exe"
    staged_path.write_bytes(b"verified installer")
    staged = StagedInstaller(
        package_id=candidate.package_id,
        version=candidate.version,
        architecture=candidate.architecture,
        file_path=str(staged_path),
        file_size=18,
        sha256="a" * 64,
        authenticode_valid=True,
        signature_subject="CN=Acme Inc, O=Acme Inc",
        signature_sha256="d" * 64,
        official_release_url=None,
        staged_at=NOW.isoformat(),
    )
    evidence = make_evidence().model_copy(update={
        "package_id": "Acme.Editor",
        "package_name": "Acme Editor",
        "publisher": "Acme Inc",
        "installer_url": "https://downloads.acme.example/editor.exe",
        "official_release_url": None,
    })
    stage_calls = []
    monkeypatch.setattr(api.sys, "platform", "win32")
    monkeypatch.setattr(api._repository, "discover", lambda **_kwargs: SimpleNamespace(status="CONDITIONAL", candidate=candidate))
    monkeypatch.setattr(api._stager, "stage", lambda *args, **kwargs: (stage_calls.append(args) or staged))
    monkeypatch.setattr(api.software_evidence_registry, "register_staged_candidate", lambda **_kwargs: evidence)
    response = api.create_software_install_proposal(
        api.SoftwareInstallProposalRequest(package_id="Acme.Editor", version=candidate.version),
        request=make_request(tmp_path),
    )
    assert response.package_id == "Acme.Editor"
    assert stage_calls
    assert not staged_path.exists()


def test_unsupported_portable_installer_type_is_rejected_before_staging(monkeypatch, tmp_path):
    candidate = make_candidate(installer_type="portable")
    stage_calls = []
    monkeypatch.setattr(api.sys, "platform", "win32")
    discovery_calls = []

    def discover(**kwargs):
        discovery_calls.append(kwargs)
        assert kwargs == {
            "package_id": candidate.package_id,
            "version": candidate.version,
            "architecture": "x64",
            "scope": "user",
        }
        return SimpleNamespace(status="CONDITIONAL", candidate=candidate)

    monkeypatch.setattr(api._repository, "discover", discover)
    monkeypatch.setattr(api._stager, "stage", lambda *args, **kwargs: stage_calls.append(args))

    with pytest.raises(Exception) as error:
        api.create_software_install_proposal(
            api.SoftwareInstallProposalRequest(
                package_id=candidate.package_id,
                version=candidate.version,
            ),
            request=make_request(tmp_path),
        )

    assert getattr(error.value, "status_code", None) == 409
    assert discovery_calls == [{
        "package_id": candidate.package_id,
        "version": candidate.version,
        "architecture": "x64",
        "scope": "user",
    }]
    assert stage_calls == []


@pytest.mark.parametrize(
    "changes",
    [
        {"publisher_verification": "MISMATCH", "official_version": "26.2.4"},
        {"publisher_verification": "MISMATCH", "official_asset_sha256": "f" * 64},
    ],
)
def test_publisher_metadata_mismatch_does_not_block_install_proposal(monkeypatch, tmp_path, changes):
    candidate = make_candidate(**changes)
    staged_path = tmp_path / "publisher-independent-installer.exe"
    staged = StagedInstaller(
        package_id=candidate.package_id,
        version=candidate.version,
        architecture=candidate.architecture,
        file_path=str(staged_path),
        file_size=18,
        sha256=candidate.installer_sha256,
        authenticode_valid=True,
        signature_subject="CN=Different Signer, O=Different Organization",
        signature_sha256="d" * 64,
        official_release_url=None,
        staged_at=NOW.isoformat(),
    )
    evidence = make_evidence()
    stage_calls = []
    monkeypatch.setattr(api.sys, "platform", "win32")
    monkeypatch.setattr(api._repository, "discover", lambda **_kwargs: SimpleNamespace(status="CONDITIONAL", candidate=candidate))
    monkeypatch.setattr(api._stager, "stage", lambda *args, **kwargs: (stage_calls.append(args) or staged))
    monkeypatch.setattr(api.software_evidence_registry, "register_staged_candidate", lambda **_kwargs: evidence)

    response = api.create_software_install_proposal(
        api.SoftwareInstallProposalRequest(
            package_id=candidate.package_id,
            version=candidate.version,
        ),
        request=make_request(tmp_path),
    )
    assert response.package_id == candidate.package_id
    assert stage_calls


def test_proposal_endpoint_is_windows_only(monkeypatch, tmp_path):
    monkeypatch.setattr(api.sys, "platform", "linux")

    with pytest.raises(Exception) as error:
        api.create_software_install_proposal(
            api.SoftwareInstallProposalRequest(
                package_id="DBeaver.DBeaver.Community",
                version="26.2.5",
            ),
            request=make_request(tmp_path),
        )

    assert getattr(error.value, "status_code", None) == 503



def test_readiness_exposes_sha256_and_authenticode_integrity_policy(monkeypatch, tmp_path):
    monkeypatch.delenv("AI_AGENT_DBEAVER_SIGNER_SHA256", raising=False)
    monkeypatch.setattr(api.sys, "platform", "win32")
    request = make_request(tmp_path)
    ready = api.get_software_install_readiness(request)
    assert ready["notice"] == "RELEASE_AUTHORIZATION_CREATED_AFTER_EXACT_ACTION_TOTP"
    assert ready["real_install_enabled"] is True
    assert ready["real_install_release_package_id"] is None
    assert ready["real_install_release_version"] is None
    assert ready["real_install_release_expires_at"] is None
    assert ready["package_allowlist_enabled"] is False
    assert ready["installer_trust_mode"] == "WINGET_MANIFEST_SHA256_AND_AUTHENTICODE_SIGNATURE_INTEGRITY"
    assert "publisher" not in str(ready).casefold()
    assert ready["supported_package_ids"] == []
    assert "AI_AGENT_DBEAVER_SIGNER_SHA256" not in str(ready)
    assert "d" * 64 not in str(ready)


def test_readiness_disables_real_install_off_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(api.sys, "platform", "linux")
    ready = api.get_software_install_readiness(make_request(tmp_path))
    assert ready["platform_supported"] is False
    assert ready["real_install_enabled"] is False
    assert ready["notice"] == "RELEASE_AUTHORIZATION_CREATED_AFTER_EXACT_ACTION_TOTP"


def test_readiness_disables_real_install_in_test_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(api.sys, "platform", "win32")
    request = make_request(tmp_path)
    request.app.state.settings = SimpleNamespace(app_env="test")
    ready = api.get_software_install_readiness(request)
    assert ready["platform_supported"] is False
    assert ready["real_install_enabled"] is False


def test_readiness_disables_real_install_when_worker_is_not_running(monkeypatch, tmp_path):
    monkeypatch.setattr(api.sys, "platform", "win32")
    request = make_request(tmp_path)
    request.app.state.install_worker_thread = None
    ready = api.get_software_install_readiness(request)
    assert ready["platform_supported"] is False
    assert ready["real_install_enabled"] is False


def test_exe_without_manifest_silent_switch_is_rejected_before_staging(monkeypatch, tmp_path):
    candidate = make_candidate(installer_silent_switch=None)
    stage_calls = []
    monkeypatch.setattr(api.sys, "platform", "win32")
    discovery_calls = []

    def discover(**kwargs):
        discovery_calls.append(kwargs)
        assert kwargs == {
            "package_id": candidate.package_id,
            "version": candidate.version,
            "architecture": "x64",
            "scope": "user",
        }
        return SimpleNamespace(status="CONDITIONAL", candidate=candidate)

    monkeypatch.setattr(api._repository, "discover", discover)
    monkeypatch.setattr(api._stager, "stage", lambda *args, **kwargs: stage_calls.append(args))

    with pytest.raises(Exception) as error:
        api.create_software_install_proposal(
            api.SoftwareInstallProposalRequest(package_id=candidate.package_id, version=candidate.version),
            request=make_request(tmp_path),
        )

    assert getattr(error.value, "status_code", None) == 409
    assert stage_calls == []

def test_proposal_request_accepts_explicit_machine_scope():
    request = api.SoftwareInstallProposalRequest(
        package_id="DBeaver.DBeaver.Community",
        version="26.2.5",
        architecture="x64",
        scope="machine",
    )

    assert request.scope == "machine"

