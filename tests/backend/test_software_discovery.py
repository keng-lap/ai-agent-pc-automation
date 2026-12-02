"""Tests for read-only, fail-closed WinGet manifest discovery."""

import json
from urllib.parse import urlsplit

import pytest

from agent_backend.software_discovery import (
    DiscoveryNotFound,
    DiscoveryUnavailable,
    WinGetManifestRepository,
)

COMMIT = "a" * 40
PACKAGE_ID = "Acme.Editor"
VERSION = "25.3.0"


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.status_code = status_code
        self._body = payload if isinstance(payload, bytes) else (
            payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
        )
        self.headers = headers or {"Content-Length": str(len(self._body))}

    def iter_content(self, chunk_size):
        yield self._body


def request_path(url):
    return url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0]


class FakeSource:
    def __init__(
        self,
        *,
        bad_scope=False,
        bad_hash=False,
        bad_url=False,
        publisher_url=None,
        package_id=PACKAGE_ID,
        package_name="Acme Editor",
        publisher="Acme Inc",
        version=VERSION,
    ):
        self.calls = []
        self.package_id = package_id
        self.version = version
        package_parts = package_id.split(".")
        self.manifest_folder = f"{package_id[0].lower()}/" + "/".join(package_parts)
        installer = {
            "Architecture": "x64",
            "Scope": "user" if not bad_scope else "machine",
            "InstallerType": "exe",
            "InstallerSwitches": {"Silent": "/S"},
            "InstallerUrl": f"https://github.com/acme/editor/releases/download/{version}/acme-editor-{version}-windows-x86_64.exe",
            "InstallerSha256": "b" * 64,
        }
        if bad_hash:
            installer["InstallerSha256"] = "not-a-hash"
        if bad_url:
            installer["InstallerUrl"] = "http://127.0.0.1/installer.exe"
        self.documents = {
            f"{package_id}.yaml": {
                "PackageIdentifier": package_id,
                "PackageVersion": version,
                "DefaultLocale": "en-US",
                "ManifestType": "version",
                "ManifestVersion": "1.10.0",
            },
            f"{package_id}.locale.en-US.yaml": {
                "PackageIdentifier": package_id,
                "PackageVersion": version,
                "PackageLocale": "en-US",
                "PackageName": package_name,
                "Publisher": publisher,
                **({"PublisherUrl": publisher_url} if publisher_url else {}),
                "ManifestType": "defaultLocale",
                "ManifestVersion": "1.10.0",
            },
            f"{package_id}.installer.yaml": {
                "PackageIdentifier": package_id,
                "PackageVersion": version,
                "ManifestType": "installer",
                "ManifestVersion": "1.10.0",
                "InstallerType": "msi",
                "Installers": [installer],
            },
        }

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        path = request_path(url)
        if path == "microsoft/winget-pkgs/commits/master.atom":
            return FakeResponse(
                f'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                f'<id>tag:github.com,2008:Grit::Commit/{COMMIT}</id>'
                f'<link href="https://github.com/microsoft/winget-pkgs/commit/{COMMIT}"/>'
                "</entry></feed>",
                headers={"Content-Type": "application/atom+xml; charset=utf-8"},
            )
        elif path.startswith("repos/acme/editor/releases/tags/"):
            return FakeResponse({"message": "Not Found"}, status_code=404)
        else:
            filename = path.rsplit("/", 1)[-1]
            document = self.documents[filename]
            raw = json.dumps(document).encode()
            return FakeResponse(raw, headers={"Content-Length": str(len(raw))})


def test_discovery_reads_source_and_returns_conditional_candidate_only():
    source = FakeSource()
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher == "Acme Inc"
    assert result.candidate.installer_domain == "github.com"
    assert result.candidate.installer_sha256 == "b" * 64
    assert result.candidate.publisher_verification == "NOT_CHECKED"
    assert result.candidate.official_version is None
    assert result.candidate.official_asset_id is None
    assert "publisher_official_source_not_yet_cross_checked" in result.candidate.limitations
    assert "installer_authenticode_signature_not_yet_verified" in result.candidate.limitations
    assert all(call[1]["allow_redirects"] is False for call in source.calls)
    assert all("winget.exe" not in call[0] for call in source.calls)
    assert any(
        call[0].startswith("https://raw.githubusercontent.com/microsoft/winget-pkgs/")
        for call in source.calls
    )
    assert not any(
        call[0].startswith("https://api.github.com/repos/microsoft/winget-pkgs/")
        for call in source.calls
    )



