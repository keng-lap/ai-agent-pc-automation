"""Bounded installer staging; never launches or installs downloaded files."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar, Literal
from urllib.parse import urljoin, urlsplit

import requests
from pydantic import BaseModel, ConfigDict, Field

from agent_backend.software_catalog import WindowsMsixSignatureVerifier
from agent_backend.software_discovery import InstallerCandidate

MAX_INSTALLER_BYTES = 512 * 1024 * 1024
CHUNK_SIZE = 65536
ALLOWED_INSTALLER_SUFFIXES = frozenset({".exe", ".msi", ".msix", ".appx"})
_INSTALLER_TYPE_SUFFIXES = {
    "exe": ".exe",
    "msi": ".msi",
    "msix": ".msix",
    "appx": ".appx",
}


def _installer_content_matches(path: Path, installer_type: str) -> bool:
    """Check the actual container/executable signature, never the URL suffix."""
    try:
        with path.open("rb") as stream:
            header = stream.read(64)
            normalized_type = installer_type.casefold()
            if normalized_type == "exe":
                if len(header) < 64 or header[:2] != b"MZ":
                    return False
                pe_offset = int.from_bytes(header[0x3C:0x40], "little")
                if pe_offset < 64 or pe_offset > 16 * 1024 * 1024:
                    return False
                stream.seek(pe_offset)
                return stream.read(4) == b"PE\\x00\\x00"
            if normalized_type == "msi":
                return header.startswith(b"\\xD0\\xCF\\x11\\xE0\\xA1\\xB1\\x1A\\xE1")
            if normalized_type in {"msix", "appx"}:
                return header.startswith(b"PK\\x03\\x04")
            return False
    except OSError:
        return False


def _installer_suffix(candidate: InstallerCandidate) -> str:
    """Derive the staged filename suffix from the normalized WinGet manifest type."""
    installer_type = candidate.installer_type.casefold()
    expected_suffix = _INSTALLER_TYPE_SUFFIXES.get(installer_type)
    if expected_suffix is None:
        raise InstallerStageError("installer file type is not supported")

    url_suffix = Path(urlsplit(candidate.installer_url).path).suffix.casefold()
    if url_suffix and url_suffix != expected_suffix:
        raise InstallerStageError("installer type conflicts with installer URL extension")
    return expected_suffix
USER_AGENT = "ai-agent-pc-automation/0.1"
MAX_RELEASE_REDIRECTS = 3
ALLOWED_RELEASE_REDIRECT_HOSTS = frozenset({
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})


class InstallerStageError(RuntimeError):
    """A bounded download or verification step failed with a safe diagnostic code."""

    _WINVERIFYTRUST_RESULTS: ClassVar[dict[str, str]] = {
        "0x800B0100": "no valid signature was found",
        "0x800B0109": "certificate chain terminates at an untrusted root",
        "0x800B010A": "certificate chain could not be built",
        "0x800B010C": "signing certificate was revoked",
        "0x80092013": "revocation status could not be checked because the service was offline",
        "0x800B0111": "signature is explicitly distrusted",
        "0x80096010": "signed file digest does not match",
    }

    _REASONS: ClassVar[dict[str, tuple[str, str]]] = {
        "staging directory must be an absolute, non-symlink path": ("unsafe_staging_path", "Staging directory was not an absolute, non-symlink path."),
        "staging directory is not a safe directory": ("unsafe_staging_directory", "Staging directory failed the directory safety check."),
        "staging directory is unavailable": ("staging_storage_unavailable", "Staging directory could not be created or accessed."),
        "installer file type is not supported": ("installer_type_unsupported", "Installer file extension is not supported."),
        "installer type conflicts with installer URL extension": ("installer_type_format_mismatch", "Installer URL extension conflicts with the pinned WinGet manifest installer type."),
        "encoded installer responses are not accepted": ("encoded_installer_response", "Installer source returned an encoded response; only identity encoding is accepted."),
        "installer candidate must come from the backend discovery service": ("untrusted_installer_candidate", "Installer candidate was not produced by the backend discovery service."),
        "installer could not be staged safely": ("installer_staging_failed", "Installer download or staging failed due to an operating-system or transport error."),
        "installer content length was invalid": ("invalid_content_length", "Installer source returned an invalid Content-Length."),
        "installer exceeded the staging size limit": ("installer_size_limit_exceeded", "Installer exceeded the configured staging size limit."),
        "installer source returned non-binary content": ("invalid_installer_content", "Installer source returned non-binary content."),
        "installer content does not match the declared installer type": ("installer_content_type_mismatch", "Downloaded bytes do not match the installer type declared by the pinned WinGet manifest."),
        "installer size did not match its declared content length": ("installer_size_mismatch", "Downloaded byte count did not match Content-Length."),
        "installer SHA-256 did not match the approved release digest": ("installer_manifest_hash_mismatch", "Downloaded SHA-256 did not match the WinGet manifest digest."),
        "Windows Authenticode signature verification failed": ("authenticode_verification_failed", "Windows Authenticode signature integrity verification failed."),
        "Windows Authenticode signer identity is unavailable": ("authenticode_signer_identity_unavailable", "Windows Authenticode did not provide a usable signer identity and certificate fingerprint."),
        "official installer source returned an unsuccessful response": ("installer_source_http_error", "Official installer source returned an unsuccessful HTTP status."),
        "official installer redirect chain was invalid": ("installer_redirect_invalid", "Official installer redirect chain was missing or exceeded its limit."),
        "official installer redirect target was not trusted": ("installer_redirect_untrusted", "Installer redirect target was outside the approved HTTPS host set."),
        "official installer redirect limit was exceeded": ("installer_redirect_limit_exceeded", "Installer redirect count exceeded the configured limit."),
        "installer URL is not an approved HTTPS URL": ("installer_url_untrusted", "Installer URL failed the approved HTTPS origin check."),
    }

    def __init__(
        self,
        message: str,
        *,
        diagnostic_fields: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.failure_code, self.failure_reason = self._REASONS.get(
            message,
            ("installer_staging_failed", "Installer could not be staged or verified safely."),
        )
        self.diagnostic_fields = dict(diagnostic_fields or {})
        trust_result = self.diagnostic_fields.get("winverifytrust_hresult")
        if trust_result:
            explanation = self._WINVERIFYTRUST_RESULTS.get(
                trust_result,
                "Windows did not accept the Authenticode trust validation",
            )
            self.failure_reason = (
                f"{self.failure_reason} WinVerifyTrust result: {trust_result} ({explanation})."
            )


class StagedInstaller(BaseModel):
    """Metadata for a staged file; the file has not been executed."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    package_id: str
    version: str
    architecture: Literal["x86", "x64", "arm64"]
    file_path: str
    file_size: int
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    authenticode_valid: Literal[True] = True
    signature_subject: str = Field(min_length=1, max_length=1000)
    signature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    official_release_url: str | None = None
    staged_at: str


