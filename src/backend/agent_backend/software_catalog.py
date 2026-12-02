"""Search Microsoft's signed WinGet source2 index without invoking winget.exe."""

from __future__ import annotations

import ctypes
import hashlib
import io
import os
import re
import sqlite3
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import requests
import yaml
from pydantic import BaseModel, ConfigDict
from yaml.tokens import AliasToken, AnchorToken

WINGET_SOURCE2_URL = "https://cdn.winget.microsoft.com/cache/source2.msix"
EXPECTED_PACKAGE_NAME = "Microsoft.Winget.Source"
EXPECTED_PUBLISHER = (
    "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, "
    "S=Washington, C=US"
)
MAX_MSIX_BYTES = 250 * 1024 * 1024
MAX_INDEX_DB_BYTES = 512 * 1024 * 1024
MAX_APPX_MANIFEST_BYTES = 1_000_000
MAX_SEARCH_RESULTS = 20
MAX_CATALOG_MANIFEST_BYTES = 5 * 1024 * 1024
MAX_VERSION_DATA_BYTES = 2 * 1024 * 1024
CACHE_TTL_SECONDS = 3600
USER_AGENT = "ai-agent-pc-automation-catalog/1.0"
QUERY_PATTERN = re.compile(r"^[^\x00-\x1f\x7f]{2,128}$")


def _matches_expected_publisher_subject(subject: str) -> bool:
    """Require every pinned X.500 publisher attribute; reject conflicting duplicates."""
    if not isinstance(subject, str) or not subject.strip():
        return False
    expected = {}
    for component in EXPECTED_PUBLISHER.split(","):
        if "=" not in component:
            return False
        key, value = component.split("=", 1)
        expected[key.strip().casefold()] = value.strip().casefold()

    observed: dict[str, str] = {}
    for component in subject.split(","):
        if "=" not in component:
            return False
        key, value = component.split("=", 1)
        key = key.strip().casefold()
        value = value.strip().casefold()
        if not key or not value:
            return False
        if key in observed and observed[key] != value:
            return False
        observed[key] = value
    return all(observed.get(key) == value for key, value in expected.items())


class CatalogUnavailable(RuntimeError):
    """The signed Microsoft catalog could not be loaded or trusted."""

    def __init__(
        self,
        message: str,
        *,
        upstream_status: int | None = None,
        failure_code: str = "catalog_unavailable",
    ) -> None:
        super().__init__(message)
        self.upstream_status = upstream_status
        self.failure_code = failure_code


class CatalogCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    package_id: str
    name: str
    moniker: str | None
    latest_version: str


class CatalogSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    status: str = "CATALOG_MATCHES"
    source: str = "microsoft-winget-source2"
    source_version: str
    source_sha256: str
    checked_at: str
    candidates: tuple[CatalogCandidate, ...]