def test_generic_github_publisher_release_is_discovered_from_manifest_publisher_url():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get
    diagnostic_events = []

    def with_release(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases/tags/" + VERSION:
            source.calls.append((url, kwargs))
            return FakeResponse({
                "tag_name": VERSION,
                "html_url": "https://github.com/acme/editor/releases/tag/" + VERSION,
                "assets": [{
                    "id": 101,
                    "browser_download_url": (
                        "https://github.com/acme/editor/releases/download/"
                        + VERSION + "/acme-editor-" + VERSION + "-windows-x86_64.exe"
                    ),
                    "digest": "sha256:" + "b" * 64,
                }],
            })
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(http_get=with_release).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
        diagnostic_callback=diagnostic_events.append,
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "VERIFIED"
    assert result.candidate.installer_url.endswith("windows-x86_64.exe")
    assert result.candidate.installer_sha256 == "b" * 64
    assert result.candidate.publisher_url == "https://github.com/acme/editor"
    assert result.candidate.official_version == VERSION
    assert result.candidate.official_asset_sha256 == "b" * 64
    assert result.candidate.official_asset_id == 101
    release_calls = [
        call for call in source.calls
        if "api.github.com/repos/acme/editor/releases/tags/" in call[0]
    ]
    assert len(release_calls) == 1
    assert release_calls[0][1]["allow_redirects"] is False
    verification_event = next(
        event for event in diagnostic_events
        if event["step"] == "publisher_release_verification"
    )
    assert verification_event["source"] == "official_developer_release"
    assert verification_event["status"] == "SUCCESS"
    assert verification_event["installer_evidence_source"] == "official_developer_release"
    assert verification_event["release_url"] == (
        "https://github.com/acme/editor/releases/tag/" + VERSION
    )
    assert verification_event["manifest_url"] == result.candidate.manifest_source_url
    assert verification_event["duration_ms"] >= 0


def test_generic_github_publisher_release_hash_mismatch_fails_closed_for_candidate():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def with_wrong_release_hash(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases/tags/" + VERSION:
            return FakeResponse({
                "tag_name": VERSION,
                "html_url": "https://github.com/acme/editor/releases/tag/" + VERSION,
                "assets": [{
                    "id": 101,
                    "browser_download_url": (
                        "https://github.com/acme/editor/releases/download/"
                        + VERSION + "/acme-editor-" + VERSION + "-windows-x86_64.exe"
                    ),
                    "digest": "sha256:" + "c" * 64,
                }],
            })
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(http_get=with_wrong_release_hash).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "SOURCE_MISMATCH"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "MISMATCH"


def test_generic_github_release_without_api_digest_remains_optional_not_mismatch():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def release_without_digest(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases/tags/" + VERSION:
            return FakeResponse({
                "tag_name": VERSION,
                "html_url": "https://github.com/acme/editor/releases/tag/" + VERSION,
                "assets": [{
                    "id": 101,
                    "browser_download_url": (
                        "https://github.com/acme/editor/releases/download/"
                        + VERSION + "/acme-editor-" + VERSION + "-windows-x86_64.exe"
                    ),
                }],
            })
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(http_get=release_without_digest).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "NOT_CHECKED"


def test_figma_publisher_url_reports_unsupported_optional_release_check():
    source = FakeSource(
        publisher_url="https://www.figma.com/",
        package_id="Figma.Figma",
        package_name="Figma",
        publisher="Figma, Inc.",
    )
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id="Figma.Figma",
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "NOT_CHECKED"
    assert result.candidate.publisher_check_reason_code == "publisher_url_unsupported"
    assert "publisher_check_reason_code" not in result.candidate.model_dump(mode="json")
    assert not any("api.github.com/repos/acme/editor/" in call[0] for call in source.calls)


def test_unavailable_optional_release_check_has_safe_reason_code():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def unavailable_release(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases/tags/" + VERSION:
            return FakeResponse({}, status_code=503)
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(http_get=unavailable_release).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "NOT_CHECKED"
    assert result.candidate.publisher_check_reason_code == "official_release_unavailable"


@pytest.mark.parametrize("manifest_type", ["nullsoft", "inno", "burn"])
def test_discovery_normalizes_executable_installer_technologies_for_any_package(manifest_type):
    source = FakeSource()
    installer_doc = source.documents["Acme.Editor.installer.yaml"]
    installer_doc["Installers"][0]["InstallerType"] = manifest_type
    installer_doc["Installers"][0]["InstallerUrl"] = "https://downloads.acme.example/editor-setup.exe"

    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.candidate is not None
    assert result.candidate.package_id == PACKAGE_ID
    assert result.candidate.installer_type == "exe"
    assert result.candidate.installer_technology == manifest_type
    assert result.candidate.installer_silent_switch == "/S"


def test_discovery_preserves_custom_switches_and_installer_success_codes():
    source = FakeSource()
    installer = source.documents["Acme.Editor.installer.yaml"]["Installers"][0]
    installer["InstallerType"] = "nullsoft"
    installer["InstallerSwitches"] = {
        "Custom": "/currentuser",
    }
    installer["InstallerSuccessCodes"] = [3010]
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )
    assert result.candidate is not None
    assert result.candidate.installer_technology == "nullsoft"
    assert result.candidate.installer_silent_switch is None
    assert result.candidate.installer_silent_with_progress_switch is None
    assert result.candidate.installer_custom_switch == "/currentuser"
    assert result.candidate.installer_success_codes == (3010,)


def test_discovery_inherits_user_scope_declared_at_installer_manifest_level():
    source = FakeSource()
    installer_doc = source.documents["Acme.Editor.installer.yaml"]
    installer_doc["Scope"] = "user"
    del installer_doc["Installers"][0]["Scope"]
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )
    assert result.candidate is not None
    assert result.candidate.scope == "user"



def test_discovery_reads_raw_yaml_documents_from_a_pinned_commit():
    source = FakeSource()
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )
    assert result.candidate is not None
    assert result.candidate.package_id == PACKAGE_ID
    assert any(COMMIT in call[0] for call in source.calls)


def test_discovery_offers_manifest_versions_when_official_release_source_is_unavailable():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def unavailable_releases(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases":
            return FakeResponse({}, status_code=503)
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(
        http_get=unavailable_releases,
        fallback_latest_version=lambda _package_id: VERSION,
    ).discover(
        package_id=PACKAGE_ID,
        version=None,
        architecture="x64",
    )

    assert result.status == "VERSION_REQUIRED"
    assert result.official_versions is None
    assert result.available_versions == (VERSION,)
    assert result.manifest_versions == (VERSION,)


def test_selected_version_continues_when_optional_official_release_check_is_unavailable():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def unavailable_selected_release(url, **kwargs):
        if request_path(url).startswith("repos/acme/editor/releases/tags/"):
            return FakeResponse({}, status_code=503)
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(http_get=unavailable_selected_release).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.publisher_verification == "NOT_CHECKED"
    assert result.candidate.official_version is None


def test_publisher_release_versions_are_primary_and_intersect_with_installable_manifest_versions():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    original_get = source.get

    def with_release_list(url, **kwargs):
        if request_path(url) == "repos/acme/editor/releases":
            source.calls.append((url, kwargs))
            return FakeResponse([
                {"tag_name": "26.0.0", "draft": False, "prerelease": False},
                {"tag_name": VERSION, "draft": False, "prerelease": False},
                {"tag_name": "27.0.0-beta", "draft": False, "prerelease": True},
                {"tag_name": "28.0.0", "draft": True, "prerelease": False},
            ])
        return original_get(url, **kwargs)

    result = WinGetManifestRepository(
        http_get=with_release_list,
        fallback_latest_version=lambda _package_id: VERSION,
    ).discover(
        package_id=PACKAGE_ID,
        version=None,
        architecture="x64",
    )

    assert result.status == "VERSION_REQUIRED"
    assert result.manifest_versions == (VERSION,)
    assert result.official_versions == (VERSION, "26.0.0")
    assert result.available_versions == result.official_versions
    publisher_list_calls = [
        call for call in source.calls
        if "api.github.com/repos/acme/editor/releases?per_page=100" in call[0]
    ]
    assert len(publisher_list_calls) == 1


def test_discovery_requires_explicit_version_and_never_guesses_latest():
    source = FakeSource()
    result = WinGetManifestRepository(
        http_get=source.get,
        fallback_latest_version=lambda _package_id: VERSION,
    ).discover(
        package_id=PACKAGE_ID,
        version=None,
        architecture="x64",
    )

    assert result.status == "VERSION_REQUIRED"
    assert result.candidate is None
    assert result.available_versions == (VERSION,)
    assert result.manifest_versions == (VERSION,)
    assert result.official_versions is None


@pytest.mark.parametrize(
    "source",
    [
        FakeSource(bad_hash=True),
        FakeSource(bad_url=True),
    ],
)
def test_discovery_fails_closed_on_unsafe_or_incomplete_installer(source):
    with pytest.raises(DiscoveryUnavailable):
        WinGetManifestRepository(http_get=source.get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


def test_discovery_inherits_root_level_silent_switch_for_selected_installer():
    source = FakeSource()
    installer_doc = source.documents["Acme.Editor.installer.yaml"]
    installer_doc["InstallerSwitches"] = {"Silent": "/S"}
    del installer_doc["Installers"][0]["InstallerSwitches"]
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )
    assert result.candidate is not None
    assert result.candidate.installer_silent_switch == "/S"


def test_discovery_rejects_selected_installer_dependencies_not_in_exact_approval():
    source = FakeSource()
    source.documents["Acme.Editor.installer.yaml"]["Installers"][0]["Dependencies"] = {
        "PackageDependencies": [{"PackageIdentifier": "Microsoft.VCRedist.2015+.x64"}]
    }

    with pytest.raises(DiscoveryUnavailable, match="selected installer dependencies"):
        WinGetManifestRepository(http_get=source.get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


def test_discovery_rejects_package_dependencies_not_in_exact_approval():
    source = FakeSource()
    source.documents["Acme.Editor.installer.yaml"]["Dependencies"] = {
        "PackageDependencies": [{
            "PackageIdentifier": "Microsoft.VCRedist.2015+.x64",
        }]
    }

    with pytest.raises(DiscoveryUnavailable, match="package dependencies"):
        WinGetManifestRepository(http_get=source.get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


def test_manifest_schema_version_with_long_digit_run_is_rejected():
    source = FakeSource()
    original_get = source.get

    def malformed_version_get(url, **kwargs):
        response = original_get(url, **kwargs)
        if url.endswith(".yaml"):
            document = json.loads(response._body)
            document["ManifestVersion"] = ("9" * 100_000) + ".0.0"
            response._body = json.dumps(document).encode()
            response.headers["Content-Length"] = str(len(response._body))
        return response

    with pytest.raises(DiscoveryUnavailable):
        WinGetManifestRepository(http_get=malformed_version_get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


def test_missing_package_is_not_found():
    class MissingSource(FakeSource):
        def get(self, url, **kwargs):
            if request_path(url).endswith(f"/{PACKAGE_ID}.yaml"):
                return FakeResponse({"message": "Not Found"}, status_code=404)
            return super().get(url, **kwargs)

    with pytest.raises(DiscoveryNotFound):
        WinGetManifestRepository(http_get=MissingSource().get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


@pytest.mark.parametrize("package_id", ["", "../evil.pkg", "NoDot", "A..B", "A.B.C.D.E", "a" * 161])
def test_invalid_package_identifiers_are_rejected_before_network(package_id):
    source = FakeSource()
    with pytest.raises(ValueError):
        WinGetManifestRepository(http_get=source.get).discover(
            package_id=package_id,
            version=VERSION,
            architecture="x64",
        )
    assert source.calls == []


def test_repository_requests_are_pinned_to_one_commit_and_fixed_origin():
    source = FakeSource()
    WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    manifest_calls = [
        call for call in source.calls
        if call[0].startswith(
            "https://raw.githubusercontent.com/microsoft/winget-pkgs/"
        )
    ]
    assert manifest_calls
    assert all(call[0].startswith("https://raw.githubusercontent.com/microsoft/winget-pkgs/") for call in manifest_calls)
    assert all(COMMIT in call[0] for call in manifest_calls)
    assert any(call[0] == "https://github.com/microsoft/winget-pkgs/commits/master.atom" for call in source.calls)
    assert not any(call[0].startswith("https://api.github.com/repos/microsoft/winget-pkgs/") for call in source.calls)


def test_official_release_rate_limit_falls_back_to_signed_catalog_and_pinned_manifest():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    release_calls = []

    def rate_limited_release(url, **kwargs):
        if url == "https://api.github.com/repos/acme/editor/releases?per_page=100":
            release_calls.append(url)
            response = FakeResponse({}, status_code=403)
            response.headers = {
                "X-RateLimit-Remaining": "0",
                "Retry-After": "120",
            }
            return response
        return source.get(url, **kwargs)

    diagnostic_events = []
    result = WinGetManifestRepository(
        http_get=rate_limited_release,
        fallback_latest_version=lambda package_id: VERSION if package_id == PACKAGE_ID else None,
    ).discover(
        package_id=PACKAGE_ID,
        version=None,
        architecture="x64",
        diagnostic_callback=diagnostic_events.append,
    )

    assert result.status == "VERSION_REQUIRED"
    assert result.available_versions == (VERSION,)
    assert result.manifest_versions == (VERSION,)
    assert result.official_versions is None
    release_event = next(
        event for event in diagnostic_events
        if event["step"] == "official_release_version_lookup"
    )
    assert release_event["status"] == "FALLBACK"
    assert release_event["reason_code"] == "official_release_rate_limited"
    assert release_event["version_source"] == "signed_winget_catalog_fallback"
    assert release_event["source_url"] == "https://api.github.com/repos/acme/editor/releases"
    assert release_event["duration_ms"] >= 0
    assert len(release_calls) == 1
    assert not any(call[0].startswith("https://api.github.com/repos/microsoft/winget-pkgs/") for call in source.calls)


@pytest.mark.parametrize(
    ("status_code", "failure_code"),
    [(429, "winget_source_rate_limited"), (503, "upstream_http_error")],
)
def test_manifest_raw_source_failure_is_bounded_and_fails_closed(status_code, failure_code):
    calls = []

    def unavailable_raw(url, **kwargs):
        calls.append(url)
        if url.endswith("master.atom"):
            return FakeSource().get(url, **kwargs)
        return FakeResponse(b"", status_code=status_code)

    with pytest.raises(DiscoveryUnavailable) as captured:
        WinGetManifestRepository(http_get=unavailable_raw).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )

    assert captured.value.upstream_status == status_code
    assert captured.value.failure_code == failure_code
    assert len(calls) == 2


def test_missing_pinned_manifest_preserves_upstream_404():
    calls = []

    def missing_manifest(url, **kwargs):
        calls.append(url)
        if url.endswith("master.atom"):
            return FakeSource().get(url, **kwargs)
        return FakeResponse(b"", status_code=404)

    with pytest.raises(DiscoveryNotFound) as captured:
        WinGetManifestRepository(http_get=missing_manifest).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )

    assert captured.value.upstream_status == 404



def test_discovery_reports_safe_scope_choices_without_implicitly_selecting_machine():
    source = FakeSource(bad_scope=True)
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "SCOPE_REQUIRED"
    assert result.candidate is None
    assert result.available_scopes == ("machine",)

def test_version_listing_uses_one_numeric_order_and_limit_for_every_package():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    versions = [f"{major}.0.0" for major in range(1, 26)]
    versions.extend(["26.0.0", "26.1.0", "26.2.5", "26.2.6-beta", "CN"])

    def release_list(url, **kwargs):
        if url.endswith("/releases?per_page=100"):
            return FakeResponse([
                {"tag_name": value, "draft": False, "prerelease": False}
                for value in versions
            ])
        return source.get(url, **kwargs)

    result = WinGetManifestRepository(
        http_get=release_list,
        fallback_latest_version=lambda _package_id: VERSION,
    ).discover(package_id=PACKAGE_ID, version=None, architecture="x64")

    assert result.status == "VERSION_REQUIRED"
    assert len(result.available_versions) == 20
    assert result.available_versions[0] == "10.0.0"
    assert result.available_versions[-1] == "26.2.6-beta"
    assert "CN" not in result.available_versions
    assert result.official_versions == result.available_versions
    assert result.manifest_versions == (VERSION,)



def test_discovery_accepts_manifest_filenames_containing_plus_signs():
    plus_package_id = PACKAGE_ID.replace("Acme", "Acme++")

    class PlusFilenameSource(FakeSource):
        def __init__(self):
            super().__init__()
            self.documents = {
                name.replace("Acme", "Acme++"): {
                    **document,
                    "PackageIdentifier": plus_package_id,
                }
                for name, document in self.documents.items()
            }

        def get(self, url, **kwargs):
            path = request_path(url).replace(
                "/Acme++/Editor",
                "/Acme/Editor",
            )
            if path != request_path(url):
                url = url.replace(
                    "/Acme++/Editor",
                    "/Acme/Editor",
                )
            return super().get(url, **kwargs)

    result = WinGetManifestRepository(
        http_get=PlusFilenameSource().get
    ).discover(
        package_id=plus_package_id,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.package_id == plus_package_id


def test_discovery_rejects_unsafe_default_locale_before_following_manifest_path():
    source = FakeSource()
    source.documents[f"{PACKAGE_ID}.yaml"]["DefaultLocale"] = "../escape"

    with pytest.raises(DiscoveryUnavailable, match="default locale was invalid"):
        WinGetManifestRepository(http_get=source.get).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )
    assert not any("../escape" in url for url, _kwargs in source.calls)

def test_discovery_can_explicitly_enumerate_machine_scope_without_authorizing_installation():
    source = FakeSource(bad_scope=True)
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
        scope="machine",
    )

    assert result.status == "CONDITIONAL"
    assert result.available_scopes == ("machine",)
    assert result.candidate is not None
    assert result.candidate.scope == "machine"

def test_discovery_returns_available_scope_choices_when_user_scope_is_missing():
    source = FakeSource(bad_scope=True)
    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
    )

    assert result.status == "SCOPE_REQUIRED"
    assert result.candidate is None
    assert result.available_scopes == ("machine",)


def test_scope_mismatch_diagnostics_explain_why_no_candidate_was_created():
    events = []
    source = FakeSource(bad_scope=True)

    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
        scope="user",
        diagnostic_callback=events.append,
    )

    assert result.status == "SCOPE_REQUIRED"
    assert result.candidate is None
    selection = next(event for event in events if event["step"] == "installer_selection")
    assert selection["status"] == "SCOPE_REQUIRED"
    assert selection["architecture"] == "x64"
    assert selection["scope"] == "user"
    assert selection["installer_matching_count"] == 0
    assert selection["installer_architectures"] == "x64"
    assert selection["installer_scopes"] == "machine"


def test_discovery_uses_winget_default_installer_type_priority_for_multiple_matches():
    source = FakeSource()
    installer_doc = source.documents["Acme.Editor.installer.yaml"]
    first = installer_doc["Installers"][0]
    first.update({
        "InstallerType": "nullsoft",
        "InstallerUrl": "https://downloads.acme.example/editor-setup.exe",
        "InstallerSha256": "c" * 64,
    })
    second = {
        "Architecture": "x64",
        "Scope": "user",
        "InstallerType": "wix",
        "InstallerUrl": "https://downloads.acme.example/editor-setup.msi",
        "InstallerSha256": "d" * 64,
    }
    installer_doc["Installers"] = [first, second]

    result = WinGetManifestRepository(http_get=source.get).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
        scope="user",
    )

    assert result.candidate is not None
    assert result.candidate.installer_technology == "wix"
    assert result.candidate.installer_type == "msi"
    assert result.candidate.installer_url.endswith("editor-setup.msi")
    assert result.candidate.installer_sha256 == "d" * 64



