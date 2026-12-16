"""Linux Secret Service-backed purpose-aware secret protection POC.

This adapter is intentionally not wired into production composition. Provisioning
is explicit; protect/unprotect never create, rotate, unlock, or migrate keys.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_backend.platform_ports import (
    CapabilityReason,
    CapabilityState,
    CapabilityStatus,
    PortUnavailableError,
)

_PROVIDER = "freedesktop-secret-service"
_KEY_BYTES = 32
_NONCE_BYTES = 12
_TAG_BYTES = 16
_ENVELOPE_MAGIC = b"AWFSS\x01"
_AAD_PREFIX = b"com.keng-lap.ai-agent-pc-automation\x00linux-secret-service\x00v1\x00"
_DEFAULT_KEY_SLOT = "default"


class _ProviderFailure(PortUnavailableError):
    def __init__(
        self,
        code: str,
        state: CapabilityState,
        message: str,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.state = state
        self.message = message


class LinuxSecretServiceProtector:
    """Purpose-bound AES-GCM protection using a key held in Secret Service.

    The default collection must already exist and be unlocked. No unlock prompt,
    collection creation, plaintext fallback, or implicit key provisioning occurs.
    initialize() is an explicit setup-only operation for this POC.
    """

    def __init__(self, *, key_slot: str = _DEFAULT_KEY_SLOT) -> None:
        if not isinstance(key_slot, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9._-]{0,63}", key_slot
        ):
            raise ValueError("Invalid internal Linux secret key slot.")
        self._key_slot = key_slot

    @property
    def _key_attributes(self) -> dict[str, str]:
        return {
            "application": "ai-agent-pc-automation",
            "record": "secret-protector-master-key",
            "version": "1",
            "key_slot": self._key_slot,
        }

    @contextmanager
    def _open_default_collection(self) -> Iterator[Any]:
        """Open only the existing default collection with encrypted D-Bus session."""
        connection = None
        try:
            import secretstorage
            from jeepney import DBusErrorResponse
            from secretstorage.exceptions import SecretStorageException
            from secretstorage.util import open_session

            connection = secretstorage.dbus_init()
            if not secretstorage.check_service_availability(connection):
                raise _ProviderFailure(
                    "SECRET_SERVICE_UNAVAILABLE",
                    CapabilityState.UNAVAILABLE,
                    "Linux Secret Service is unavailable.",
                )

            raw_collection = secretstorage.get_collection_by_alias(
                connection, "default"
            )
            session = open_session(connection)
            if not session.encrypted:
                raise _ProviderFailure(
                    "ENCRYPTED_SESSION_UNSUPPORTED",
                    CapabilityState.UNAVAILABLE,
                    "Secret Service does not support an encrypted session.",
                )

            collection = secretstorage.Collection(
                connection,
                raw_collection.collection_path,
                session=session,
            )
            if collection.is_locked():
                raise _ProviderFailure(
                    "COLLECTION_LOCKED",
                    CapabilityState.NEEDS_PERMISSION,
                    "The default Secret Service collection is locked.",
                )
            yield collection
        except _ProviderFailure:
            raise
        except ImportError:
            raise _ProviderFailure(
                "SECRET_STORAGE_LIBRARY_MISSING",
                CapabilityState.UNAVAILABLE,
                "The Linux Secret Service client library is unavailable.",
            ) from None
        except (DBusErrorResponse, SecretStorageException, OSError, RuntimeError):
            raise _ProviderFailure(
                "SECRET_SERVICE_OPERATION_FAILED",
                CapabilityState.UNAVAILABLE,
                "Linux Secret Service operation failed.",
            ) from None
        finally:
            if connection is not None:
                connection.close()

    def _read_master_key(self, collection: Any) -> bytes:
        items = list(collection.search_items(self._key_attributes))
        if not items:
            raise _ProviderFailure(
                "MASTER_KEY_NOT_PROVISIONED",
                CapabilityState.DEGRADED,
                "The Linux secret-protection key has not been provisioned.",
            )
        if len(items) != 1:
            raise _ProviderFailure(
                "MASTER_KEY_AMBIGUOUS",
                CapabilityState.UNAVAILABLE,
                "Multiple Linux secret-protection keys match this application slot.",
            )

        item = items[0]
        if item.is_locked():
            raise _ProviderFailure(
                "MASTER_KEY_LOCKED",
                CapabilityState.NEEDS_PERMISSION,
                "The Linux secret-protection key is locked.",
            )
        key = item.get_secret()
        if not isinstance(key, bytes) or len(key) != _KEY_BYTES:
            raise _ProviderFailure(
                "MASTER_KEY_INVALID",
                CapabilityState.UNAVAILABLE,
                "The Linux secret-protection key is invalid.",
            )
        return key

    def capability_status(self) -> CapabilityStatus:
        """Read-only readiness observation; never provisions or unlocks anything."""
        try:
            with self._open_default_collection() as collection:
                items = list(collection.search_items(self._key_attributes))
                if len(items) > 1:
                    raise _ProviderFailure(
                        "MASTER_KEY_AMBIGUOUS",
                        CapabilityState.UNAVAILABLE,
                        "Multiple Linux secret-protection keys match this application slot.",
                    )
                if not items:
                    raise _ProviderFailure(
                        "MASTER_KEY_NOT_PROVISIONED",
                        CapabilityState.DEGRADED,
                        "The Linux secret-protection key has not been provisioned.",
                    )
                if items[0].is_locked():
                    raise _ProviderFailure(
                        "MASTER_KEY_LOCKED",
                        CapabilityState.NEEDS_PERMISSION,
                        "The Linux secret-protection key is locked.",
                    )
            return CapabilityStatus(
                state=CapabilityState.AVAILABLE,
                provider=_PROVIDER,
            )
        except _ProviderFailure as exc:
            return CapabilityStatus(
                state=exc.state,
                reason=CapabilityReason(code=exc.code, message=exc.message),
                provider=_PROVIDER,
            )

    def initialize(self) -> bool:
        """Provision the POC master key once during explicit foreground setup.

        Returns True when a new key is created and False when the existing key
        is already valid. Duplicate records are rejected; this method never
        replaces or deletes an existing key.
        """
        with self._open_default_collection() as collection:
            items = list(collection.search_items(self._key_attributes))
            if len(items) > 1:
                raise _ProviderFailure(
                    "MASTER_KEY_AMBIGUOUS",
                    CapabilityState.UNAVAILABLE,
                    "Multiple Linux secret-protection keys match this application slot.",
                )
            if items:
                self._read_master_key(collection)
                return False

            key = secrets.token_bytes(_KEY_BYTES)
            collection.create_item(
                "AI Agent PC Automation secret-protection key v1",
                self._key_attributes,
                key,
                replace=False,
                content_type="application/octet-stream",
            )
            self._read_master_key(collection)
            return True

    @staticmethod
    def _purpose_aad(purpose: str) -> bytes:
        if not isinstance(purpose, str) or not purpose.strip():
            raise PortUnavailableError("A non-empty secret purpose is required.")
        try:
            encoded = purpose.encode("utf-8", errors="strict")
        except UnicodeError:
            raise PortUnavailableError("The secret purpose is invalid.") from None
        if len(encoded) > 128:
            raise PortUnavailableError("The secret purpose is too long.")
        return _AAD_PREFIX + encoded

    def protect(self, plaintext: bytes, *, purpose: str) -> bytes:
        if not isinstance(plaintext, bytes):
            raise PortUnavailableError("Secret payload must be bytes.")
        aad = self._purpose_aad(purpose)
        with self._open_default_collection() as collection:
            key = self._read_master_key(collection)

        nonce = secrets.token_bytes(_NONCE_BYTES)
        try:
            encrypted = AESGCM(key).encrypt(nonce, plaintext, aad)
        except (OverflowError, TypeError, ValueError):
            raise PortUnavailableError("Secret protection failed.") from None
        return _ENVELOPE_MAGIC + nonce + encrypted

    def unprotect(self, ciphertext: bytes, *, purpose: str) -> bytes:
        if not isinstance(ciphertext, bytes):
            raise PortUnavailableError("Protected secret must be bytes.")
        minimum_size = len(_ENVELOPE_MAGIC) + _NONCE_BYTES + _TAG_BYTES
        if not ciphertext.startswith(_ENVELOPE_MAGIC) or len(ciphertext) < minimum_size:
            raise PortUnavailableError("Protected secret envelope is invalid.")

        aad = self._purpose_aad(purpose)
        nonce_start = len(_ENVELOPE_MAGIC)
        nonce_end = nonce_start + _NONCE_BYTES
        nonce = ciphertext[nonce_start:nonce_end]
        encrypted = ciphertext[nonce_end:]

        with self._open_default_collection() as collection:
            key = self._read_master_key(collection)

        try:
            return AESGCM(key).decrypt(nonce, encrypted, aad)
        except InvalidTag:
            raise PortUnavailableError(
                "Protected secret authentication failed."
            ) from None
        except (OverflowError, TypeError, ValueError):
            raise PortUnavailableError("Secret unprotection failed.") from None
