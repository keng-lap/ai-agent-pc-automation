from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

try:
    import secretstorage
except ImportError:
    secretstorage = None

from agent_backend.platform_ports import CapabilityState, PortUnavailableError
from agent_backend.providers.linux_secret_service import LinuxSecretServiceProtector

POC_ENABLED = (
    sys.platform == "linux"
    and secretstorage is not None
    and os.environ.get("AWF_LINUX_SECRET_SERVICE_POC") == "1"
)
pytestmark = pytest.mark.skipif(
    not POC_ENABLED,
    reason="Run only in the isolated native Linux Secret Service POC workflow.",
)


def test_unprovisioned_key_fails_closed_and_reports_degraded():
    protector = LinuxSecretServiceProtector(key_slot="poc-unprovisioned")

    status = protector.capability_status()

    assert status.state == CapabilityState.DEGRADED
    assert status.reason is not None
    assert status.reason.code == "MASTER_KEY_NOT_PROVISIONED"
    with pytest.raises(PortUnavailableError):
        protector.protect(b"synthetic-secret", purpose="poc.test")


def test_initialize_is_explicit_idempotent_and_purpose_bound():
    protector = LinuxSecretServiceProtector(key_slot="poc-roundtrip")

    assert protector.initialize() is True
    assert protector.initialize() is False
    assert protector.capability_status().state == CapabilityState.AVAILABLE

    plaintext = b"synthetic-ci-secret-only"
    ciphertext = protector.protect(plaintext, purpose="test.authenticator.v1")

    assert ciphertext.startswith(b"AWFSS\x01")
    assert protector.unprotect(
        ciphertext, purpose="test.authenticator.v1"
    ) == plaintext
    with pytest.raises(PortUnavailableError, match="authentication"):
        protector.unprotect(ciphertext, purpose="test.other-purpose")


def test_modified_ciphertext_is_rejected():
    protector = LinuxSecretServiceProtector(key_slot="poc-tamper")
    protector.initialize()
    ciphertext = protector.protect(b"synthetic-payload", purpose="test.tamper")
    modified = ciphertext[:-1] + bytes([ciphertext[-1] ^ 1])

    with pytest.raises(PortUnavailableError, match="authentication"):
        protector.unprotect(modified, purpose="test.tamper")


def test_duplicate_master_key_records_fail_closed():
    protector = LinuxSecretServiceProtector(key_slot="poc-duplicate")
    protector.initialize()

    with protector._open_default_collection() as collection:
        collection.create_item(
            "Duplicate POC key record",
            protector._key_attributes,
            b"x" * 32,
            replace=False,
            content_type="application/octet-stream",
        )

    with pytest.raises(PortUnavailableError, match="Multiple"):
        protector.protect(b"synthetic-payload", purpose="test.duplicate")


def test_missing_secret_service_fails_closed(monkeypatch):
    protector = LinuxSecretServiceProtector(key_slot="poc-no-service")
    monkeypatch.setattr(
        secretstorage, "check_service_availability", lambda _connection: False
    )

    status = protector.capability_status()

    assert status.state == CapabilityState.UNAVAILABLE
    assert status.reason is not None
    assert status.reason.code == "SECRET_SERVICE_UNAVAILABLE"
    with pytest.raises(PortUnavailableError):
        protector.protect(b"synthetic-payload", purpose="test.no-service")


def test_locked_collection_is_reported_without_unlock_prompt(monkeypatch):
    protector = LinuxSecretServiceProtector(key_slot="poc-locked")
    monkeypatch.setattr(secretstorage.Collection, "is_locked", lambda _collection: True)

    status = protector.capability_status()

    assert status.state == CapabilityState.NEEDS_PERMISSION
    assert status.reason is not None
    assert status.reason.code == "COLLECTION_LOCKED"


def test_plain_dbus_session_is_rejected_before_secret_transfer(monkeypatch):
    protector = LinuxSecretServiceProtector(key_slot="poc-plain-session")
    monkeypatch.setattr(
        "secretstorage.util.open_session",
        lambda _connection: SimpleNamespace(encrypted=False),
    )

    status = protector.capability_status()

    assert status.state == CapabilityState.UNAVAILABLE
    assert status.reason is not None
    assert status.reason.code == "ENCRYPTED_SESSION_UNSUPPORTED"


def test_invalid_purpose_is_rejected_before_secret_service_access(monkeypatch):
    protector = LinuxSecretServiceProtector(key_slot="poc-invalid-purpose")

    def unexpected_collection():
        pytest.fail("Invalid purpose must be rejected before D-Bus access.")

    monkeypatch.setattr(protector, "_open_default_collection", unexpected_collection)

    with pytest.raises(PortUnavailableError, match="purpose"):
        protector.protect(b"synthetic-payload", purpose="   ")