def test_official_release_rate_limit_does_not_retry_and_uses_signed_fallback():
    source = FakeSource(publisher_url="https://github.com/acme/editor")
    calls = []

    def rate_limited_release(url, **kwargs):
        if "/releases?per_page=100" in url:
            calls.append(url)
            return FakeResponse({}, status_code=403)
        return source.get(url, **kwargs)

    result = WinGetManifestRepository(
        http_get=rate_limited_release,
        fallback_latest_version=lambda _package_id: VERSION,
    ).discover(
        package_id=PACKAGE_ID,
        version=None,
        architecture="x64",
    )
    assert result.available_versions == (VERSION,)
    assert result.official_versions is None
    assert len(calls) == 1


def _rate_limited_raw_manifest_get(source):
    def _get(url, **kwargs):
        if urlsplit(url).hostname == "raw.githubusercontent.com":
            return FakeResponse({}, status_code=429)
        return source.get(url, **kwargs)

    return _get


def test_discovery_falls_back_to_signed_catalog_manifest_on_429():
    source = FakeSource()
    rate_limited_manifest = _rate_limited_raw_manifest_get(source)

    fallback_url = "https://cdn.winget.microsoft.com/cache/manifests/a/Acme/Editor/25.3.0/abcd"
    merged_manifest = {
        "ManifestType": "merged",
        "ManifestVersion": "1.6.0",
        "PackageIdentifier": PACKAGE_ID,
        "PackageVersion": VERSION,
        "PackageLocale": "en-US",
        "PackageName": "Acme Editor",
        "Publisher": "Acme Inc",
        "Scope": "user",
        "Installers": [{
            "Architecture": "x64",
            "InstallerType": "exe",
            "InstallerSwitches": {"Silent": "/S"},
            "InstallerUrl": f"https://github.com/acme/editor/releases/download/{VERSION}/acme-editor-{VERSION}-windows-x86_64.exe",
            "InstallerSha256": "b" * 64,
        }],
    }
    events = []

    result = WinGetManifestRepository(
        http_get=rate_limited_manifest,
        signed_manifest_fallback=lambda _pkg, _ver: (fallback_url, merged_manifest),
    ).discover(
        package_id=PACKAGE_ID,
        version=VERSION,
        architecture="x64",
        diagnostic_callback=events.append,
    )

    assert result.status == "CONDITIONAL"
    assert result.candidate is not None
    assert result.candidate.repository_commit == COMMIT
    assert result.candidate.manifest_source_url == fallback_url
    assert result.candidate.scope == "user"
    assert any(
        ev["step"] == "signed_catalog_manifest_fetch" and ev["status"] == "SUCCESS"
        for ev in events
    )


