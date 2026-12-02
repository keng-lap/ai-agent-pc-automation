"""Tests for backend-only verified software evidence registry."""

from datetime import UTC, datetime, timedelta

import pytest

from agent_backend.software_approval import VerifiedPackageEvidence
from agent_backend.software_discovery import InstallerCandidate
from agent_backend.software_evidence import (
    EvidenceNotFound,
    EvidenceRejected,
    SoftwareEvidenceRegistry,
)
from agent_backend.software_staging import StagedInstaller

NOW = datetime(2026, 11, 12, tzinfo=UTC)
PLAN_DIGEST = "d" * 64


def make_registry(*, clock=lambda: NOW) -> SoftwareEvidenceRegistry:
    return SoftwareEvidenceRegistry(clock=clock)


def candidate() -> InstallerCandidate:
    return InstallerCandidate(
        package_id="Acme.Editor",
        package_name="Acme Editor",
        publisher="Acme Inc",
        version="26.2.4",
        architecture="x64",
        scope="user",
        installer_type="exe",
        installer_silent_switch="/S",
        installer_url="https://github.com/acme/editor/releases/download/26.2.4/acme-editor-26.2.4-windows-x86_64.exe",
        installer_domain="github.com",
        installer_sha256="a" * 64,
        manifest_sha256="b" * 64,
        repository_commit="c" * 40,
        manifest_source_url="https://github.com/microsoft/winget-pkgs/tree/c",
        checked_at=NOW.isoformat(),
        publisher_verification="VERIFIED",
        official_version="26.2.4",
        official_release_url="https://github.com/acme/editor/releases/tag/26.2.4",
        official_asset_sha256="a" * 64,
        official_asset_id=12345,
        limitations=("installer_authenticode_signature_not_yet_verified",),
    )


def staged(**overrides) -> StagedInstaller:
    values = {
        "package_id": "Acme.Editor",
        "version": "26.2.4",
        "architecture": "x64",
        "file_path": "C:/staging/installer.exe",
        "file_size": 1234,
        "sha256": "a" * 64,
        "authenticode_valid": True,
        "signature_subject": "CN=Acme Editor, O=Acme Inc",
        "signature_sha256": "d" * 64,
        "official_release_url": "https://github.com/acme/editor/releases/tag/26.2.4",
        "staged_at": NOW.isoformat(),
    }
    values.update(overrides)
    return StagedInstaller(**values)



def test_verified_evidence_rejects_whitespace_only_silent_switch():
    registry = make_registry(clock=lambda: NOW)
    evidence = registry.register_staged_candidate(candidate=candidate(), staged=staged())
    payload = evidence.model_dump()
    payload["installer_silent_switch"] = " "
    with pytest.raises(ValueError, match="must not be blank"):
        VerifiedPackageEvidence.model_validate(payload)


def test_registry_mints_evidence_only_from_exact_candidate_and_signer_proof():
    registry = make_registry(clock=lambda: NOW)
    evidence = registry.register_staged_candidate(
        candidate=candidate(),
        staged=staged(),
    )

    assert evidence.package_id == "Acme.Editor"
    assert evidence.version == "26.2.4"
    assert evidence.installer_sha256 == "a" * 64
    assert evidence.signer_subject == "CN=Acme Editor, O=Acme Inc"
    assert evidence.signer_certificate_sha256 == "d" * 64
    assert registry.get(evidence.evidence_id) == evidence

    binding = registry.bind_to_plan(
        evidence_id=evidence.evidence_id,
        plan_digest=PLAN_DIGEST,
    )
    assert binding.plan_digest == PLAN_DIGEST
    assert binding.evidence == evidence
    assert len(binding.approval_digest) == 64


@pytest.mark.parametrize(
    "candidate_overrides,staged_overrides",
    [
        ({"publisher_verification": "MISMATCH"}, {}),
        ({"official_version": "26.2.3"}, {}),
        ({"installer_sha256": "e" * 64}, {}),
        ({}, {"package_id": "Other.Package"}),
        ({}, {"version": "26.2.3"}),
        ({}, {"architecture": "arm64"}),
        ({}, {"sha256": "e" * 64}),
        ({}, {"official_release_url": "https://evil.example/release"}),
    ],
)
def test_registry_rejects_mismatched_or_incomplete_proof(candidate_overrides, staged_overrides):
    registry = make_registry(clock=lambda: NOW)
    with pytest.raises(EvidenceRejected):
        registry.register_staged_candidate(
            candidate=candidate().model_copy(update=candidate_overrides),
            staged=staged(**staged_overrides),
        )


def test_registry_rejects_stale_or_future_staging_proof():
    registry = make_registry(clock=lambda: NOW)
    stale = staged(staged_at=(NOW - timedelta(minutes=16)).isoformat())
    future = staged(staged_at=(NOW + timedelta(seconds=1)).isoformat())

    with pytest.raises(EvidenceRejected, match="not current"):
        registry.register_staged_candidate(candidate=candidate(), staged=stale)
    with pytest.raises(EvidenceRejected, match="not current"):
        registry.register_staged_candidate(candidate=candidate(), staged=future)


def test_evidence_expires_and_is_removed_from_registry():
    registry = make_registry(clock=lambda: NOW)
    evidence = registry.register_staged_candidate(candidate=candidate(), staged=staged())
    later = make_registry(clock=lambda: NOW + timedelta(minutes=16))
    later._entries[evidence.evidence_id] = evidence

    with pytest.raises(EvidenceNotFound):
        later.get(evidence.evidence_id)


