"""Tests for the signed Microsoft WinGet source2 catalog search."""

import hashlib
import io
import sqlite3
import zipfile

import pytest
import yaml

from agent_backend.software_catalog import (
    EXPECTED_PACKAGE_NAME,
    EXPECTED_PUBLISHER,
    WINGET_SOURCE2_URL,
    CatalogUnavailable,
    MicrosoftWinGetCatalogIndex,
    _matches_expected_publisher_subject,
)


def build_catalog_msix(*, publisher=EXPECTED_PUBLISHER, include_required_columns=True):
    database = sqlite3.connect(":memory:")
    if include_required_columns:
        database.execute(
            "CREATE TABLE packages (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "moniker TEXT, latest_version TEXT NOT NULL)"
        )
        database.executemany(
            "INSERT INTO packages VALUES (?, ?, ?, ?)",
            [
                ("DBeaver.DBeaver.Community", "DBeaver Community Edition", "dbeaver", "25.3.0"),
                ("DBeaverCorp.DBeaverEnterpriseEdition", "DBeaver Enterprise Edition", None, "25.3.0"),
                ("Mozilla.Firefox", "Mozilla Firefox", "firefox", "145.0"),
            ],
        )
    else:
        database.execute("CREATE TABLE packages (id TEXT, name TEXT)")
    database_bytes = database.serialize()
    database.close()

    manifest = (
        '<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">'
        f'<Identity Name="{EXPECTED_PACKAGE_NAME}" Publisher="{publisher}" Version="1.0.0.0" />'
        "</Package>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AppxManifest.xml", manifest)
        archive.writestr("AppxBlockMap.xml", "<BlockMap />")
        archive.writestr("AppxSignature.p7x", b"PKCX-test-signature")
        archive.writestr("Public/index.db", database_bytes)
    return output.getvalue()


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.status_code = status_code
        self.headers = {"Content-Length": str(len(body))}
        self.body = body
        self.closed = False

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset : offset + chunk_size]

    def close(self):
        self.closed = True


class FakeSource:
    def __init__(self, body=None, status_code=200):
        self.body = body if body is not None else build_catalog_msix()
        self.status_code = status_code
        self.calls = []
        self.responses = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = FakeResponse(self.body, self.status_code)
        self.responses.append(response)
        return response


class AcceptSignature:
    def __init__(self, accepted=True):
        self.accepted = accepted
        self.paths = []

    def verify(self, path):
        self.paths.append(path)
        return self.accepted


class AcceptSignatureWithIdentity:
    def verify_and_get_signer_identity(self, path):
        assert path.is_file()
        return True, EXPECTED_PUBLISHER, "d" * 64


class TamperDuringSignatureCheck(AcceptSignature):
    def verify(self, path):
        self.paths.append(path)
        path.write_bytes(b"tampered after trust check")
        return True


def make_index(source, verifier=None):
    return MicrosoftWinGetCatalogIndex(
        http_get=source.get,
        signature_verifier=verifier or AcceptSignature(),
    )


def test_catalog_search_resolves_product_name_without_ai_or_winget_cli():
    source = FakeSource()
    verifier = AcceptSignature()
    result = make_index(source, verifier).search("DBeaver")

    assert [candidate.package_id for candidate in result.candidates] == [
        "DBeaver.DBeaver.Community",
        "DBeaverCorp.DBeaverEnterpriseEdition",
    ]
    assert result.candidates[0].name == "DBeaver Community Edition"
    assert result.candidates[0].latest_version == "25.3.0"
    assert result.source == "microsoft-winget-source2"
    assert len(result.source_sha256) == 64
    assert source.calls[0][0] == WINGET_SOURCE2_URL
    assert source.calls[0][1]["allow_redirects"] is False
    assert source.responses[0].closed is True
    assert verifier.paths and not verifier.paths[0].exists()


def test_catalog_exact_package_lookup_returns_signed_version_hint():
    index = make_index(FakeSource())

    candidate = index.find_by_id("mozilla.firefox")

    assert candidate is not None
    assert candidate.package_id == "Mozilla.Firefox"
    assert candidate.latest_version == "145.0"


def test_catalog_exact_package_lookup_does_not_return_prefix_or_fuzzy_matches():
    index = make_index(FakeSource())

    assert index.find_by_id("Mozilla.Firefox.Beta") is None


def test_catalog_search_matches_all_words_in_natural_product_name():
    result = make_index(FakeSource()).search("DBeaver Community")

    assert [candidate.package_id for candidate in result.candidates] == [
        "DBeaver.DBeaver.Community",
    ]
    assert result.candidates[0].name == "DBeaver Community Edition"


def test_catalog_search_is_case_and_word_order_insensitive():
    result = make_index(FakeSource()).search("community dBeAvEr")

    assert [candidate.package_id for candidate in result.candidates] == [
        "DBeaver.DBeaver.Community",
    ]


def test_catalog_search_requires_every_query_word():
    result = make_index(FakeSource()).search("DBeaver Enterprise")

    assert [candidate.package_id for candidate in result.candidates] == [
        "DBeaverCorp.DBeaverEnterpriseEdition",
    ]


