"""Read-only WinGet manifest discovery with fail-closed trust classification.

This module reads the Microsoft-owned winget-pkgs repository from a pinned
commit using fixed GitHub web/raw origins. It never invokes WinGet, downloads
installers, or executes package code. A manifest match is only a CONDITIONAL
candidate until the downloaded installer's SHA-256, Authenticode chain, and
signer identity against the exact manifest Publisher are verified before
proposal creation.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import requests
import yaml
from pydantic import BaseModel, ConfigDict, Field
from yaml.tokens import AliasToken, AnchorToken

WINGET_REPOSITORY = "microsoft/winget-pkgs"
WINGET_COMMITS_ATOM_URL = "https://github.com/microsoft/winget-pkgs/commits/master.atom"
WINGET_RAW_ORIGIN = "https://raw.githubusercontent.com"
WINGET_COMMIT_WEB_ORIGIN = "https://github.com"
USER_AGENT = "ai-agent-pc-automation-trusted-discovery/1.0"
MAX_RESPONSE_BYTES = 1_000_000
MAX_ATOM_BYTES = 1_000_000
MAX_AVAILABLE_VERSIONS = 20
PACKAGE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,159}$")
# WinGet version directory names may contain vendor suffixes (for example,
# 1.2.3-beta), but must contain at least one digit. This prevents arbitrary
# locale/metadata directories such as "CN" from being treated as releases.
VERSION_PATTERN = re.compile(r"^(?=.{1,80}$)(?=.*[0-9])[A-Za-z0-9][A-Za-z0-9._+!-]*$")
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")

# WinGet InstallerType describes the installer technology, not the executable
# format consumed by the approval/execution contract. Normalize common
# executable-based technologies to the generic EXE execution family.
_EXE_INSTALLER_TECHNOLOGIES = frozenset({"inno", "nullsoft", "burn"})
_WINGET_INSTALLER_TYPE_PRIORITY = {
    "msix": 0,
    "appx": 0,
    "msi": 1,
    "wix": 1,
    "burn": 1,
    "nullsoft": 2,
    "inno": 2,
    "exe": 2,
    "portable": 3,
}


def _winget_installer_type_priority(
    installer: dict[str, Any],
    installer_document: dict[str, Any],
) -> int:
    installer_type = installer.get("InstallerType") or installer_document.get("InstallerType")
    if not isinstance(installer_type, str):
        return 99
    normalized = installer_type.strip().casefold()
    if normalized == "zip" and installer.get("NestedInstallerType") == "portable":
        normalized = "portable"
    return _WINGET_INSTALLER_TYPE_PRIORITY.get(normalized, 99)


def _normalize_installer_type(installer_type: str, installer_url: str) -> str:
    """Normalize supported WinGet technologies to the verified file format."""
    normalized = installer_type.strip().casefold()
    suffix = urlsplit(installer_url).path.rsplit("/", 1)[-1].casefold()
    if normalized in _EXE_INSTALLER_TECHNOLOGIES:
        if suffix.endswith(".exe"):
            return "exe"
        raise DiscoveryUnavailable(
            "executable-based installer technology did not resolve to an EXE file",
            failure_code="installer_type_format_mismatch",
            diagnostic_fields={"installer_type": normalized, "installer_suffix": suffix[-16:]},
        )
    if normalized == "wix":
        if suffix.endswith(".msi"):
            return "msi"
        if suffix.endswith(".exe"):
            return "exe"
        raise DiscoveryUnavailable(
            "WiX installer did not resolve to a supported installer file",
            failure_code="installer_type_format_mismatch",
            diagnostic_fields={"installer_type": normalized, "installer_suffix": suffix[-16:]},
        )
    if normalized in {"exe", "msi", "msix", "appx"}:
        expected_suffixes = {
            "exe": (".exe",),
            "msi": (".msi",),
            "msix": (".msix",),
            "appx": (".appx",),
        }
        if suffix.endswith(expected_suffixes[normalized]):
            return normalized
        raise DiscoveryUnavailable(
            "installer type did not match the manifest installer file extension",
            failure_code="installer_type_format_mismatch",
            diagnostic_fields={"installer_type": normalized, "installer_suffix": suffix[-16:]},
        )
    raise DiscoveryUnavailable(
        "manifest installer technology is not supported for verified installation",
        failure_code="installer_type_unsupported",
        diagnostic_fields={"installer_type": normalized},
    )


class DiscoveryError(RuntimeError):
    """A bounded, safe discovery failure."""


class DiscoveryNotFound(DiscoveryError):
    """The requested package or version is not present in the source."""

    def __init__(self, message: str, *, upstream_status: int | None = None) -> None:
        super().__init__(message)
        self.upstream_status = upstream_status


class DiscoveryUnavailable(DiscoveryError):
    """The approved source could not be reached or parsed safely."""

    def __init__(
        self,
        message: str,
        *,
        upstream_status: int | None = None,
        failure_code: str = "source_unavailable",
        diagnostic_fields: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.upstream_status = upstream_status
        self.failure_code = failure_code
        self.diagnostic_fields = diagnostic_fields or {}


class InstallerCandidate(BaseModel):
    """Manifest facts; these fields are not an execution authorization."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    package_id: str
    package_name: str
    publisher: str
    version: str
    architecture: Literal["x86", "x64", "arm64"]
    scope: Literal["user", "machine"]
    installer_type: str
    installer_technology: str | None = None
    installer_silent_switch: str | None = None
    installer_silent_with_progress_switch: str | None = None
    installer_custom_switch: str | None = None
    installer_success_codes: tuple[int, ...] = ()
    installer_url: str
    installer_domain: str
    installer_sha256: str
    manifest_sha256: str
    repository_commit: str
    manifest_source_url: str
    checked_at: str
    publisher_url: str | None = None
    publisher_verification: Literal["NOT_CHECKED", "VERIFIED", "MISMATCH", "UNAVAILABLE"] = "NOT_CHECKED"
    publisher_check_reason_code: Literal[
        "publisher_url_missing",
        "publisher_url_unsupported",
        "official_release_unavailable",
    ] | None = Field(default=None, exclude=True)
    official_version: str | None = None
    official_release_url: str | None = None
    official_asset_sha256: str | None = None
    official_asset_id: int | None = None
    status: Literal["CONDITIONAL"] = "CONDITIONAL"
    limitations: tuple[str, ...] = (
        "publisher_official_source_not_yet_cross_checked",
        "installer_authenticode_signature_not_yet_verified",
    )