def test_binding_is_digest_specific_and_revocable():
    registry = make_registry(clock=lambda: NOW)
    evidence = registry.register_staged_candidate(candidate=candidate(), staged=staged())
    first = registry.bind_to_plan(evidence_id=evidence.evidence_id, plan_digest=PLAN_DIGEST)
    second = registry.bind_to_plan(evidence_id=evidence.evidence_id, plan_digest="e" * 64)

    assert first.approval_digest != second.approval_digest
    registry.revoke(evidence.evidence_id)
    with pytest.raises(EvidenceNotFound):
        registry.get(evidence.evidence_id)


def test_registry_requires_manifest_publisher_to_match_signer_organization():
    registry = SoftwareEvidenceRegistry(clock=lambda: NOW)
    with pytest.raises(EvidenceRejected) as error:
        registry.register_staged_candidate(
            candidate=candidate(),
            staged=staged(signature_subject="CN=Acme Inc, O=Unrelated Publisher"),
        )
    assert error.value.failure_code == "publisher_identity_mismatch"


def test_registry_accepts_formatting_and_legal_suffix_variant_when_certificate_matches():
    registry = make_registry(clock=lambda: NOW)
    candidate_with_legal_name = candidate().model_copy(update={"publisher": "Acme Incorporated"})
    evidence = registry.register_staged_candidate(
        candidate=candidate_with_legal_name,
        staged=staged(signature_subject="CN=Acme Editor, O=ACME\\, Inc."),
    )
    assert evidence.publisher == "Acme Incorporated"


def test_registry_accepts_acme_without_official_release_metadata_when_manifest_hash_matches():
    registry = make_registry(clock=lambda: NOW)
    generic_manifest_candidate = candidate().model_copy(update={
        "publisher_verification": "NOT_CHECKED",
        "publisher_check_reason_code": "publisher_url_unsupported",
        "official_version": None,
        "official_release_url": None,
        "official_asset_sha256": None,
        "official_asset_id": None,
    })
    manifest_staged = staged(official_release_url=None)
    evidence = registry.register_staged_candidate(
        candidate=generic_manifest_candidate,
        staged=manifest_staged,
    )
    assert evidence.package_id == "Acme.Editor"
    assert evidence.official_release_url is None


def test_figma_candidate_uses_authenticode_identity_when_release_api_is_not_applicable():
    registry = make_registry(clock=lambda: NOW)
    figma_candidate = candidate().model_copy(update={
        "package_id": "Figma.Figma",
        "package_name": "Figma",
        "publisher": "Figma, Inc.",
        "publisher_url": "https://www.figma.com/",
        "publisher_verification": "NOT_CHECKED",
        "publisher_check_reason_code": "publisher_url_unsupported",
        "official_version": None,
        "official_release_url": None,
        "official_asset_sha256": None,
        "official_asset_id": None,
        "installer_url": "https://desktop.figma.com/win/build/Figma-126.12.8.exe",
        "installer_domain": "desktop.figma.com",
    })
    figma_staged = staged(
        package_id="Figma.Figma",
        signature_subject=r"CN=Figma, O=Figma\, Inc.",
        official_release_url=None,
    )

    evidence = registry.register_staged_candidate(
        candidate=figma_candidate,
        staged=figma_staged,
    )

    assert evidence.package_id == "Figma.Figma"
    assert evidence.publisher == "Figma, Inc."
    assert evidence.signer_subject == figma_staged.signature_subject
    assert evidence.signer_certificate_sha256 == figma_staged.signature_sha256



def test_registry_rejects_unrelated_signer_when_official_release_api_is_not_applicable():
    registry = SoftwareEvidenceRegistry(clock=lambda: NOW)
    generic_candidate = candidate().model_copy(update={
        "package_id": "Acme.Editor",
        "package_name": "Acme Editor",
        "publisher": "Acme Inc",
        "publisher_verification": "NOT_CHECKED",
        "publisher_check_reason_code": "publisher_url_unsupported",
        "official_version": None,
        "official_release_url": None,
        "official_asset_sha256": None,
        "official_asset_id": None,
        "installer_url": "https://downloads.acme.example/editor.exe",
        "installer_domain": "downloads.acme.example",
    })
    generic_staged = staged(
        package_id="Acme.Editor",
        signature_subject="CN=Unrelated Signer, O=Unrelated Signer",
        official_release_url=None,
    )
    with pytest.raises(EvidenceRejected, match="signer identity"):
        registry.register_staged_candidate(candidate=generic_candidate, staged=generic_staged)


def test_registry_rejects_conflicting_organization_even_when_common_name_matches():
    registry = SoftwareEvidenceRegistry(clock=lambda: NOW)
    generic_candidate = candidate().model_copy(update={
        "package_id": "Acme.Editor",
        "publisher": "Acme Inc",
        "publisher_verification": "NOT_CHECKED",
        "publisher_check_reason_code": "publisher_url_unsupported",
        "official_version": None,
        "official_release_url": None,
        "official_asset_sha256": None,
        "official_asset_id": None,
    })
    with pytest.raises(EvidenceRejected, match="signer identity"):
        registry.register_staged_candidate(
            candidate=generic_candidate,
            staged=staged(
            package_id="Acme.Editor",
            signature_subject="CN=Acme Inc, O=Evil Corp",
            official_release_url=None,
            ),
        )