def test_catalog_index_is_cached_between_searches():
    source = FakeSource()
    index = make_index(source)

    first = index.search("DBeaver")
    second = index.search("Firefox")

    assert len(first.candidates) == 2
    assert len(second.candidates) == 1
    assert second.candidates[0].package_id == "Mozilla.Firefox"
    assert len(source.calls) == 1


def test_catalog_search_uses_bound_sql_parameters():
    result = make_index(FakeSource()).search("' OR 1=1 --")
    assert result.candidates == ()


def test_loaded_catalog_connection_is_read_only():
    index = make_index(FakeSource())
    index.search("DBeaver")

    with pytest.raises(sqlite3.OperationalError):
        index._connection.execute("DELETE FROM packages")


def test_catalog_signature_failure_blocks_search():
    with pytest.raises(CatalogUnavailable):
        make_index(FakeSource(), AcceptSignature(accepted=False)).search("DBeaver")


def test_catalog_changed_after_signature_validation_is_rejected():
    with pytest.raises(CatalogUnavailable):
        make_index(FakeSource(), TamperDuringSignatureCheck()).search("DBeaver")


def test_catalog_wrong_publisher_is_rejected_after_signature_check():
    body = build_catalog_msix(publisher="CN=Untrusted Publisher")
    with pytest.raises(CatalogUnavailable):
        make_index(FakeSource(body), AcceptSignature()).search("DBeaver")


def test_catalog_rejects_unrecognized_sqlite_schema():
    body = build_catalog_msix(include_required_columns=False)
    with pytest.raises(CatalogUnavailable):
        make_index(FakeSource(body), AcceptSignature()).search("DBeaver")


def test_catalog_download_does_not_follow_redirects():
    source = FakeSource(status_code=302)
    with pytest.raises(CatalogUnavailable):
        make_index(source).search("DBeaver")
    assert source.calls[0][1]["allow_redirects"] is False
    assert source.responses[0].closed is True


@pytest.mark.parametrize("query", ["", " ", "x", "\u0000bad", "a" * 129])
def test_catalog_rejects_invalid_queries_before_network(query):
    source = FakeSource()
    with pytest.raises(ValueError):
        make_index(source).search(query)
    assert source.calls == []


def test_catalog_retains_certificate_fingerprint_from_verified_signer():
    index = make_index(FakeSource(), AcceptSignatureWithIdentity())
    index.search("DBeaver")

    assert index.source_signer_subject == EXPECTED_PUBLISHER
    assert index.source_signer_sha256 == "d" * 64


def test_catalog_rejects_trusted_but_unexpected_signer_identity():
    class WrongPublisherSignature:
        def verify_and_get_signer_identity(self, path):
            assert path.is_file()
            return True, "CN=Other Trusted Publisher, O=Other Trusted Publisher", "e" * 64

    with pytest.raises(CatalogUnavailable, match="expected Microsoft publisher"):
        make_index(FakeSource(), WrongPublisherSignature()).search("DBeaver")


@pytest.mark.parametrize(
    "subject,expected",
    [
        (EXPECTED_PUBLISHER, True),
        (EXPECTED_PUBLISHER + ", SERIALNUMBER=12345", True),
        ("CN=Other Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US", False),
        ("CN=Microsoft Corporation, O=Other Corporation, L=Redmond, S=Washington, C=US", False),
        (EXPECTED_PUBLISHER + ", O=Other Corporation", False),
        ("CN=Microsoft Corporation, O=Microsoft Corporation", False),
    ],
)
def test_expected_microsoft_publisher_subject_is_attribute_pinned(subject, expected):
    assert _matches_expected_publisher_subject(subject) is expected