class PublisherVerification(BaseModel):
    """Result of comparing a manifest candidate with a vendor-controlled release."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    status: Literal["NOT_CHECKED", "VERIFIED", "MISMATCH", "UNAVAILABLE"]
    official_version: str | None = None
    official_release_url: str | None = None
    official_installer_url: str | None = None
    official_asset_sha256: str | None = None
    official_asset_id: int | None = None
    reason_code: Literal[
        "publisher_url_missing",
        "publisher_url_unsupported",
        "official_release_unavailable",
    ] | None = None


class GitHubPublisherReleaseVerifier:
    """Generic GitHub Releases adapter discovered from the manifest PublisherUrl.

    No package IDs or publisher names are hard-coded. A release is corroborated
    only when the exact selected version, release URL, installer URL and SHA-256
    all match the publisher's release API response.
    """

    API_ORIGIN = "https://api.github.com"

    def __init__(self, *, http_get=None) -> None:
        self._http_get = http_get or requests.get

    @staticmethod
    def _repository_from_publisher_url(publisher_url: str | None) -> tuple[str, str] | None:
        if not isinstance(publisher_url, str) or len(publisher_url) > 2048:
            return None
        try:
            parsed = urlsplit(publisher_url)
            port = parsed.port
        except ValueError:
            return None
        if (
            parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or port not in (None, 443)
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            return None
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 2 or any(
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part)
            or part in {".", ".."}
            for part in parts
        ):
            return None
        return parts[0], parts[1]

    def list_versions(self, publisher_url: str | None) -> tuple[str, ...] | None:
        """Return published stable tags from the repository named by PublisherUrl."""
        versions, _reason_code, _source_url = self.list_versions_with_diagnostics(publisher_url)
        return versions

    def release_source_url(self, publisher_url: str | None, version: str | None = None) -> str | None:
        """Return the public release page corresponding to a supported publisher URL."""
        repository = self._repository_from_publisher_url(publisher_url)
        if repository is None:
            return None
        owner, name = repository
        if version is None:
            return f"https://github.com/{owner}/{name}/releases"
        if not VERSION_PATTERN.fullmatch(version):
            return None
        return f"https://github.com/{owner}/{name}/releases/tag/{quote(version, safe='._+!-')}"

    def release_api_source_url(self, publisher_url: str | None, version: str | None = None) -> str | None:
        repository = self._repository_from_publisher_url(publisher_url)
        if repository is None:
            return None
        owner, name = repository
        suffix = "/releases" if version is None else f"/releases/tags/{quote(version, safe='._+!-')}"
        return f"{self.API_ORIGIN}/repos/{owner}/{name}{suffix}"

    def list_versions_with_diagnostics(
        self,
        publisher_url: str | None,
    ) -> tuple[tuple[str, ...] | None, str | None, str | None]:
        """List stable tags and return a bounded reason/source for runtime diagnostics."""
        repository = self._repository_from_publisher_url(publisher_url)
        if repository is None:
            reason_code = (
                "publisher_url_missing"
                if not isinstance(publisher_url, str) or not publisher_url.strip()
                else "publisher_url_unsupported"
            )
            return None, reason_code, None
        owner, name = repository
        source_url = self.release_source_url(publisher_url)
        response = None
        try:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            }
            if token:
                headers["Authorization"] = f"Bearer {token}"
            response = self._http_get(
                f"{self.API_ORIGIN}/repos/{owner}/{name}/releases?per_page=100",
                headers=headers,
                timeout=(3.05, 10),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code != 200:
                reason_code = (
                    "official_release_rate_limited"
                    if response.status_code == 429
                    or (
                        response.status_code == 403
                        and (
                            getattr(response, "headers", {}).get("X-RateLimit-Remaining") == "0"
                            or getattr(response, "headers", {}).get("Retry-After") is not None
                        )
                    )
                    else "official_release_forbidden"
                    if response.status_code == 403
                    else "official_release_unavailable"
                )
                return None, reason_code, source_url
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    return None, "official_release_unavailable", source_url
                chunks.append(chunk)
            releases = json.loads(b"".join(chunks))
            if not isinstance(releases, list) or len(releases) > 100:
                return None, "official_release_unavailable", source_url
            versions = {
                release["tag_name"]
                for release in releases
                if isinstance(release, dict)
                and release.get("draft") is False
                and release.get("prerelease") is False
                and isinstance(release.get("tag_name"), str)
                and VERSION_PATTERN.fullmatch(release["tag_name"])
            }
            if not versions:
                return None, "official_release_no_stable_versions", source_url
            return tuple(sorted(versions, key=_version_sort_key)), None, source_url
        except (requests.RequestException, ValueError, TypeError, KeyError):
            return None, "official_release_unavailable", source_url
        finally:
            if response is not None:
                close = getattr(response, "close", None)
                if callable(close):
                    close()

    def verify(
        self,
        *,
        publisher_url: str | None,
        version: str,
        installer_url: str,
        installer_sha256: str,
    ) -> PublisherVerification:
        repository = self._repository_from_publisher_url(publisher_url)
        if repository is None:
            reason_code = (
                "publisher_url_missing"
                if not isinstance(publisher_url, str) or not publisher_url.strip()
                else "publisher_url_unsupported"
            )
            return PublisherVerification(status="NOT_CHECKED", reason_code=reason_code)
        owner, name = repository
        url = f"{self.API_ORIGIN}/repos/{owner}/{name}/releases/tags/{version}"
        response = None
        try:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            }
            if token:
                headers["Authorization"] = f"Bearer {token}"
            response = self._http_get(
                url,
                headers=headers,
                timeout=(3.05, 10),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code == 404:
                return PublisherVerification(status="MISMATCH")
            if response.status_code != 200:
                return PublisherVerification(
                    status="UNAVAILABLE",
                    reason_code="official_release_unavailable",
                )
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    return PublisherVerification(
                        status="UNAVAILABLE",
                        reason_code="official_release_unavailable",
                    )
                chunks.append(chunk)
            release = json.loads(b"".join(chunks))
            expected_release_url = f"https://github.com/{owner}/{name}/releases/tag/{version}"
            if (
                not isinstance(release, dict)
                or release.get("tag_name") != version
                or release.get("html_url") != expected_release_url
            ):
                return PublisherVerification(status="MISMATCH")
            assets = release.get("assets")
            if not isinstance(assets, list) or len(assets) > 100:
                return PublisherVerification(
                    status="UNAVAILABLE",
                    reason_code="official_release_unavailable",
                )
            matches = [
                asset for asset in assets
                if isinstance(asset, dict)
                and asset.get("browser_download_url") == installer_url
            ]
            if len(matches) != 1:
                return PublisherVerification(status="MISMATCH")
            asset = matches[0]
            digest = asset.get("digest")
            if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
                return PublisherVerification(
                    status="UNAVAILABLE",
                    reason_code="official_release_unavailable",
                )
            official_sha256 = digest.split(":", 1)[1].lower()
            asset_id = asset.get("id")
            if type(asset_id) is not int or asset_id < 1:
                return PublisherVerification(
                    status="UNAVAILABLE",
                    reason_code="official_release_unavailable",
                )
            if official_sha256 != installer_sha256.lower():
                return PublisherVerification(
                    status="MISMATCH",
                    official_version=version,
                    official_release_url=expected_release_url,
                    official_asset_sha256=official_sha256,
                    official_asset_id=asset_id,
                )
            return PublisherVerification(
                status="VERIFIED",
                official_version=version,
                official_release_url=expected_release_url,
                official_installer_url=installer_url,
                official_asset_sha256=official_sha256,
                official_asset_id=asset_id,
            )
        except (requests.RequestException, ValueError, TypeError, KeyError):
            return PublisherVerification(
                status="UNAVAILABLE",
                reason_code="official_release_unavailable",
            )
        finally:
            if response is not None:
                close = getattr(response, "close", None)
                if callable(close):
                    close()


class DiscoveryResponse(BaseModel):
    """A discovery result that cannot be mistaken for verified approval evidence."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    status: Literal["VERSION_REQUIRED", "SCOPE_REQUIRED", "CONDITIONAL", "SOURCE_MISMATCH", "SOURCE_CHECK_UNAVAILABLE"]
    package_id: str
    available_versions: tuple[str, ...]
    manifest_versions: tuple[str, ...] = ()
    official_versions: tuple[str, ...] | None = None
    candidate: InstallerCandidate | None = None
    available_scopes: tuple[Literal["user", "machine"], ...] = ()
    source: Literal["winget-community-repository"] = "winget-community-repository"