class WindowsMsixSignatureVerifier:
    """Use WinVerifyTrust and extract the verified primary signer identity."""

    def verify(self, package_path: Path) -> bool:
        trusted, _subject, _thumbprint, _hresult = self._verify_and_read_signer(
            package_path,
            include_identity=False,
        )
        return trusted

    def verify_and_get_signer_subject(self, package_path: Path) -> str | None:
        """Return the primary signer subject after successful WinVerifyTrust."""
        trusted, subject, _thumbprint = self.verify_and_get_signer_identity(package_path)
        return subject if trusted else None

    def verify_and_get_signer_identity(
        self,
        package_path: Path,
    ) -> tuple[bool, str | None, str | None]:
        """Return signer subject and SHA-256 of the signer certificate DER."""
        trusted, subject, thumbprint, _hresult = self.verify_with_diagnostics(package_path)
        return trusted, subject, thumbprint

    def verify_with_diagnostics(
        self,
        package_path: Path,
    ) -> tuple[bool, str | None, str | None, str | None]:
        """Return trust result, signer identity, and a safe WinVerifyTrust HRESULT."""
        return self._verify_and_read_signer(package_path, include_identity=True)

    @staticmethod
    def _verify_and_read_signer(
        package_path: Path,
        *,
        include_identity: bool,
    ) -> tuple[bool, str | None, str | None, str | None]:
        if os.name != "nt" or not package_path.is_file():
            return False, None, None, None

        class _Guid(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class _WinTrustFileInfo(ctypes.Structure):
            _fields_ = [
                ("cbStruct", ctypes.c_uint32),
                ("pcwszFilePath", ctypes.c_wchar_p),
                ("hFile", ctypes.c_void_p),
                ("pgKnownSubject", ctypes.POINTER(_Guid)),
            ]

        class _WinTrustData(ctypes.Structure):
            _fields_ = [
                ("cbStruct", ctypes.c_uint32),
                ("pPolicyCallbackData", ctypes.c_void_p),
                ("pSIPClientData", ctypes.c_void_p),
                ("dwUIChoice", ctypes.c_uint32),
                ("fdwRevocationChecks", ctypes.c_uint32),
                ("dwUnionChoice", ctypes.c_uint32),
                ("pFile", ctypes.POINTER(_WinTrustFileInfo)),
                ("dwStateAction", ctypes.c_uint32),
                ("hWVTStateData", ctypes.c_void_p),
                ("pwszURLReference", ctypes.c_wchar_p),
                ("dwProvFlags", ctypes.c_uint32),
                ("dwUIContext", ctypes.c_uint32),
                ("pSignatureSettings", ctypes.c_void_p),
            ]

        class _CryptProviderCertPrefix(ctypes.Structure):
            _fields_ = [
                ("cbStruct", ctypes.c_uint32),
                ("pCert", ctypes.c_void_p),
            ]

        class _CertContext(ctypes.Structure):
            _fields_ = [
                ("dwCertEncodingType", ctypes.c_uint32),
                ("pbCertEncoded", ctypes.POINTER(ctypes.c_ubyte)),
                ("cbCertEncoded", ctypes.c_uint32),
                ("pCertInfo", ctypes.c_void_p),
                ("hCertStore", ctypes.c_void_p),
            ]

        action = _Guid.from_buffer_copy(
            uuid.UUID("00AAC56B-CD44-11D0-8CC2-00C04FC295EE").bytes_le
        )
        file_info = _WinTrustFileInfo()
        file_info.cbStruct = ctypes.sizeof(_WinTrustFileInfo)
        file_info.pcwszFilePath = str(package_path)

        trust_data = _WinTrustData()
        trust_data.cbStruct = ctypes.sizeof(_WinTrustData)
        trust_data.dwUIChoice = 2  # WTD_UI_NONE
        trust_data.fdwRevocationChecks = 0  # WTD_REVOKE_NONE; chain checking is explicit below
        trust_data.dwUnionChoice = 1  # WTD_CHOICE_FILE
        trust_data.dwStateAction = 1  # WTD_STATEACTION_VERIFY
        # Allow Windows to retrieve missing intermediate certificates through
        # their AIA URLs while still checking the chain for revocation. A
        # cache-only chain build incorrectly rejects valid signers when an
        # intermediate certificate is not already present on this machine.
        trust_data.dwProvFlags = 0x80  # WTD_REVOCATION_CHECK_CHAIN_EXCLUDE_ROOT
        trust_data.pFile = ctypes.pointer(file_info)

        wintrust = None
        try:
            wintrust = ctypes.WinDLL("wintrust", use_last_error=True)
            verify = wintrust.WinVerifyTrust
            verify.restype = ctypes.c_long
            verify.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_Guid),
                ctypes.POINTER(_WinTrustData),
            ]
            trust_status = int(verify(
                ctypes.c_void_p(-1),
                ctypes.byref(action),
                ctypes.byref(trust_data),
            ))
            trusted = trust_status == 0
            hresult = None if trusted else f"0x{trust_status & 0xFFFFFFFF:08X}"
            if not trusted or not include_identity:
                return trusted, None, None, hresult

            get_provider_data = wintrust.WTHelperProvDataFromStateData
            get_provider_data.restype = ctypes.c_void_p
            get_provider_data.argtypes = [ctypes.c_void_p]
            provider_data = get_provider_data(trust_data.hWVTStateData)
            if not provider_data:
                return False, None, None, hresult

            get_signer = wintrust.WTHelperGetProvSignerFromChain
            get_signer.restype = ctypes.c_void_p
            get_signer.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_int,
                ctypes.c_uint32,
            ]
            signer = get_signer(provider_data, 0, 0, 0)
            if not signer:
                return False, None, None, hresult

            get_provider_cert = wintrust.WTHelperGetProvCertFromChain
            get_provider_cert.restype = ctypes.c_void_p
            get_provider_cert.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            provider_cert = get_provider_cert(signer, 0)
            if not provider_cert:
                return False, None, None, hresult

            cert_context_pointer = ctypes.cast(
                provider_cert,
                ctypes.POINTER(_CryptProviderCertPrefix),
            ).contents.pCert
            if not cert_context_pointer:
                return False, None, None, hresult
            cert = ctypes.cast(
                cert_context_pointer,
                ctypes.POINTER(_CertContext),
            ).contents
            if (
                not cert.pbCertEncoded
                or cert.cbCertEncoded < 1
                or cert.cbCertEncoded > 1_000_000
            ):
                return False, None, None, hresult
            certificate_der = ctypes.string_at(cert.pbCertEncoded, cert.cbCertEncoded)
            thumbprint = hashlib.sha256(certificate_der).hexdigest()

            crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
            get_name = crypt32.CertGetNameStringW
            get_name.restype = ctypes.c_uint32
            get_name.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_wchar_p,
                ctypes.c_uint32,
            ]
            x500_name_format = ctypes.c_uint32(3)  # CERT_X500_NAME_STR
            required = get_name(
                cert_context_pointer,
                2,
                0,
                ctypes.byref(x500_name_format),
                None,
                0,
            )  # CERT_NAME_RDN_TYPE
            if required < 2 or required > 1024:
                return False, None, None, hresult
            buffer = ctypes.create_unicode_buffer(required)
            written = get_name(
                cert_context_pointer,
                2,
                0,
                ctypes.byref(x500_name_format),
                buffer,
                required,
            )
            if written != required:
                return False, None, None, hresult
            subject = buffer.value.strip()
            if not subject or len(subject) > 1000 or len(thumbprint) != 64:
                return False, None, None, hresult
            return True, subject, thumbprint, None
        except (AttributeError, OSError, TypeError, ValueError):
            return False, None, None, "WINVERIFYTRUST_CALL_FAILED"
        finally:
            if wintrust is not None:
                trust_data.dwStateAction = 2  # WTD_STATEACTION_CLOSE
                try:
                    wintrust.WinVerifyTrust(
                        ctypes.c_void_p(-1),
                        ctypes.byref(action),
                        ctypes.byref(trust_data),
                    )
                except (AttributeError, OSError, TypeError, ValueError):
                    pass