def _build_manifest_catalog_fixture(
    *,
    package_id="Acme.Editor",
    version="25.3.0",
    relative_path="manifests/a/Acme/Editor/25.3.0/abcd",
    version_data_bytes=None,
    manifest_bytes=None,
    manifest_hash_override=None,
    version_data_hash_override=None,
):
    if manifest_bytes is None:
        manifest_bytes = yaml.safe_dump({
            "ManifestType": "merged",
            "ManifestVersion": "1.6.0",
            "PackageIdentifier": package_id,
            "PackageVersion": version,
            "PackageLocale": "en-US",
            "PackageName": "Acme Editor",
            "Publisher": "Acme Inc",
            "Installers": [{
                "Architecture": "x64",
                "Scope": "user",
                "InstallerType": "exe",
                "InstallerUrl": "https://downloads.acme.example/editor.exe",
                "InstallerSha256": "b" * 64,
            }],
        }).encode("utf-8")
    manifest_sha256 = manifest_hash_override or hashlib.sha256(manifest_bytes).hexdigest()
    if version_data_bytes is None:
        version_data_bytes = yaml.safe_dump({
            "vD": [{"v": version, "rP": relative_path, "s256H": manifest_sha256}],
        }).encode("utf-8")
    compressed_version_data = b"mszip-compressed-" + version_data_bytes
    version_data_digest = version_data_hash_override or hashlib.sha256(compressed_version_data).digest()

    database = sqlite3.connect(":memory:")
    database.execute(
        "CREATE TABLE packages (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "moniker TEXT, latest_version TEXT NOT NULL, hash BLOB)"
    )
    database.execute(
        "INSERT INTO packages VALUES (?, ?, ?, ?, ?)",
        (package_id, "Acme Editor", "acme", version, version_data_digest),
    )
    database_bytes = database.serialize()
    database.close()

    manifest = (
        '<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">'
        f'<Identity Name="{EXPECTED_PACKAGE_NAME}" Publisher="{EXPECTED_PUBLISHER}" Version="1.0.0.0" />'
        "</Package>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AppxManifest.xml", manifest)
        archive.writestr("AppxBlockMap.xml", "<BlockMap />")
        archive.writestr("AppxSignature.p7x", b"PKCX-test-signature")
        archive.writestr("Public/index.db", database_bytes)
    msix_bytes = output.getvalue()

    version_data_url = (
        f"https://cdn.winget.microsoft.com/cache/packages/{package_id}/"
        f"{version_data_digest.hex()[:8]}/versionData.mszyml"
    )
    manifest_url = f"https://cdn.winget.microsoft.com/cache/{relative_path}"
    routes = {
        WINGET_SOURCE2_URL: msix_bytes,
        version_data_url: compressed_version_data,
        manifest_url: manifest_bytes,
    }
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        if url not in routes:
            return FakeResponse(b"", status_code=404)
        return FakeResponse(routes[url], status_code=200)

    return fake_get, calls, version_data_bytes, manifest_url


def test_get_manifest_document_verifies_signed_hashes_and_returns_merged_doc(monkeypatch):
    fake_get, calls, version_data_bytes, manifest_url = _build_manifest_catalog_fixture()
    monkeypatch.setattr(
        MicrosoftWinGetCatalogIndex,
        "_decompress_mszip",
        staticmethod(lambda payload: version_data_bytes),
    )
    index = MicrosoftWinGetCatalogIndex(
        http_get=fake_get,
        signature_verifier=AcceptSignatureWithIdentity(),
    )

    url, document = index.get_manifest_document("acme.editor", "25.3.0")

    assert url == manifest_url
    assert document["PackageIdentifier"] == "Acme.Editor"
    assert document["PackageVersion"] == "25.3.0"
    assert all(kwargs["allow_redirects"] is False for _, kwargs in calls)


def test_get_manifest_document_rejects_tampered_manifest_hash(monkeypatch):
    fake_get, _calls, version_data_bytes, _url = _build_manifest_catalog_fixture(
        manifest_hash_override="f" * 64,
    )
    monkeypatch.setattr(
        MicrosoftWinGetCatalogIndex,
        "_decompress_mszip",
        staticmethod(lambda payload: version_data_bytes),
    )
    index = MicrosoftWinGetCatalogIndex(
        http_get=fake_get,
        signature_verifier=AcceptSignatureWithIdentity(),
    )

    with pytest.raises(CatalogUnavailable, match="failed its signed-index hash check"):
        index.get_manifest_document("Acme.Editor", "25.3.0")


def test_get_manifest_document_rejects_yaml_aliases(monkeypatch):
    fake_get, _calls, version_data_bytes, _url = _build_manifest_catalog_fixture(
        manifest_bytes=(
            b"ManifestType: merged\n"
            b"PackageIdentifier: Acme.Editor\n"
            b"PackageVersion: 25.3.0\n"
            b"Anchor: &a x\n"
            b"Alias: *a\n"
        ),
    )
    monkeypatch.setattr(
        MicrosoftWinGetCatalogIndex,
        "_decompress_mszip",
        staticmethod(lambda payload: version_data_bytes),
    )
    index = MicrosoftWinGetCatalogIndex(
        http_get=fake_get,
        signature_verifier=AcceptSignatureWithIdentity(),
    )

    with pytest.raises(CatalogUnavailable, match="could not be parsed safely"):
        index.get_manifest_document("Acme.Editor", "25.3.0")


@pytest.mark.parametrize(
    "relative_path",
    [
        "manifests/a/Acme/../Evil/25.3.0/abcd",
        "other/a/Acme/Editor/25.3.0/abcd",
        "manifests/a/Acme/Editor/25.3.0/nothex",
    ],
)
def test_get_manifest_document_rejects_unsafe_relative_paths(monkeypatch, relative_path):
    fake_get, _calls, version_data_bytes, _url = _build_manifest_catalog_fixture(
        relative_path=relative_path,
    )
    monkeypatch.setattr(
        MicrosoftWinGetCatalogIndex,
        "_decompress_mszip",
        staticmethod(lambda payload: version_data_bytes),
    )
    index = MicrosoftWinGetCatalogIndex(
        http_get=fake_get,
        signature_verifier=AcceptSignatureWithIdentity(),
    )

    with pytest.raises(CatalogUnavailable, match="safe manifest reference"):
        index.get_manifest_document("Acme.Editor", "25.3.0")
