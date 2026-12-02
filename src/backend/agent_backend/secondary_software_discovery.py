"""Read-only, bounded secondary software discovery adapters.

This module never invokes package managers, downloads artifacts, or executes manifests.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

import requests
from pydantic import BaseModel, ConfigDict

MAX_QUERY = 80
MAX_RESULTS = 10
MAX_BODY = 512_000
TIMEOUT = (3.05, 8)
USER_AGENT = "ai-agent-pc-automation-discovery/1.0"
NPM_ORIGIN = "https://registry.npmjs.org"
GITHUB_API = "https://api.github.com"
SCOOP_REPOSITORY = "ScoopInstaller/Main"
PACKAGE_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._-]{0,213}/)?[a-z0-9][a-z0-9._-]{0,213}$")


class SecondaryDiscoveryError(RuntimeError):
    """A source failed validation or bounded retrieval."""

    _FAILURE_CODES = frozenset({
        "source_http_error",
        "source_content_type_invalid",
        "source_response_too_large",
        "source_json_invalid",
        "scoop_unavailable",
        "scoop_index_invalid",
        "npm_requires_explicit_node_intent",
        "npm_unavailable",
        "npm_response_invalid",
        "query_invalid",
        "limit_invalid",
    })

    def __init__(self, failure_code: str = "secondary_source_error") -> None:
        safe_code = failure_code if failure_code in self._FAILURE_CODES else "secondary_source_error"
        super().__init__(safe_code)
        self.failure_code = safe_code


class DiscoveryCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source: Literal["scoop", "npm"]
    source_id: str
    name: str
    version: str
    description: str | None = None
    source_url: str
    homepage: str | None = None
    repository: str | None = None
    integrity: str | None = None
    publisher: str | None = None
    checked_at: str
    status: Literal["CONDITIONAL"] = "CONDITIONAL"
    limitations: tuple[str, ...]


def _bounded_json(response, *, max_bytes: int = MAX_BODY):
    if response.status_code != 200:
        raise SecondaryDiscoveryError("source_http_error")
    content_type = response.headers.get("Content-Type", "").casefold()
    if "json" not in content_type:
        raise SecondaryDiscoveryError("source_content_type_invalid")
    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=16384):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise SecondaryDiscoveryError("source_response_too_large")
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise SecondaryDiscoveryError("source_json_invalid") from None


class ScoopDiscovery:
    """Search only the fixed official Scoop Main bucket; manifests remain inert data."""

    def __init__(self, *, http_get=None):
        self._get = http_get or requests.get

    def search(self, query: str, *, limit: int = 5) -> tuple[DiscoveryCandidate, ...]:
        query = _validate_query(query)
        limit = _validate_limit(limit)
        url = f"{GITHUB_API}/repos/{SCOOP_REPOSITORY}/contents/bucket"
        response = None
        try:
            response = self._get(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
                                 timeout=TIMEOUT, allow_redirects=False, stream=True)
            payload = _bounded_json(response)
        except requests.RequestException:
            raise SecondaryDiscoveryError("scoop_unavailable") from None
        finally:
            if response is not None:
                response.close()
        if not isinstance(payload, list):
            raise SecondaryDiscoveryError("scoop_index_invalid")
        needle = query.casefold()
        matches = []
        for item in payload:
            path = item.get("name") if isinstance(item, dict) else None
            if (isinstance(path, str) and path.endswith(".json")
                    and needle in path[:-5].casefold()):
                matches.append(path)
                if len(matches) >= limit:
                    break
        checked = datetime.now(UTC).isoformat()
        return tuple(DiscoveryCandidate(
            source="scoop", source_id=path[:-5], name=path[:-5], version="UNKNOWN",
            source_url=f"https://github.com/{SCOOP_REPOSITORY}/blob/master/{quote(path)}",
            checked_at=checked,
            limitations=("manifest_not_fetched", "publisher_not_independently_verified",
                         "version_and_installer_metadata_not_checked", "not_install_authorized"),
        ) for path in matches)


class NpmDiscovery:
    """Search the fixed npm registry only for explicitly requested Node.js tooling."""

    def __init__(self, *, http_get=None):
        self._get = http_get or requests.get

    def search(self, query: str, *, limit: int = 5, explicit_node_intent: bool = False
               ) -> tuple[DiscoveryCandidate, ...]:
        if explicit_node_intent is not True:
            raise SecondaryDiscoveryError("npm_requires_explicit_node_intent")
        query = _validate_query(query)
        limit = _validate_limit(limit)
        url = f"{NPM_ORIGIN}/-/v1/search?text={quote(query, safe='')}&size={limit}"
        response = None
        try:
            response = self._get(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                                 timeout=TIMEOUT, allow_redirects=False, stream=True)
            payload = _bounded_json(response)
        except requests.RequestException:
            raise SecondaryDiscoveryError("npm_unavailable") from None
        finally:
            if response is not None:
                response.close()
        objects = payload.get("objects") if isinstance(payload, dict) else None
        if not isinstance(objects, list):
            raise SecondaryDiscoveryError("npm_response_invalid")
        checked = datetime.now(UTC).isoformat()
        candidates = []
        for entry in objects[:limit]:
            package = entry.get("package") if isinstance(entry, dict) else None
            if not isinstance(package, dict):
                continue
            name = package.get("name")
            version = package.get("version")
            if (not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name)
                    or not isinstance(version, str) or not version or len(version) > 128):
                continue
            links = package.get("links") if isinstance(package.get("links"), dict) else {}
            dist = package.get("dist") if isinstance(package.get("dist"), dict) else {}
            repository = links.get("repository")
            homepage = links.get("homepage")
            integrity = dist.get("integrity")
            candidates.append(DiscoveryCandidate(
                source="npm", source_id=name, name=name, version=version,
                description=package.get("description") if isinstance(package.get("description"), str) else None,
                source_url=f"{NPM_ORIGIN}/{quote(name, safe='@/')}",
                homepage=homepage if isinstance(homepage, str) and homepage.startswith("https://") else None,
                repository=repository if isinstance(repository, str) and repository.startswith("https://") else None,
                integrity=integrity if isinstance(integrity, str) and len(integrity) <= 256 else None,
                publisher=None, checked_at=checked,
                limitations=("registry_metadata_only", "npm_integrity_is_not_authenticode",
                             "lifecycle_scripts_not_inspected_or_executed", "not_install_authorized"),
            ))
        return tuple(candidates)


def _validate_query(query: str) -> str:
    if not isinstance(query, str):
        raise SecondaryDiscoveryError("query_invalid")
    value = " ".join(query.split())
    if (not 2 <= len(value) <= MAX_QUERY or any(ord(char) < 32 for char in value)
            or value.casefold().startswith(("http://", "https://", "ftp://"))):
        raise SecondaryDiscoveryError("query_invalid")
    return value


def _validate_limit(limit: int) -> int:
    if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
        raise SecondaryDiscoveryError("limit_invalid")
    return limit