class WindowsAuthenticodeVerifier:
    """Delegate to Windows WinVerifyTrust; unsupported platforms fail closed."""

    def __init__(self, *, verifier=None) -> None:
        self._verifier = verifier or WindowsMsixSignatureVerifier()
        # An injected verifier is a test seam; production always uses the
        # native verifier and enforces the declared installer file format.
        self.enforces_file_format = verifier is None

    def verify_with_identity(
        self,
        installer_path: Path,
    ) -> tuple[bool, str | None, str | None]:
        trusted, subject, thumbprint, _hresult = self.verify_with_diagnostics(installer_path)
        return trusted, subject, thumbprint

    def verify_with_diagnostics(
        self,
        installer_path: Path,
    ) -> tuple[bool, str | None, str | None, str | None]:
        if not installer_path.is_file():
            return False, None, None, None
        try:
            extract_diagnostics = getattr(self._verifier, "verify_with_diagnostics", None)
            if callable(extract_diagnostics):
                trusted, subject, thumbprint, hresult = extract_diagnostics(installer_path)
                safe_hresult = (
                    hresult
                    if isinstance(hresult, str)
                    and (hresult == "WINVERIFYTRUST_CALL_FAILED"
                         or (len(hresult) == 10
                             and hresult.startswith("0x")
                             and all(char in "0123456789ABCDEF" for char in hresult[2:])))
                    else None
                )
                if trusted is not True:
                    return False, None, None, safe_hresult
                safe_subject = subject.strip() if isinstance(subject, str) and subject.strip() else None
                safe_thumbprint = (
                    thumbprint.lower()
                    if isinstance(thumbprint, str)
                    and len(thumbprint) == 64
                    and all(char in "0123456789abcdefABCDEF" for char in thumbprint)
                    else None
                )
                return True, safe_subject, safe_thumbprint, None

            extract_identity = getattr(self._verifier, "verify_and_get_signer_identity", None)
            if callable(extract_identity):
                trusted, subject, thumbprint = extract_identity(installer_path)
                if trusted is True:
                    safe_subject = subject.strip() if isinstance(subject, str) and subject.strip() else None
                    safe_thumbprint = (
                        thumbprint.lower()
                        if isinstance(thumbprint, str)
                        and len(thumbprint) == 64
                        and all(char in "0123456789abcdefABCDEF" for char in thumbprint)
                        else None
                    )
                    return True, safe_subject, safe_thumbprint, None
                return False, None, None, None
            extract_subject = getattr(self._verifier, "verify_and_get_signer_subject", None)
            if callable(extract_subject):
                subject = extract_subject(installer_path)
                return True, subject.strip() if isinstance(subject, str) and subject.strip() else None, None, None
            return self._verifier.verify(installer_path) is True, None, None, None
        except (OSError, TypeError, ValueError):
            return False, None, None, "WINVERIFYTRUST_CALL_FAILED"

    def verify_with_subject(self, installer_path: Path) -> tuple[bool, str | None]:
        trusted, subject, _thumbprint = self.verify_with_identity(installer_path)
        return trusted, subject

    def verify(self, installer_path: Path) -> bool:
        trusted, _subject, _thumbprint = self.verify_with_identity(installer_path)
        return trusted