class MicrosoftWinGetCatalogIndex:
    """Download, verify and search Microsoft's source2.msix SQLite catalog."""

    def __init__(
        self,
        *,
        http_get=None,
        signature_verifier=None,
        monotonic_clock=None,
        utc_clock=None,
    ) -> None:
        self._http_get = http_get or requests.get
        self._signature_verifier = signature_verifier or WindowsMsixSignatureVerifier()
        self._monotonic = monotonic_clock or time.monotonic
        self._utc_clock = utc_clock or _utc_now_iso
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._expires_at = 0.0
        self._source_version = ""
        self._source_sha256 = ""
        self._checked_at = ""
        self._source_signer_subject: str | None = None
        self._source_signer_sha256: str | None = None

    @property
    def source_signer_subject(self) -> str | None:
        """Signer subject extracted from the verified source package, when available."""
        return self._source_signer_subject

    @property
    def source_signer_sha256(self) -> str | None:
        """SHA-256 fingerprint of the verified source package signer certificate."""
        return self._source_signer_sha256

    def search(self, query: str, *, limit: int = 10) -> CatalogSearchResponse:
        normalized = _validate_query(query)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise ValueError("limit must be between 1 and 20")

        with self._lock:
            if self._connection is None or self._monotonic() >= self._expires_at:
                self._refresh()

            assert self._connection is not None
            # Match every meaningful query token against the catalog's name,
            # package ID, or moniker. This supports natural-language product names
            # such as a product display name while keeping package identity catalog-owned.
            search_terms = tuple(
                dict.fromkeys(re.findall(r"[^\W_]+", normalized.casefold()))
            ) or (normalized.casefold(),)
            term_predicate = " AND ".join(
                "("
                "instr(lower(name), ?) > 0 "
                "OR instr(lower(id), ?) > 0 "
                "OR instr(lower(COALESCE(moniker, '')), ?) > 0"
                ")"
                for _term in search_terms
            )
            search_parameters = tuple(
                value
                for term in search_terms
                for value in (term, term, term)
            )
            rows = self._connection.execute(
                f"""
                SELECT id, name, moniker, latest_version
                FROM packages
                WHERE {term_predicate}
                ORDER BY
                    CASE
                        WHEN lower(name) = lower(?) OR lower(id) = lower(?) THEN 0
                        WHEN substr(lower(name), 1, length(?)) = lower(?) THEN 1
                        ELSE 2
                    END,
                    name COLLATE NOCASE,
                    id COLLATE NOCASE
                LIMIT ?
                """,
                (*search_parameters, normalized, normalized, normalized, normalized, limit),
            ).fetchall()

            candidates = tuple(
                CatalogCandidate(
                    package_id=row[0],
                    name=row[1],
                    moniker=row[2],
                    latest_version=row[3],
                )
                for row in rows
                if isinstance(row[0], str)
                and isinstance(row[1], str)
                and (row[2] is None or isinstance(row[2], str))
                and isinstance(row[3], str)
            )
            return CatalogSearchResponse(
                source_version=self._source_version,
                source_sha256=self._source_sha256,
                checked_at=self._checked_at,
                candidates=candidates,
            )

    def find_by_id(self, package_id: str) -> CatalogCandidate | None:
        """Return one exact package ID and its signed-catalog version hint."""
        normalized = _validate_query(package_id)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,159}", normalized):
            raise ValueError("package identifier is invalid")
        with self._lock:
            if self._connection is None or self._monotonic() >= self._expires_at:
                self._refresh()
            assert self._connection is not None
            rows = self._connection.execute(
                """
                SELECT id, name, moniker, latest_version
                FROM packages
                WHERE lower(id) = lower(?)
                LIMIT 2
                """,
                (normalized,),
            ).fetchall()
            if not rows:
                return None
            if len(rows) != 1:
                raise CatalogUnavailable("Microsoft catalog contained ambiguous package IDs")
            row = rows[0]
            if (
                not isinstance(row[0], str)
                or not isinstance(row[1], str)
                or (row[2] is not None and not isinstance(row[2], str))
                or not isinstance(row[3], str)
            ):
                raise CatalogUnavailable("Microsoft catalog package record was invalid")
            return CatalogCandidate(
                package_id=row[0],
                name=row[1],
                moniker=row[2],
                latest_version=row[3],
            )

    def get_manifest_document(self, package_id: str, version: str) -> tuple[str, dict]:
        """Fetch a signed-catalog-pinned merged manifest from Microsoft's CDN."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,159}", package_id):
            raise ValueError("package identifier is invalid")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,79}", version):
            raise ValueError("package version is invalid")
        with self._lock:
            if self._connection is None or self._monotonic() >= self._expires_at:
                self._refresh()
            assert self._connection is not None
            try:
                row = self._connection.execute(
                    "SELECT id, hash FROM packages WHERE lower(id) = lower(?) LIMIT 2",
                    (package_id,),
                ).fetchall()
            except sqlite3.Error:
                raise CatalogUnavailable("Microsoft catalog manifest metadata was unavailable") from None
            if len(row) != 1 or not isinstance(row[0][0], str) or not isinstance(row[0][1], bytes):
                raise CatalogUnavailable("Microsoft catalog manifest metadata was invalid")
            canonical_id, version_data_hash = row[0]
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,159}", canonical_id)
            or ".." in canonical_id
        ):
            raise CatalogUnavailable("Microsoft catalog package identifier was invalid")
        if len(version_data_hash) != 32:
            raise CatalogUnavailable("Microsoft catalog version-data hash was invalid")

        version_data_path = (
            f"packages/{canonical_id}/{version_data_hash.hex()[:8]}/versionData.mszyml"
        )
        version_data_url = f"{WINGET_SOURCE2_URL.rsplit('/', 1)[0]}/{version_data_path}"
        compressed = self._read_cdn_file(version_data_url, MAX_VERSION_DATA_BYTES)
        if not hashlib.sha256(compressed).digest() == version_data_hash:
            raise CatalogUnavailable("Microsoft catalog version data failed its signed-index hash check")
        version_data = self._load_safe_yaml_mapping(
            self._decompress_mszip(compressed),
            "Microsoft catalog version data could not be parsed safely",
        )
        entries = version_data.get("vD")
        selected = next(
            (entry for entry in entries or [] if isinstance(entry, dict) and entry.get("v") == version),
            None,
        )
        relative_path = selected.get("rP") if selected else None
        manifest_hash = selected.get("s256H") if selected else None
        if (
            not isinstance(relative_path, str)
            or not re.fullmatch(r"manifests/[A-Za-z]/(?:[A-Za-z0-9._+!'-]+/){1,8}[A-Za-z0-9._+!'-]+/[A-Za-z0-9._+!'-]+/[0-9a-fA-F]{4}", relative_path)
            or any(segment in {"", ".", ".."} for segment in relative_path.split("/"))
            or not isinstance(manifest_hash, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", manifest_hash)
        ):
            raise CatalogUnavailable("Microsoft catalog did not provide a safe manifest reference")
        manifest_url = f"{WINGET_SOURCE2_URL.rsplit('/', 1)[0]}/{relative_path}"
        manifest_bytes = self._read_cdn_file(manifest_url, MAX_CATALOG_MANIFEST_BYTES)
        if hashlib.sha256(manifest_bytes).hexdigest().casefold() != manifest_hash.casefold():
            raise CatalogUnavailable("Microsoft catalog manifest failed its signed-index hash check")
        document = self._load_safe_yaml_mapping(
            manifest_bytes,
            "Microsoft catalog manifest could not be parsed safely",
        )
        if (
            document.get("ManifestType") != "merged"
            or str(document.get("PackageIdentifier", "")).casefold() != canonical_id.casefold()
            or document.get("PackageVersion") != version
        ):
            raise CatalogUnavailable("Microsoft catalog manifest identity did not match the request")
        return manifest_url, document

    @staticmethod
    def _load_safe_yaml_mapping(raw: bytes, error_message: str) -> dict:
        try:
            if any(isinstance(token, (AliasToken, AnchorToken)) for token in yaml.scan(raw)):
                raise CatalogUnavailable(error_message)
            document = yaml.safe_load(raw)
        except yaml.YAMLError:
            raise CatalogUnavailable(error_message) from None
        if not isinstance(document, dict):
            raise CatalogUnavailable(error_message)
        return document

    def _read_cdn_file(self, url: str, maximum_bytes: int) -> bytes:
        response = None
        try:
            response = self._http_get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=(3.05, 15),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code != 200:
                raise CatalogUnavailable(
                    "Microsoft catalog manifest source was unavailable",
                    upstream_status=response.status_code,
                    failure_code="catalog_manifest_unavailable",
                )
            length = getattr(response, "headers", {}).get("Content-Length")
            if length is not None:
                parsed_length = int(length)
                if parsed_length < 0 or parsed_length > maximum_bytes:
                    raise CatalogUnavailable("Microsoft catalog manifest exceeded its size limit")
            body = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                if chunk:
                    body.extend(chunk)
                    if len(body) > maximum_bytes:
                        raise CatalogUnavailable("Microsoft catalog manifest exceeded its size limit")
            return bytes(body)
        except CatalogUnavailable:
            raise
        except (requests.RequestException, OSError, ValueError, TypeError, AttributeError):
            raise CatalogUnavailable("Microsoft catalog manifest source could not be read safely") from None
        finally:
            if response is not None:
                close = getattr(response, "close", None)
                if callable(close):
                    close()

    @staticmethod
    def _decompress_mszip(payload: bytes) -> bytes:
        if os.name != "nt":
            raise CatalogUnavailable("Microsoft catalog version data requires Windows MSZIP support")
        cabinet = ctypes.WinDLL("cabinet", use_last_error=True)
        handle = ctypes.c_void_p()
        create = cabinet.CreateDecompressor
        create.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        create.restype = ctypes.c_int
        if not create(2, None, ctypes.byref(handle)):
            raise CatalogUnavailable("Microsoft catalog version data could not be opened")
        try:
            input_buffer = ctypes.create_string_buffer(payload)
            output_buffer = ctypes.create_string_buffer(MAX_VERSION_DATA_BYTES)
            output_size = ctypes.c_size_t()
            decompress = cabinet.Decompress
            decompress.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
            ]
            decompress.restype = ctypes.c_int
            if not decompress(
                handle, input_buffer, len(payload), output_buffer,
                len(output_buffer), ctypes.byref(output_size),
            ) or output_size.value > MAX_VERSION_DATA_BYTES:
                raise CatalogUnavailable("Microsoft catalog version data could not be decompressed safely")
            return output_buffer.raw[:output_size.value]
        finally:
            close = cabinet.CloseDecompressor
            close.argtypes = [ctypes.c_void_p]
            close.restype = ctypes.c_int
            close(handle)

    def _refresh(self) -> None:
        temp_path: Path | None = None
        connection: sqlite3.Connection | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="aiagent-winget-catalog-",
                suffix=".msix",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                digest = hashlib.sha256()
                total = 0
                response = self._http_get(
                    WINGET_SOURCE2_URL,
                    headers={
                        "Accept": "application/octet-stream",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=(5.0, 30.0),
                    allow_redirects=False,
                    stream=True,
                )
                try:
                    if response.status_code != 200:
                        raise CatalogUnavailable(
                            "Microsoft catalog download was unsuccessful",
                            upstream_status=response.status_code,
                            failure_code="upstream_http_error",
                        )
                    content_length = response.headers.get("Content-Length")
                    if content_length and int(content_length) > MAX_MSIX_BYTES:
                        raise CatalogUnavailable("Microsoft catalog exceeded its size limit")
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > MAX_MSIX_BYTES:
                            raise CatalogUnavailable("Microsoft catalog exceeded its size limit")
                        digest.update(chunk)
                        temp_file.write(chunk)
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()

            if not temp_path.exists() or temp_path.stat().st_size == 0:
                raise CatalogUnavailable("Microsoft catalog download was empty")
            extract_identity = getattr(self._signature_verifier, "verify_and_get_signer_identity", None)
            if callable(extract_identity):
                trusted, signer_subject, signer_sha256 = extract_identity(temp_path)
                if (
                    trusted is not True
                    or not isinstance(signer_subject, str)
                    or not signer_subject.strip()
                    or not _matches_expected_publisher_subject(signer_subject)
                    or not isinstance(signer_sha256, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", signer_sha256)
                ):
                    raise CatalogUnavailable("Microsoft catalog signer identity did not match the expected Microsoft publisher")
                self._source_signer_subject = signer_subject
                self._source_signer_sha256 = signer_sha256
            else:
                if not self._signature_verifier.verify(temp_path):
                    raise CatalogUnavailable("Microsoft catalog MSIX signature did not pass Windows trust validation")
                extract_subject = getattr(self._signature_verifier, "verify_and_get_signer_subject", None)
                self._source_signer_subject = extract_subject(temp_path) if callable(extract_subject) else None
                self._source_signer_sha256 = None
            package_bytes = temp_path.read_bytes()
            if (
                len(package_bytes) != total
                or hashlib.sha256(package_bytes).hexdigest() != digest.hexdigest()
            ):
                raise CatalogUnavailable("Microsoft catalog changed after signature validation")

            with zipfile.ZipFile(io.BytesIO(package_bytes), "r") as archive:
                archive_names = archive.namelist()
                names = set(archive_names)
                if len(names) != len(archive_names):
                    raise CatalogUnavailable("Microsoft catalog archive contained duplicate paths")
                if not {
                    "AppxManifest.xml",
                    "AppxBlockMap.xml",
                    "AppxSignature.p7x",
                }.issubset(names):
                    raise CatalogUnavailable("Microsoft catalog package structure was incomplete")

                manifest_info = archive.getinfo("AppxManifest.xml")
                if manifest_info.file_size > MAX_APPX_MANIFEST_BYTES:
                    raise CatalogUnavailable("Microsoft catalog package manifest exceeded its size limit")
                manifest_bytes = archive.read("AppxManifest.xml")
                if b"<!DOCTYPE" in manifest_bytes.upper() or b"<!ENTITY" in manifest_bytes.upper():
                    raise CatalogUnavailable("Microsoft catalog package manifest contained prohibited XML declarations")
                root = ET.fromstring(manifest_bytes)
                identity = root.find(".//{*}Identity")
                if identity is None:
                    raise CatalogUnavailable("Microsoft catalog package identity was missing")
                if (
                    identity.attrib.get("Name") != EXPECTED_PACKAGE_NAME
                    or identity.attrib.get("Publisher") != EXPECTED_PUBLISHER
                ):
                    raise CatalogUnavailable("Microsoft catalog package publisher identity did not match")

                db_members = [
                    name
                    for name in names
                    if name.startswith("Public/")
                    and PurePosixPath(name).name.lower() == "index.db"
                ]
                if len(db_members) != 1:
                    raise CatalogUnavailable("Microsoft catalog did not contain exactly one Public/index.db")
                db_info = archive.getinfo(db_members[0])
                if db_info.file_size <= 0 or db_info.file_size > MAX_INDEX_DB_BYTES:
                    raise CatalogUnavailable("Microsoft catalog database size was invalid")
                database_bytes = archive.read(db_members[0])
                if len(database_bytes) != db_info.file_size:
                    raise CatalogUnavailable("Microsoft catalog database size did not match its archive entry")

                connection = sqlite3.connect(":memory:", check_same_thread=False)
                connection.deserialize(database_bytes)
                check = connection.execute("PRAGMA quick_check").fetchone()
                if not check or check[0] != "ok":
                    raise CatalogUnavailable("Microsoft catalog database integrity check failed")
                columns = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(packages)").fetchall()
                }
                if not {"id", "name", "moniker", "latest_version"}.issubset(columns):
                    raise CatalogUnavailable("Microsoft catalog database schema was not recognized")
                connection.execute("PRAGMA query_only = ON")

                source_version = identity.attrib.get("Version", "")
                source_version_parts = source_version.split(".")
                if (
                    len(source_version_parts) != 4
                    or len(source_version) > 32
                    or any(
                        not part.isascii() or not part.isdigit() or len(part) > 8
                        for part in source_version_parts
                    )
                ):
                    raise CatalogUnavailable("Microsoft catalog package version was invalid")

            previous = self._connection
            self._connection = connection
            connection = None
            if previous is not None:
                previous.close()
            self._source_version = source_version
            self._source_sha256 = digest.hexdigest()
            self._checked_at = self._utc_clock()
            self._expires_at = self._monotonic() + CACHE_TTL_SECONDS
        except CatalogUnavailable:
            raise
        except (
            OSError,
            ValueError,
            TypeError,
            zipfile.BadZipFile,
            sqlite3.Error,
            ET.ParseError,
            requests.RequestException,
            AttributeError,
        ):
            raise CatalogUnavailable("Microsoft catalog could not be parsed safely") from None
        finally:
            if connection is not None:
                connection.close()
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def _validate_query(query: str) -> str:
    if not isinstance(query, str):
        raise TypeError("query must be a string")
    normalized = " ".join(query.split())
    if not QUERY_PATTERN.fullmatch(normalized):
        raise ValueError("query must contain 2 to 128 printable characters")
    return normalized


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()