def test_discovery_rejects_root_dependencies_in_signed_catalog_fallback():
    source = FakeSource()
    rate_limited_manifest = _rate_limited_raw_manifest_get(source)

    merged_manifest = {
        "ManifestType": "merged",
        "ManifestVersion": "1.6.0",
        "PackageIdentifier": PACKAGE_ID,
        "PackageVersion": VERSION,
        "PackageLocale": "en-US",
        "PackageName": "Acme Editor",
        "Publisher": "Acme Inc",
        "Dependencies": {"PackageDependencies": [{"PackageIdentifier": "Extra.Dep"}]},
        "Installers": [{
            "Architecture": "x64",
            "Scope": "user",
            "InstallerType": "exe",
            "InstallerUrl": f"https://github.com/acme/editor/releases/download/{VERSION}/acme-editor-{VERSION}-windows-x86_64.exe",
            "InstallerSha256": "b" * 64,
        }],
    }

    with pytest.raises(DiscoveryUnavailable, match="additional package dependencies"):
        WinGetManifestRepository(
            http_get=rate_limited_manifest,
            signed_manifest_fallback=lambda _pkg, _ver: (
                "https://cdn.winget.microsoft.com/cache/manifests/a/Acme/Editor/25.3.0/abcd",
                merged_manifest,
            ),
        ).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )


def test_discovery_fails_closed_when_commit_resolution_is_rate_limited():
    def rate_limited_atom(url, **kwargs):
        return FakeResponse({}, status_code=429)

    with pytest.raises(DiscoveryUnavailable) as exc_info:
        WinGetManifestRepository(
            http_get=rate_limited_atom,
            signed_manifest_fallback=lambda _pkg, _ver: ("https://cdn.winget.microsoft.com/cache/x", {}),
        ).discover(
            package_id=PACKAGE_ID,
            version=VERSION,
            architecture="x64",
        )

    assert exc_info.value.failure_code == "winget_source_rate_limited"