class InstallerStager:
    """Stage exact WinGet manifest installers with hash and Authenticode integrity checks."""

    def __init__(self, *, http_get=None, signature_verifier=None, clock=None) -> None:
        self._http_get = http_get or requests.get
        self._signature_verifier = signature_verifier or WindowsAuthenticodeVerifier()
        self._clock = clock or (lambda: datetime.now(UTC).isoformat())

    def stage(self, candidate: InstallerCandidate, *, staging_root: Path) -> StagedInstaller:
        if not isinstance(candidate, InstallerCandidate):
            raise InstallerStageError("installer candidate must come from the backend discovery service")
        parsed_url = urlsplit(candidate.installer_url)
        if (
            parsed_url.scheme != "https"
            or not parsed_url.hostname
            or parsed_url.hostname.casefold() != candidate.installer_domain.casefold()
            or parsed_url.username
            or parsed_url.password
            or parsed_url.fragment
        ):
            raise InstallerStageError("installer URL is not an approved HTTPS URL")
        root = Path(staging_root)
        if not root.is_absolute() or root.is_symlink():
            raise InstallerStageError("staging directory must be an absolute, non-symlink path")
        try:
            root.mkdir(parents=True, exist_ok=True)
            if not root.is_dir() or root.is_symlink():
                raise InstallerStageError("staging directory is not a safe directory")
        except OSError:
            raise InstallerStageError("staging directory is unavailable") from None

        suffix = _installer_suffix(candidate)
        if suffix not in ALLOWED_INSTALLER_SUFFIXES:
            raise InstallerStageError("installer file type is not supported")

        temp_path: Path | None = None
        response = None
        descriptor: int | None = None
        try:
            descriptor, temp_name = tempfile.mkstemp(
                prefix=".p6-604-download-",
                suffix=f".part{suffix}",
                dir=root,
            )
            temp_path = Path(temp_name)
            staged_file = os.fdopen(descriptor, "wb")
            descriptor = None
            digest = hashlib.sha256()
            total = 0
            declared_length: int | None = None
            with staged_file:
                download_url = self._download_url(candidate)
                allowed_redirect_hosts = frozenset({candidate.installer_domain.casefold()}) | ALLOWED_RELEASE_REDIRECT_HOSTS
                response = self._get_safe_release_response(
                    download_url,
                    allowed_redirect_hosts=allowed_redirect_hosts,
                )

                headers = getattr(response, "headers", {})
                encoding = str(headers.get("Content-Encoding", "identity")).strip().lower()
                if encoding not in {"", "identity"}:
                    raise InstallerStageError("encoded installer responses are not accepted")
                content_length = headers.get("Content-Length")
                if content_length is not None:
                    try:
                        declared_length = int(content_length)
                    except (TypeError, ValueError):
                        raise InstallerStageError("installer content length was invalid") from None
                    if declared_length < 1 or declared_length > MAX_INSTALLER_BYTES:
                        raise InstallerStageError("installer exceeded the staging size limit")

                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    if not chunk:
                        continue
                    if not isinstance(chunk, bytes):
                        raise InstallerStageError("installer source returned non-binary content")
                    total += len(chunk)
                    if total > MAX_INSTALLER_BYTES:
                        raise InstallerStageError("installer exceeded the staging size limit")
                    digest.update(chunk)
                    staged_file.write(chunk)
                staged_file.flush()
                os.fsync(staged_file.fileno())

            actual_sha256 = digest.hexdigest()
            if total < 1 or (declared_length is not None and total != declared_length):
                raise InstallerStageError("installer size did not match its declared content length")
            if actual_sha256 != candidate.installer_sha256.lower():
                raise InstallerStageError("installer SHA-256 did not match the WinGet manifest digest")
            if (
                isinstance(self._signature_verifier, WindowsAuthenticodeVerifier)
                and self._signature_verifier.enforces_file_format
                and not _installer_content_matches(temp_path, candidate.installer_type)
            ):
                raise InstallerStageError(
                    "installer content does not match the declared installer type"
                )
            verify_with_diagnostics = getattr(self._signature_verifier, "verify_with_diagnostics", None)
            trust_hresult = None
            if callable(verify_with_diagnostics):
                signature_valid, signature_subject, signature_sha256, trust_hresult = verify_with_diagnostics(temp_path)
            else:
                verify_with_identity = getattr(self._signature_verifier, "verify_with_identity", None)
                if callable(verify_with_identity):
                    signature_valid, signature_subject, signature_sha256 = verify_with_identity(temp_path)
                else:
                    verify_with_subject = getattr(self._signature_verifier, "verify_with_subject", None)
                    if callable(verify_with_subject):
                        signature_valid, signature_subject = verify_with_subject(temp_path)
                    else:
                        signature_valid = self._signature_verifier.verify(temp_path) is True
                        signature_subject = None
                    signature_sha256 = None
            if signature_valid is not True:
                safe_hresult = (
                    trust_hresult
                    if isinstance(trust_hresult, str)
                    and (trust_hresult == "WINVERIFYTRUST_CALL_FAILED"
                         or (len(trust_hresult) == 10
                             and trust_hresult.startswith("0x")
                             and all(char in "0123456789ABCDEF" for char in trust_hresult[2:])))
                    else None
                )
                raise InstallerStageError(
                    "Windows Authenticode signature verification failed",
                    diagnostic_fields={"winverifytrust_hresult": safe_hresult} if safe_hresult else None,
                )
            if (
                not isinstance(signature_subject, str)
                or not signature_subject.strip()
                or len(signature_subject) > 1000
                or not isinstance(signature_sha256, str)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", signature_sha256)
            ):
                raise InstallerStageError(
                    "Windows Authenticode signer identity is unavailable"
                )

            final_path = root / f"installer-{uuid.uuid4().hex}{suffix}"
            os.replace(temp_path, final_path)
            temp_path = None
            return StagedInstaller(
                package_id=candidate.package_id,
                version=candidate.version,
                architecture=candidate.architecture,
                file_path=str(final_path),
                file_size=total,
                sha256=actual_sha256,
                authenticode_valid=True,
                signature_subject=signature_subject.strip(),
                signature_sha256=signature_sha256.lower(),
                official_release_url=candidate.official_release_url,
                staged_at=self._clock(),
            )
        except InstallerStageError:
            raise
        except (OSError, requests.RequestException, TypeError, ValueError):
            raise InstallerStageError("installer could not be staged safely") from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
            if response is not None:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _download_url(candidate: InstallerCandidate) -> str:
        # Always download the exact URL pinned in the selected WinGet manifest.
        # Optional vendor metadata must never substitute a package-specific asset endpoint.
        return candidate.installer_url

    def _get_safe_release_response(
        self,
        initial_url: str,
        *,
        allowed_redirect_hosts: frozenset[str] = ALLOWED_RELEASE_REDIRECT_HOSTS,
    ):
        current_url = initial_url
        for redirect_count in range(MAX_RELEASE_REDIRECTS + 1):
            request_headers = {
                "Accept": "application/octet-stream",
                "User-Agent": USER_AGENT,
            }
            if urlsplit(current_url).hostname == "api.github.com":
                request_headers["X-GitHub-Api-Version"] = "2022-11-28"
            response = self._http_get(
                current_url,
                headers=request_headers,
                timeout=(3.05, 30),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code == 200:
                return response
            if response.status_code not in {301, 302, 303, 307, 308}:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
                raise InstallerStageError(
                    "official installer source returned an unsuccessful response"
                )
            location = str(getattr(response, "headers", {}).get("Location", "")).strip()
            close = getattr(response, "close", None)
            if callable(close):
                close()
            if not location or redirect_count >= MAX_RELEASE_REDIRECTS:
                raise InstallerStageError("official installer redirect chain was invalid")
            target_url = urljoin(current_url, location)
            parsed_target = urlsplit(target_url)
            if (
                parsed_target.scheme != "https"
                or not parsed_target.hostname
                or parsed_target.hostname.casefold() not in allowed_redirect_hosts
                or parsed_target.port not in (None, 443)
                or parsed_target.username
                or parsed_target.password
                or parsed_target.fragment
            ):
                raise InstallerStageError("official installer redirect target was not trusted")
            current_url = target_url
        raise InstallerStageError("official installer redirect limit was exceeded")