class WinGetManifestRepository:
    """Read exact pinned WinGet manifests without the GitHub REST Contents API."""

    def __init__(
        self,
        *,
        http_get=None,
        clock=None,
        publisher_verifier=None,
        fallback_latest_version: Callable[[str], str | None] | None = None,
        signed_manifest_fallback: Callable[[str, str], tuple[str, dict[str, Any]]] | None = None,
    ) -> None:
        self._http_get = http_get or requests.get
        self._clock = clock or _utc_now_iso
        self._publisher_verifier = publisher_verifier or GitHubPublisherReleaseVerifier(
            http_get=self._http_get
        )
        self._fallback_latest_version = fallback_latest_version
        self._signed_manifest_fallback = signed_manifest_fallback

    def discover(
        self,
        *,
        package_id: str,
        version: str | None,
        architecture: Literal["x86", "x64", "arm64"],
        scope: Literal["user", "machine"] = "user",
        diagnostic_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> DiscoveryResponse:
        normalized_id = _validate_package_id(package_id)
        if version is not None and not VERSION_PATTERN.fullmatch(version):
            raise ValueError("version contains unsupported characters")

        step_context = {
            "package_id": normalized_id,
            "selected_version": version,
            "architecture": architecture,
            "scope": scope,
        }
        manifest_root = _manifest_package_path(normalized_id)
        if version is None:
            fallback_version = self._run_diagnostic_step(
                diagnostic_callback,
                step="signed_catalog_version_lookup",
                source="microsoft-winget-source2",
                operation=lambda: self._get_fallback_latest_version(normalized_id),
                fields=step_context,
            )
            _fallback_manifest_url, fallback_documents = self._get_signed_manifest_documents(
                normalized_id, fallback_version, diagnostic_callback, step_context
            )
            default_locale = next(document for _name, _raw, document in fallback_documents
                                  if document.get("ManifestType") == "defaultLocale")
            publisher_url_value = default_locale.get("PublisherUrl")
            publisher_url = (
                publisher_url_value.strip()
                if isinstance(publisher_url_value, str) and publisher_url_value.strip()
                else None
            )
            release_source_url = self._publisher_release_source_url(publisher_url)
            release_api_url = self._publisher_release_api_source_url(publisher_url)
            release_started = time.perf_counter()
            release_reason_code = None
            detailed_listing = getattr(self._publisher_verifier, "list_versions_with_diagnostics", None)
            if callable(detailed_listing):
                official_versions, release_reason_code, detailed_source_url = detailed_listing(publisher_url)
                release_source_url = detailed_source_url or release_source_url
            else:
                official_versions = self._publisher_verifier.list_versions(publisher_url)
                if official_versions is None:
                    release_reason_code = (
                        "publisher_url_missing" if not publisher_url
                        else "publisher_url_unsupported" if not release_source_url
                        else "official_release_unavailable"
                    )
            self._report_diagnostic_step(
                diagnostic_callback,
                step="official_release_version_lookup",
                source="official_developer_release",
                status="SUCCESS" if official_versions else "FALLBACK",
                started_at=release_started,
                fields={
                    **step_context,
                    "candidate_name": _localized_value(default_locale, "PackageName"),
                    "selected_version": fallback_version,
                    "fallback_source": "microsoft-winget-source2+microsoft-winget-pkgs",
                    "release_url": release_source_url,
                    "source_url": release_api_url,
                    "reason_code": release_reason_code,
                    "version_source": (
                        "official_developer_release"
                        if official_versions
                        else "signed_winget_catalog_fallback"
                    ),
                },
            )
            if official_versions:
                # Official developer releases are the primary version source.
                # A selected version still needs its exact WinGet manifest.
                versions = tuple(official_versions[-MAX_AVAILABLE_VERSIONS:])
                return DiscoveryResponse(
                    status="VERSION_REQUIRED",
                    package_id=normalized_id,
                    available_versions=versions,
                    manifest_versions=(fallback_version,),
                    official_versions=versions,
                )
            versions = (fallback_version,)
            return DiscoveryResponse(
                status="VERSION_REQUIRED",
                package_id=normalized_id,
                available_versions=versions,
                manifest_versions=versions,
                official_versions=None,
            )
        versions = (version,)
        commit_sha = self._run_diagnostic_step(
            diagnostic_callback,
            step="commit_resolution",
            source="microsoft-winget-pkgs",
            operation=self._get_latest_commit_sha,
            fields=step_context,
        )
        manifest_source_url = self._manifest_source_url(commit_sha, manifest_root, version)
        try:
            documents = self._run_diagnostic_step(
                diagnostic_callback,
                step="selected_manifest_fetch",
                source="microsoft-winget-pkgs",
                operation=lambda: self._read_manifest_documents(
                    normalized_id, version, commit_sha, manifest_root,
                ),
                fields={**step_context, "manifest_url": manifest_source_url},
            )
        except DiscoveryUnavailable as exc:
            if (
                exc.failure_code not in {"winget_source_rate_limited", "winget_source_forbidden", "upstream_http_error"}
                or self._signed_manifest_fallback is None
            ):
                raise
            manifest_source_url, documents = self._get_signed_manifest_documents(
                normalized_id, version, diagnostic_callback, step_context,
            )

        # This exact-action proposal approves one Package ID/version only.
        # Do not allow WinGet to add undeclared-by-the-approval dependency installs.
        if any(document.get("Dependencies") for _, _, document in documents):
            raise DiscoveryUnavailable(
                "package manifests with additional package dependencies are not eligible for exact single-package approval"
            )

        package_docs = [
            document
            for _, _, document in documents
            if "PackageIdentifier" in document and "DefaultLocale" in document
        ]
        installer_docs = [
            document
            for _, _, document in documents
            if "Installers" in document
        ]
        locale_docs = [
            document
            for _, _, document in documents
            if "PackageLocale" in document
        ]
        default_locale_docs = [
            document
            for document in locale_docs
            if document.get("ManifestType") == "defaultLocale"
        ]
        if (
            len(package_docs) != 1
            or len(installer_docs) != 1
            or len(default_locale_docs) != 1
        ):
            raise DiscoveryUnavailable(
                "manifest set did not contain exactly one version, installer and default locale document"
            )

        package_doc = package_docs[0]
        installer_doc = installer_docs[0]
        default_locale_doc = default_locale_docs[0]
        if (
            package_doc.get("ManifestType") != "version"
            or installer_doc.get("ManifestType") != "installer"
            or any(
                document.get("PackageIdentifier") != normalized_id
                or document.get("PackageVersion") != version
                for _, _, document in documents
            )
        ):
            raise DiscoveryUnavailable("manifest identity, type or version did not match the requested package")
        expected_file_names = {
            "version": f"{normalized_id}.yaml",
            "installer": f"{normalized_id}.installer.yaml",
        }
        for name, _, document in documents:
            manifest_type = document.get("ManifestType")
            if manifest_type in expected_file_names:
                if name != expected_file_names[manifest_type]:
                    raise DiscoveryUnavailable("manifest filename did not match its declared type")
            elif manifest_type in {"defaultLocale", "locale"}:
                locale = document.get("PackageLocale")
                if (
                    not isinstance(locale, str)
                    or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", locale)
                    or name != f"{normalized_id}.locale.{locale}.yaml"
                ):
                    raise DiscoveryUnavailable("locale manifest filename did not match its locale")
            else:
                raise DiscoveryUnavailable("manifest contained an unsupported document type")

        manifest_versions = {
            document.get("ManifestVersion")
            for _, _, document in documents
        }
        manifest_version = next(iter(manifest_versions)) if len(manifest_versions) == 1 else None
        version_parts = manifest_version.split(".") if isinstance(manifest_version, str) else []
        if (
            len(version_parts) != 3
            or len(manifest_version) > 32
            or any(
                not part.isascii() or not part.isdigit() or len(part) > 8
                for part in version_parts
            )
        ):
            raise DiscoveryUnavailable("manifest schema versions were missing or inconsistent")

        default_locale = package_doc.get("DefaultLocale")
        if (
            not isinstance(default_locale, str)
            or not default_locale.strip()
            or default_locale_doc.get("PackageLocale") != default_locale
        ):
            raise DiscoveryUnavailable("manifest default locale did not match its locale document")
        package_name = _localized_value(default_locale_doc, "PackageName")
        publisher = _localized_value(default_locale_doc, "Publisher")
        if not package_name or not publisher:
            raise DiscoveryUnavailable("default locale did not contain a package name and publisher")

        installers = installer_doc.get("Installers")
        if not isinstance(installers, list):
            raise DiscoveryUnavailable("installer list was invalid")
        installer_facts = [
            item for item in installers if isinstance(item, dict)
        ]
        installer_selection_started = time.perf_counter()
        available_scopes = tuple(sorted({
            raw_scope.lower()
            for item in installer_facts
            for raw_scope in [item.get("Scope", installer_doc.get("Scope"))]
            if isinstance(raw_scope, str)
            and raw_scope.lower() in {"user", "machine"}
            and item.get("Architecture") == architecture
        }))
        matching = [
            item
            for item in installer_facts
            if item.get("Architecture") == architecture
            and isinstance(item.get("Scope", installer_doc.get("Scope")), str)
            and item.get("Scope", installer_doc.get("Scope")).lower() == scope
        ]
        if not matching and available_scopes:
            self._report_diagnostic_step(
                diagnostic_callback,
                step="installer_selection",
                source="microsoft-winget-pkgs",
                status="SCOPE_REQUIRED",
                started_at=installer_selection_started,
                fields={
                    **step_context,
                    "selected_version": version,
                    "installer_matching_count": 0,
                    "installer_architectures": ",".join(sorted({
                        item.get("Architecture")
                        for item in installer_facts
                        if isinstance(item.get("Architecture"), str)
                    })),
                    "installer_scopes": ",".join(available_scopes),
                },
            )
            return DiscoveryResponse(
                status="SCOPE_REQUIRED",
                package_id=normalized_id,
                available_versions=(version,),
                manifest_versions=(version,),
                candidate=None,
                available_scopes=available_scopes,
            )
        if not matching:
            available_architectures = sorted({
                item.get("Architecture")
                for item in installer_facts
                if isinstance(item.get("Architecture"), str)
            })
            available_scopes = sorted({
                item.get("Scope", installer_doc.get("Scope"))
                for item in installer_facts
                if isinstance(item.get("Scope", installer_doc.get("Scope")), str)
            })
            self._report_diagnostic_step(
                diagnostic_callback,
                step="installer_selection",
                source="microsoft-winget-pkgs",
                status="FAILED",
                started_at=installer_selection_started,
                fields={
                    **step_context,
                    "selected_version": version,
                    "reason_code": "installer_not_found",
                    "installer_matching_count": 0,
                    "installer_architectures": ",".join(available_architectures),
                    "installer_scopes": ",".join(available_scopes),
                },
            )
            raise DiscoveryUnavailable(
                "manifest does not contain an installer for the requested architecture and scope",
                failure_code="installer_not_found",
                diagnostic_fields={
                    "requested_architecture": architecture,
                    "requested_scope": scope,
                    "installer_matching_count": 0,
                    "installer_architectures": ",".join(available_architectures),
                    "installer_scopes": ",".join(available_scopes),
                },
            )
        self._report_diagnostic_step(
            diagnostic_callback,
            step="installer_selection",
            source="microsoft-winget-pkgs",
            status="SUCCESS",
            started_at=installer_selection_started,
            fields={
                **step_context,
                "selected_version": version,
                "installer_matching_count": len(matching),
            },
        )
        # Match WinGet's documented default installer-type preference:
        # MSIX, MSI/WiX/Burn, Nullsoft/Inno/EXE, then portable. Keep
        # manifest order as the deterministic tie-breaker within a tier.
        installer = min(
            enumerate(matching),
            key=lambda entry: (
                _winget_installer_type_priority(entry[1], installer_doc),
                entry[0],
            ),
        )[1]
        if installer.get("Dependencies"):
            raise DiscoveryUnavailable(
                "selected installer dependencies are not eligible for exact single-package approval"
            )
        installer_url = installer.get("InstallerUrl")
        installer_hash = installer.get("InstallerSha256")
        installer_type = installer.get("InstallerType") or installer_doc.get("InstallerType")
        switches = installer.get("InstallerSwitches")
        root_switches = installer_doc.get("InstallerSwitches")

        def read_switch(name: str) -> str | None:
            value = switches.get(name) if isinstance(switches, dict) else None
            if value is None:
                value = root_switches.get(name) if isinstance(root_switches, dict) else None
            if value is not None and (
                not isinstance(value, str)
                or not value.strip()
                or any(ord(char) < 0x20 for char in value)
            ):
                raise DiscoveryUnavailable(
                    f"installer {name} switch was invalid",
                    failure_code="installer_switch_invalid",
                    diagnostic_fields={"switch_name": name},
                )
            return value

        silent_switch = read_switch("Silent")
        silent_with_progress_switch = read_switch("SilentWithProgress")
        custom_switch = read_switch("Custom")
        success_codes = installer.get("InstallerSuccessCodes")
        if success_codes is None:
            success_codes = installer_doc.get("InstallerSuccessCodes")
        if success_codes is None:
            success_codes = []
        if (
            not isinstance(success_codes, list)
            or len(success_codes) > 16
            or any(
                type(code) is not int
                or code == 0
                or not -2147483648 <= code <= 4294967295
                for code in success_codes
            )
            or len(set(success_codes)) != len(success_codes)
        ):
            raise DiscoveryUnavailable(
                "installer success-code list was invalid",
                failure_code="installer_success_codes_invalid",
            )
        domain = _validate_installer_url(installer_url)
        if not isinstance(installer_hash, str) or not SHA256_PATTERN.fullmatch(installer_hash):
            raise DiscoveryUnavailable("installer SHA-256 was missing or invalid")
        if not isinstance(installer_type, str) or not installer_type.strip():
            raise DiscoveryUnavailable("installer type was missing")

        manifest_hash = hashlib.sha256()
        for name, raw, _ in documents:
            manifest_hash.update(name.encode("utf-8"))
            manifest_hash.update(b"\0")
            manifest_hash.update(raw)
            manifest_hash.update(b"\0")

        source_url = manifest_source_url
        # This is optional release-metadata corroboration only. Unsupported
        # PublisherUrl formats remain NOT_CHECKED with a reason code; the
        # pre-approval staging path separately requires hash, Authenticode,
        # and signer-identity matching to the exact manifest Publisher.
        publisher_url_value = default_locale_doc.get("PublisherUrl")
        publisher_url = (
            publisher_url_value.strip()
            if isinstance(publisher_url_value, str) and publisher_url_value.strip()
            else None
        )
        release_started = time.perf_counter()
        publisher_check = self._publisher_verifier.verify(
            publisher_url=publisher_url,
            version=version,
            installer_url=installer_url,
            installer_sha256=installer_hash.lower(),
        )
        self._report_diagnostic_step(
            diagnostic_callback,
            step="publisher_release_verification",
            source="official_developer_release",
            status=(
                "SUCCESS" if publisher_check.status == "VERIFIED"
                else "MISMATCH" if publisher_check.status == "MISMATCH"
                else "FALLBACK"
            ),
            started_at=release_started,
            fields={
                **step_context,
                "selected_version": version,
                "manifest_url": source_url,
                "release_url": publisher_check.official_release_url
                or self._publisher_release_source_url(publisher_url),
                "source_url": self._publisher_release_api_source_url(publisher_url, version),
                "fallback_source": "microsoft-winget-source2+microsoft-winget-pkgs",
                "reason_code": publisher_check.reason_code,
                "installer_evidence_source": (
                    "official_developer_release"
                    if publisher_check.status == "VERIFIED"
                    else "winget_manifest_fallback"
                ),
            },
        )
        # An unavailable optional vendor release endpoint is NOT_CHECKED with
        # its reason preserved; signer identity is still required at staging.
        if publisher_check.status == "UNAVAILABLE":
            publisher_check = publisher_check.model_copy(update={"status": "NOT_CHECKED"})

        candidate_installer_url = installer_url
        candidate_installer_sha256 = installer_hash.lower()
        if publisher_check.status == "VERIFIED":
            if (
                publisher_check.official_version != version
                or publisher_check.official_installer_url != installer_url
                or publisher_check.official_asset_sha256 != installer_hash.lower()
            ):
                raise DiscoveryUnavailable(
                    "official release evidence did not prove the exact manifest installer",
                    failure_code="official_release_manifest_mismatch",
                )
            candidate_installer_url = publisher_check.official_installer_url
            candidate_installer_sha256 = publisher_check.official_asset_sha256
            domain = _validate_installer_url(candidate_installer_url)

        limitations = ["installer_authenticode_signature_not_yet_verified"]
        if publisher_check.status == "NOT_CHECKED":
            limitations.append("publisher_official_source_not_yet_cross_checked")
        elif publisher_check.status == "MISMATCH":
            limitations.append("publisher_official_release_mismatch")
        elif publisher_check.status == "UNAVAILABLE":
            limitations.append("publisher_official_release_check_unavailable")

        candidate = InstallerCandidate(
            package_id=normalized_id,
            package_name=package_name,
            publisher=publisher,
            version=version,
            architecture=architecture,
            scope=scope,
            installer_type=_normalize_installer_type(installer_type, candidate_installer_url),
            installer_technology=installer_type.strip().casefold(),
            installer_silent_switch=silent_switch,
            installer_silent_with_progress_switch=silent_with_progress_switch,
            installer_custom_switch=custom_switch,
            installer_success_codes=tuple(success_codes),
            installer_url=candidate_installer_url,
            installer_domain=domain,
            installer_sha256=candidate_installer_sha256,
            manifest_sha256=manifest_hash.hexdigest(),
            repository_commit=commit_sha,
            manifest_source_url=source_url,
            checked_at=self._clock(),
            publisher_url=publisher_url,
            publisher_verification=publisher_check.status,
            publisher_check_reason_code=publisher_check.reason_code,
            official_version=publisher_check.official_version,
            official_release_url=publisher_check.official_release_url,
            official_asset_sha256=publisher_check.official_asset_sha256,
            official_asset_id=publisher_check.official_asset_id,
            limitations=tuple(limitations),
        )
        response_status = {
            "MISMATCH": "SOURCE_MISMATCH",
            "UNAVAILABLE": "SOURCE_CHECK_UNAVAILABLE",
        }.get(publisher_check.status, "CONDITIONAL")
        return DiscoveryResponse(
            status=response_status,
            package_id=normalized_id,
            available_versions=versions[-MAX_AVAILABLE_VERSIONS:],
            candidate=candidate,
            available_scopes=available_scopes,
        )

    @staticmethod
    def _manifest_source_url(commit_sha: str, manifest_root: str, version: str) -> str:
        return (
            f"{WINGET_COMMIT_WEB_ORIGIN}/{WINGET_REPOSITORY}/tree/"
            f"{commit_sha}/{manifest_root}/{version}"
        )

    def _publisher_release_source_url(
        self,
        publisher_url: str | None,
        version: str | None = None,
    ) -> str | None:
        source_url = getattr(self._publisher_verifier, "release_source_url", None)
        return source_url(publisher_url, version) if callable(source_url) else None

    def _publisher_release_api_source_url(
        self,
        publisher_url: str | None,
        version: str | None = None,
    ) -> str | None:
        source_url = getattr(self._publisher_verifier, "release_api_source_url", None)
        return source_url(publisher_url, version) if callable(source_url) else None

    @staticmethod
    def _report_diagnostic_step(
        callback: Callable[[dict[str, Any]], None] | None,
        *,
        step: str,
        source: str,
        status: str,
        started_at: float,
        fields: dict[str, Any],
    ) -> None:
        if callback is None:
            return
        event = {
            "step": step,
            "source": source,
            "status": status,
            "duration_ms": max(0, round((time.perf_counter() - started_at) * 1000)),
            **fields,
        }
        try:
            callback(event)
        except Exception:  # noqa: BLE001 - optional diagnostics must not alter discovery outcomes
            return

    def _run_diagnostic_step(
        self,
        callback: Callable[[dict[str, Any]], None] | None,
        *,
        step: str,
        source: str,
        operation: Callable[[], Any],
        fields: dict[str, Any],
    ) -> Any:
        started_at = time.perf_counter()
        try:
            result = operation()
        except DiscoveryNotFound:
            self._report_diagnostic_step(
                callback,
                step=step,
                source=source,
                status="FAILED",
                started_at=started_at,
                fields={**fields, "reason_code": "package_not_found"},
            )
            raise
        except DiscoveryUnavailable as exc:
            allowed_reasons = {
                "winget_source_rate_limited", "winget_source_forbidden", "upstream_http_error",
                "trusted_fallback_unavailable", "installer_not_found",
                "official_release_manifest_mismatch", "source_unavailable", "response_too_large",
                "installer_switch_invalid", "installer_success_codes_invalid",
            }
            reason_code = exc.failure_code if exc.failure_code in allowed_reasons else "source_unavailable"
            self._report_diagnostic_step(
                callback,
                step=step,
                source=source,
                status="UNAVAILABLE",
                started_at=started_at,
                fields={**fields, "reason_code": reason_code},
            )
            raise
        self._report_diagnostic_step(
            callback,
            step=step,
            source=source,
            status="SUCCESS",
            started_at=started_at,
            fields=fields,
        )
        return result

    def _get_fallback_latest_version(self, package_id: str) -> str:
        if self._fallback_latest_version is None:
            raise DiscoveryUnavailable(
                "signed WinGet catalog fallback is unavailable",
                failure_code="trusted_fallback_unavailable",
            )
        try:
            version = self._fallback_latest_version(package_id)
        except RuntimeError:
            raise DiscoveryUnavailable(
                "signed WinGet catalog fallback is unavailable",
                failure_code="trusted_fallback_unavailable",
            ) from None
        if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
            raise DiscoveryNotFound("package has no safe version in the signed WinGet catalog")
        return version

    def _get_signed_manifest_documents(
        self,
        package_id: str,
        version: str,
        callback: Callable[[dict[str, Any]], None] | None,
        step_context: dict[str, Any],
    ) -> tuple[str, list[tuple[str, bytes, dict[str, Any]]]]:
        if self._signed_manifest_fallback is None:
            commit_sha = self._get_latest_commit_sha()
            root = _manifest_package_path(package_id)
            source_url = self._manifest_source_url(commit_sha, root, version)
            documents = self._read_manifest_documents(package_id, version, commit_sha, root)
            return source_url, documents
        started_at = time.perf_counter()
        try:
            source_url, merged = self._signed_manifest_fallback(package_id, version)
            if not isinstance(merged, dict):
                raise TypeError("invalid signed catalog manifest")
            package_locale = merged.get("PackageLocale")
            localizations = merged.get("Localization")
            if not isinstance(package_locale, str) or not package_locale.strip():
                raise ValueError("merged manifest localization is missing")
            locale = None
            if isinstance(localizations, list):
                locale = next(
                    (
                        item for item in localizations
                        if isinstance(item, dict) and item.get("PackageLocale") == package_locale
                    ),
                    None,
                )
            if locale is None:
                if merged.get("PackageName") and merged.get("Publisher"):
                    locale = {
                        key: merged[key]
                        for key in ("PackageLocale", "PackageName", "Publisher", "PublisherUrl")
                        if key in merged
                    }
                else:
                    raise ValueError("merged manifest default locale is missing")
            common = {
                "PackageIdentifier": merged.get("PackageIdentifier"),
                "PackageVersion": merged.get("PackageVersion"),
                "ManifestVersion": merged.get("ManifestVersion"),
            }
            version_doc = {
                **common,
                "ManifestType": "version",
                "DefaultLocale": package_locale,
            }
            installer_doc = {
                **common,
                "ManifestType": "installer",
                "Installers": merged.get("Installers"),
                "InstallerType": merged.get("InstallerType"),
                "InstallerSwitches": merged.get("InstallerSwitches"),
                "InstallerSuccessCodes": merged.get("InstallerSuccessCodes"),
            }
            if "Scope" in merged:
                installer_doc["Scope"] = merged["Scope"]
            if "Dependencies" in merged:
                installer_doc["Dependencies"] = merged["Dependencies"]
            locale_doc = {**common, **locale, "ManifestType": "defaultLocale"}
            normalized = []
            for name, document in (
                (f"{package_id}.yaml", version_doc),
                (f"{package_id}.installer.yaml", installer_doc),
                (f"{package_id}.locale.{package_locale}.yaml", locale_doc),
            ):
                raw = yaml.safe_dump(document, allow_unicode=True, sort_keys=True).encode("utf-8")
                normalized.append((name, raw, document))
            self._report_diagnostic_step(
                callback,
                step="signed_catalog_manifest_fetch",
                source="microsoft-winget-source2",
                status="SUCCESS",
                started_at=started_at,
                fields={
                    **step_context,
                    "selected_version": version,
                    "manifest_url": source_url,
                    "version_source": "signed_winget_catalog_fallback",
                    "installer_evidence_source": "winget_manifest_fallback",
                },
            )
            return source_url, normalized
        except DiscoveryUnavailable:
            raise
        except Exception:  # noqa: BLE001 - source fallback errors become a bounded fail-closed result
            self._report_diagnostic_step(
                callback,
                step="signed_catalog_manifest_fetch",
                source="microsoft-winget-source2",
                status="UNAVAILABLE",
                started_at=started_at,
                fields={
                    **step_context,
                    "selected_version": version,
                    "reason_code": "trusted_fallback_unavailable",
                },
            )
            raise DiscoveryUnavailable(
                "trusted WinGet CDN manifest fallback is unavailable",
                failure_code="trusted_fallback_unavailable",
            ) from None

    def _get_latest_commit_sha(self) -> str:
        raw = self._read_response_bytes(
            WINGET_COMMITS_ATOM_URL,
            max_bytes=MAX_ATOM_BYTES,
            expected_content_type="application/atom+xml",
        )
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise DiscoveryUnavailable("source revision feed contained prohibited XML declarations")
        try:
            feed = ET.fromstring(raw)
        except ET.ParseError:
            raise DiscoveryUnavailable("source revision feed was invalid") from None
        namespace = "{http://www.w3.org/2005/Atom}"
        entry = feed.find(f"{namespace}entry")
        commit_id = entry.findtext(f"{namespace}id") if entry is not None else None
        match = re.fullmatch(
            r"tag:github\.com,2008:Grit::Commit/([0-9a-f]{40})",
            commit_id or "",
        )
        if match is None:
            raise DiscoveryUnavailable("source revision response was invalid")
        commit_sha = match.group(1)
        link = entry.find(f"{namespace}link") if entry is not None else None
        if link is None or link.attrib.get("href") != (
            f"{WINGET_COMMIT_WEB_ORIGIN}/microsoft/winget-pkgs/commit/{commit_sha}"
        ):
            raise DiscoveryUnavailable("source revision link was invalid")
        return commit_sha

    def _read_manifest_documents(
        self,
        package_id: str,
        version: str,
        commit_sha: str,
        manifest_root: str,
    ) -> list[tuple[str, bytes, dict[str, Any]]]:
        base = (
            f"{WINGET_RAW_ORIGIN}/microsoft/winget-pkgs/"
            f"{commit_sha}/{manifest_root}/{version}"
        )
        version_name = f"{package_id}.yaml"
        version_raw = self._read_response_bytes(
            f"{base}/{version_name}",
            max_bytes=MAX_RESPONSE_BYTES,
            expected_content_type=None,
        )
        version_doc = self._parse_manifest_document(version_name, version_raw)
        if (
            version_doc.get("ManifestType") != "version"
            or version_doc.get("PackageIdentifier") != package_id
            or version_doc.get("PackageVersion") != version
        ):
            raise DiscoveryUnavailable("version manifest identity did not match the requested package")
        locale = version_doc.get("DefaultLocale")
        if (
            not isinstance(locale, str)
            or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", locale)
        ):
            raise DiscoveryUnavailable("version manifest default locale was invalid")
        filenames = (
            version_name,
            f"{package_id}.installer.yaml",
            f"{package_id}.locale.{locale}.yaml",
        )
        documents: list[tuple[str, bytes, dict[str, Any]]] = [
            (version_name, version_raw, version_doc)
        ]
        for filename in filenames[1:]:
            raw = self._read_response_bytes(
                f"{base}/{filename}",
                max_bytes=MAX_RESPONSE_BYTES,
                expected_content_type=None,
            )
            documents.append((filename, raw, self._parse_manifest_document(filename, raw)))
        return documents

    @staticmethod
    def _parse_manifest_document(filename: str, raw: bytes) -> dict[str, Any]:
        if len(raw) > MAX_RESPONSE_BYTES:
            raise DiscoveryUnavailable(
                "manifest document exceeded its size limit",
                failure_code="response_too_large",
                diagnostic_fields={"manifest_filename": filename},
            )
        try:
            if any(isinstance(token, (AliasToken, AnchorToken)) for token in yaml.scan(raw)):
                raise DiscoveryUnavailable("YAML anchors and aliases are not accepted")
            document = yaml.safe_load(raw)
        except yaml.YAMLError:
            raise DiscoveryUnavailable("manifest content could not be parsed safely") from None
        if not isinstance(document, dict):
            raise DiscoveryUnavailable("manifest document must be a YAML mapping")
        return document

    def _read_response_bytes(
        self,
        url: str,
        *,
        max_bytes: int,
        expected_content_type: str | None,
    ) -> bytes:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 443)
            or parsed.hostname not in {
                "github.com",
                "raw.githubusercontent.com",
            }
        ):
            raise DiscoveryUnavailable("manifest source URL was outside the approved hosts")
        response = None
        try:
            response = self._http_get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=(3.05, 10),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code == 404:
                raise DiscoveryNotFound(
                    "package or version was not found in the pinned WinGet source",
                    upstream_status=404,
                )
            if response.status_code != 200:
                failure_code = (
                    "winget_source_rate_limited"
                    if response.status_code == 429
                    else "winget_source_forbidden"
                    if response.status_code == 403
                    else "upstream_http_error"
                )
                raise DiscoveryUnavailable(
                    "pinned WinGet source returned an unsuccessful response",
                    upstream_status=response.status_code,
                    failure_code=failure_code,
                )
            if expected_content_type is not None:
                content_type = getattr(response, "headers", {}).get("Content-Type", "")
                if not isinstance(content_type, str) or not content_type.casefold().startswith(
                    expected_content_type.casefold()
                ):
                    raise DiscoveryUnavailable("pinned WinGet source content type was invalid")
            content_length = getattr(response, "headers", {}).get("Content-Length")
            if content_length is not None:
                try:
                    if int(content_length) > max_bytes:
                        raise DiscoveryUnavailable("pinned WinGet source exceeded its size limit")
                except ValueError:
                    raise DiscoveryUnavailable("pinned WinGet source length was invalid") from None
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise DiscoveryUnavailable(
                        "pinned WinGet source exceeded its size limit",
                        failure_code="response_too_large",
                    )
                chunks.append(chunk)
            return b"".join(chunks)
        except (DiscoveryNotFound, DiscoveryUnavailable):
            raise
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            raise DiscoveryUnavailable("pinned WinGet source could not be read safely") from None
        finally:
            if response is not None:
                close = getattr(response, "close", None)
                if callable(close):
                    close()


