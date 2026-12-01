"""Security and contract tests for read-only secondary discovery."""
import json

import pytest

from agent_backend.secondary_software_discovery import (
    NpmDiscovery,
    ScoopDiscovery,
    SecondaryDiscoveryError,
)


class Response:
    def __init__(self, payload, *, status=200, content_type="application/json"):
        self.status_code = status
        self.headers = {"Content-Type": content_type}
        self.body = json.dumps(payload).encode()
        self.closed = False

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset:offset + chunk_size]

    def close(self):
        self.closed = True


class Source:
    def __init__(self, payload, **response_kwargs):
        self.response = Response(payload, **response_kwargs)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_scoop_search_uses_only_fixed_official_bucket_and_returns_conditional_metadata():
    source = Source([
        {"name": "vscode.json", "type": "file"},
        {"name": "vscodium.json", "type": "file"},
        {"name": "7zip.json", "type": "file"},
    ])
    results = ScoopDiscovery(http_get=source.get).search("vscode")
    assert [item.source_id for item in results] == ["vscode"]
    assert results[0].status == "CONDITIONAL"
    assert results[0].version == "UNKNOWN"
    assert "not_install_authorized" in results[0].limitations
    assert source.calls[0][0] == (
        "https://api.github.com/repos/ScoopInstaller/Main/contents/bucket"
    )
    assert source.calls[0][1]["allow_redirects"] is False
    assert source.response.closed


def test_npm_is_blocked_without_explicit_node_intent_and_does_not_call_registry():
    source = Source({"objects": []})
    with pytest.raises(SecondaryDiscoveryError, match="npm_requires_explicit_node_intent"):
        NpmDiscovery(http_get=source.get).search("typescript")
    assert source.calls == []


def test_npm_search_preserves_exact_package_version_and_integrity_as_conditional():
    source = Source({"objects": [{
        "package": {
            "name": "@types/node",
            "version": "22.1.0",
            "description": "Node.js type definitions",
            "links": {
                "homepage": "https://example.invalid",
                "repository": "https://github.com/DefinitelyTyped/DefinitelyTyped",
            },
            "dist": {"integrity": "sha512-example"},
        }
    }]})
    results = NpmDiscovery(http_get=source.get).search(
        "node types", explicit_node_intent=True
    )
    assert len(results) == 1
    assert results[0].source_id == "@types/node"
    assert results[0].version == "22.1.0"
    assert results[0].integrity == "sha512-example"
    assert results[0].publisher is None
    assert results[0].status == "CONDITIONAL"
    assert results[0].homepage == "https://example.invalid"
    assert source.calls[0][0].startswith("https://registry.npmjs.org/-/v1/search?")
    assert source.calls[0][1]["allow_redirects"] is False


@pytest.mark.parametrize("status,content_type,payload", [
    (503, "application/json", {}),
    (200, "text/html", {}),
    (200, "application/json", {"unexpected": []}),
])
def test_scoop_fails_closed_for_upstream_errors_and_invalid_response(status, content_type, payload):
    source = Source(payload, status=status, content_type=content_type)
    with pytest.raises(SecondaryDiscoveryError):
        ScoopDiscovery(http_get=source.get).search("editor")


def test_arbitrary_user_query_is_not_interpreted_as_a_url_or_source():
    source = Source({"objects": []})
    with pytest.raises(SecondaryDiscoveryError, match="query_invalid"):
        NpmDiscovery(http_get=source.get).search("https://evil.example", explicit_node_intent=True)
    assert source.calls == []