def _version_sort_key(value: str) -> tuple[tuple[int, int | str], ...]:
    """Sort dotted/alphanumeric versions by numeric components, not lexically."""
    parts = re.split(r"(\d+)", value.casefold())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
        if part
    )


def _manifest_package_path(package_id: str) -> str:
    segments = package_id.split(".")
    publisher, package_segments = segments[0], segments[1:]
    return "/".join(
        ("manifests", publisher[0].lower(), publisher, *package_segments)
    )


def _validate_package_id(value: str) -> str:
    if not isinstance(value, str) or not PACKAGE_ID_PATTERN.fullmatch(value):
        raise ValueError("package identifier is invalid")
    segments = value.split(".")
    if not 2 <= len(segments) <= 4 or any(
        not segment or len(segment) > 32 for segment in segments
    ):
        raise ValueError("package identifier must contain two to four valid segments")
    return value


def _validate_installer_url(value: Any) -> str:
    if not isinstance(value, str):
        raise DiscoveryUnavailable("installer URL was missing")
    parsed = urlsplit(value)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise DiscoveryUnavailable("installer URL must be an absolute HTTPS URL")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address is not None or parsed.hostname.lower() in {"localhost", "localhost.localdomain"}:
        raise DiscoveryUnavailable("installer URL must not target an IP address or localhost")
    return parsed.hostname.lower()


def _localized_value(document: dict[str, Any], key: str) -> str | None:
    value = document.get(key)
    return value if isinstance(value, str) and value.strip() else None


def _utc_now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()
