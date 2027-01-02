"""Runtime-toggleable, privacy-conscious diagnostics primitives."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import traceback
import unicodedata
from contextvars import ContextVar, Token
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from .platform_storage import create_platform_secure_storage

logger = logging.getLogger("agent_backend.runtime_diagnostics")
_lock = threading.RLock()
_enabled = False
_capture_session_id: str | None = None
_store_lock = threading.RLock()
_store: RuntimeDiagnosticsStore | None = None
_workflow_context: ContextVar[str] = ContextVar(
    "runtime_diagnostics_workflow_id", default="unknown"
)
_tax_invoice_name_trace_context: ContextVar[tuple[str, int] | None] = ContextVar(
    "tax_invoice_name_trace_context", default=None
)
_PUBLISHER_REASON_CODES = {
    "publisher_url_missing",
    "publisher_url_unsupported",
    "official_release_unavailable",
    "official_release_no_stable_versions",
}
_MULTI_SOURCE_REASON_CODES = {
    "catalog_no_matches",
    "scoop_no_matches",
    "npm_no_matches",
    "secondary_sources_unavailable",
    "some_secondary_sources_unavailable_no_matches",
    "no_queried_source_matches",
    "explicit_node_intent_required",
    "source_http_error",
    "source_content_type_invalid",
    "source_response_too_large",
    "source_json_invalid",
    "scoop_unavailable",
    "scoop_index_invalid",
    "npm_unavailable",
    "npm_response_invalid",
    "secondary_source_error",
}
_MANIFEST_REASON_CODES = {
    "winget_source_rate_limited",
    "winget_source_forbidden",
    "upstream_http_error",
    "trusted_fallback_unavailable",
    "official_release_rate_limited",
    "official_release_forbidden",
    "official_release_unavailable",
    "publisher_url_unsupported",
    "publisher_url_missing",
    "installer_not_found",
    "official_release_manifest_mismatch",
    "manifest_identity_mismatch",
    "manifest_invalid",
    "package_not_found",
    "source_unavailable",
    "response_too_large",
    "installer_switch_invalid",
    "installer_success_codes_invalid",
    "no_installer_matches_requested_architecture_and_scope",
    "package_or_version_not_found",
    "trusted_source_unavailable",
}
_EVENT_FIELD_ALLOWLIST: dict[str, dict[str, set[Any] | type]] = {
    **{
        f"PUBLISHER_{status}": {
            "check_scope": {"official_release_metadata"},
            "reason_code": _PUBLISHER_REASON_CODES | {None},
        }
        for status in ("NOT_CHECKED", "VERIFIED", "MISMATCH", "UNAVAILABLE")
    },
    "UNINSTALL_EXECUTION_COMPLETED": {
        "package_id": str,
        "execution_outcome": {
            "EXITED_ZERO", "EXITED_NONZERO", "TIMED_OUT", "CANCELLED",
            "EXIT_CODE_UNAVAILABLE", "LAUNCH_OR_CONTAINMENT_ERROR",
        },
        "exit_code": int,
        "winget_error_hresult": {"0x8A150030"},
        "winget_error_name": {"APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED"},
        "winget_error_description": {"WinGet failed while running the package uninstall command."},
        "timed_out": bool,
        "cancelled": bool,
        "error_type": {"OSError", "WinGetUninstallExecutionError"},
    },
    "UNINSTALL_POSTCHECK_COMPLETED": {
        "package_id": str,
        "verification_attempts": int,
        "verification_result": {"PRESENT", "ABSENT", "UNKNOWN"},
    },
    "INSTALLER_VERIFICATION_COMPLETED": {
        "manifest_sha256_verified": {True},
        "authenticode_chain_verified": {True},
        "publisher_identity_matched": {True},
        "signer_fingerprint_bound": {True},
    },
    "MULTI_SOURCE_DISCOVERY_COMPLETED": {
        "query": str,
        "status": {"WINGET_CANDIDATES", "SECONDARY_CANDIDATES", "NO_CANDIDATES"},
        "candidate_count": int,
        "primary_source": {"microsoft-winget-source2"},
        "fallback_source": {None, "scoop+npm"},
        "fallback_attempted": bool,
        "no_candidates_reason": _MULTI_SOURCE_REASON_CODES | {None},
        "duration_ms": int,
    },
    "MULTI_SOURCE_PRIMARY_UNAVAILABLE": {
        "query": str,
        "source": {"microsoft-winget-source2"},
        "failure_code": {"catalog_unavailable"},
        "duration_ms": int,
    },
    "MULTI_SOURCE_SOURCE_COMPLETED": {
        "query": str,
        "source": {"microsoft-winget-source2", "scoop", "npm"},
        "status": {"MATCHES", "NO_MATCHES", "UNAVAILABLE", "SKIPPED"},
        "reason_code": _MULTI_SOURCE_REASON_CODES | {None},
        "candidate_count": int,
        "duration_ms": int,
    },
    "MULTI_SOURCE_CANDIDATE": {
        "query": str,
        "source": {"microsoft-winget-source2", "scoop", "npm"},
        "source_id": str,
        "candidate_name": str,
        "candidate_version": str,
        "package_id": str,
        "source_url": str,
    },
    "MANIFEST_DISCOVERY_STEP": {
        "step": {
            "commit_resolution",
            "signed_catalog_version_lookup",
            "signed_catalog_manifest_fetch",
            "pinned_manifest_fetch",
            "official_release_version_lookup",
            "selected_manifest_fetch",
            "publisher_release_verification",
            "installer_selection",
        },
        "source": {
            "microsoft-winget-pkgs",
            "microsoft-winget-source2",
            "official_developer_release",
        },
        "status": {"SUCCESS", "FALLBACK", "NO_MATCHES", "UNAVAILABLE", "MISMATCH", "SCOPE_REQUIRED", "FAILED"},
        "reason_code": _MANIFEST_REASON_CODES | {None},
        "fallback_source": {
            "microsoft-winget-source2+microsoft-winget-pkgs",
        },
        "duration_ms": int,
        "upstream_status": int,
        "package_id": str,
        "candidate_name": str,
        "selected_version": str,
        "architecture": {"x86", "x64", "arm64"},
        "scope": {"user", "machine"},
        "version_source": {"official_developer_release", "signed_winget_catalog_fallback"},
        "installer_evidence_source": {"official_developer_release", "winget_manifest_fallback"},
        "source_url": str,
        "release_url": str,
        "manifest_url": str,
        "installer_matching_count": int,
        "installer_architectures": str,
        "installer_scopes": str,
    },
    "MANIFEST_DISCOVERY_FAILED": {
        "package_id": str,
        "selected_version": str,
        "architecture": {"x86", "x64", "arm64"},
        "scope": {"user", "machine"},
        "source": {"microsoft-winget-pkgs", "microsoft-winget-source2", "official_developer_release"},
        "failure_code": _MANIFEST_REASON_CODES,
        "failure_reason": {
            "no_installer_matches_requested_architecture_and_scope",
            "package_or_version_not_found",
            "trusted_source_unavailable",
        },
        "upstream_status": int,
        "duration_ms": int,
        "installer_matching_count": int,
        "installer_architectures": str,
        "installer_scopes": str,
    },
    "TAX_INVOICE_DOCUMENT_DIAG": {
        "document_index": int,
        "state": {"auto_checked", "needs_review", "sample_pending", "human_verified", "failed", "unsupported", "duplicate", "unknown", "skipped"},
        "review_status": {"AUTO_CHECKED", "NEEDS_REVIEW", "SAMPLE_PENDING", "HUMAN_VERIFIED", "DEFERRED", "REJECTED", None},
        "reader_review_state": {"ready", "needs_review", "unsupported", None},
        "document_kind": {"full_tax_invoice", "simplified_tax_invoice", "debit_note", "credit_note", "unknown", None},
        "extraction_path": {"pdf_text", "ocr", "mixed", None},
        "issue_codes": str,
        "review_reason_codes": str,
        "field_count": int,
        "low_confidence_field_count": int,
        "missing_core_field_count": int,
        "ocr_used": bool,
    },
    "TAX_INVOICE_NAME_MATCH_TRACE": {
        "document_index": int,
        "field_code": {"issuer_name", "recipient_name"},
        "page_number": int,
        "line_count": int,
        "lines_truncated": bool,
        "label_line_indexes": str,
        "name_candidate_line_indexes": str,
        "matched_line_index": int,
        "matched_pattern_index": int,
        "match_status": {"MATCHED", "MATCHED_NEXT_LINE", "NO_LABEL", "LABEL_WITHOUT_VALUE", "NO_PATTERN_MATCH"},
        "confidence_milli": int,
    },
    "TAX_INVOICE_COMPANY_DIAG": {
        "document_index": int,
        "issuer_name_present": bool,
        "recipient_name_present": bool,
        "issuer_tax_id_present": bool,
        "recipient_tax_id_present": bool,
        "company_name_present": bool,
        "tax_id_present": bool,
        "field_count": int,
        "field_name_codes": str,
    },
    "TAX_INVOICE_SCAN_DIAG": {
        "files_seen": int,
        "result_count": int,
        "review_count": int,
        "review_without_issue_count": int,
        "review_without_reason_count": int,
        "state_counts": str,
        "reason_counts": str,
        "identity_field_counts": str,
        "documents_with_any_company_name": int,
        "documents_with_any_tax_id": int,
        "documents_without_company_identity_fields": int,
        "limit_reached": bool,
    },
    "MANIFEST_CANDIDATE": {
        "package_id": str,
        "source_id": str,
        "candidate_name": str,
        "candidate_version": str,
        "architecture": {"x86", "x64", "arm64"},
        "scope": {"user", "machine"},
        "source": {"microsoft-winget-pkgs"},
        "fallback_source": {"microsoft-winget-source2+microsoft-winget-pkgs"},
        "source_url": str,
        "manifest_url": str,
        "release_url": str,
        "version_source": {"official_developer_release", "signed_winget_catalog_fallback"},
        "installer_evidence_source": {"official_developer_release", "winget_manifest_fallback"},
        "publisher_verification": {"NOT_CHECKED", "VERIFIED", "MISMATCH"},
    },
}


def _safe_diagnostic_label(value: str, *, limit: int) -> str | None:
    if not value or len(value) > limit:
        return None
    allowed_punctuation = " ._+@/-:#()[]"
    if any(
        not (unicodedata.category(char)[0] in {"L", "M", "N"} or char in allowed_punctuation)
        for char in value
    ):
        return None
    return value


def _safe_diagnostic_url(value: str) -> str | None:
    if not value or len(value) > 512:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {
            "github.com", "raw.githubusercontent.com", "api.github.com",
            "cdn.winget.microsoft.com", "registry.npmjs.org",
        }
        or parsed.port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith("/")
        or ".." in parsed.path.split("/")
    ):
        return None
    return value


class RuntimeDiagnosticsStore:
    """Append-only bounded event store protected for each database operation."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._adapter = create_platform_secure_storage()

    def _initialize(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS diagnostic_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                event_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS diagnostic_events_archive "
            "(sequence INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, "
            "correlation_id TEXT NOT NULL, event_json TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_diagnostic_correlation "
            "ON diagnostic_events(correlation_id, sequence)"
        )

    def initialize(self) -> None:
        with self._adapter.protect_database(self._path) as lease:
            connection = sqlite3.connect(self._path)
            try:
                self._initialize(connection)
                connection.commit()
                lease.verify()
            finally:
                connection.close()

    def append(self, record: dict[str, Any]) -> None:
        serialized = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        with self._adapter.protect_database(self._path) as lease:
            connection = sqlite3.connect(self._path)
            try:
                self._initialize(connection)
                connection.execute(
                    "INSERT INTO diagnostic_events(occurred_at, correlation_id, event_json) "
                    "VALUES (?, ?, ?)",
                    (record["timestamp"], record["correlation_id"], serialized),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO diagnostic_events_archive "
                    "SELECT sequence, occurred_at, correlation_id, event_json "
                    "FROM diagnostic_events WHERE occurred_at < ?",
                    ((datetime.now(UTC) - timedelta(days=7)).isoformat(),),
                )
                connection.execute(
                    "DELETE FROM diagnostic_events WHERE occurred_at < ?",
                    ((datetime.now(UTC) - timedelta(days=7)).isoformat(),),
                )
                connection.execute(
                    "DELETE FROM diagnostic_events WHERE sequence NOT IN "
                    "(SELECT sequence FROM diagnostic_events ORDER BY sequence DESC LIMIT 20000)"
                )
                connection.commit()
                lease.verify()
            finally:
                connection.close()

    def export_recent(self, limit: int = 5000) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(limit, 20000))
        with self._adapter.protect_database(self._path) as lease:
            connection = sqlite3.connect(self._path)
            try:
                self._initialize(connection)
                rows = connection.execute(
                    "SELECT event_json FROM diagnostic_events "
                    "ORDER BY sequence DESC LIMIT ?",
                    (bounded_limit,),
                ).fetchall()
                lease.verify()
            finally:
                connection.close()
        return [json.loads(row[0]) for row in reversed(rows)]

    def close(self) -> None:
        """Compatibility no-op; each operation releases its protection lease."""


def configure_store(path: Path) -> None:
    """Configure persistent diagnostics storage without making app startup fatal."""
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
            _store = None
        try:
            configured_store = RuntimeDiagnosticsStore(path)
            configured_store.initialize()
            _store = configured_store
        except Exception as exc:  # noqa: BLE001 - storage must fail closed without blocking app startup
            _store = None
            logger.warning(
                "Runtime diagnostics persistence unavailable error_type=%s",
                type(exc).__name__,
            )


def close_store() -> None:
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
            _store = None


def set_workflow_context(workflow_id: str) -> Token[str]:
    return _workflow_context.set(workflow_id[:36])


def reset_workflow_context(token: Token[str]) -> None:
    _workflow_context.reset(token)


def is_enabled() -> bool:
    with _lock:
        return _enabled


def set_enabled(enabled: bool) -> bool:
    global _enabled, _capture_session_id
    with _lock:
        requested = bool(enabled)
        if requested and not _enabled:
            _capture_session_id = str(uuid4())
        _enabled = requested
        return _enabled


def current_capture_session_id() -> str | None:
    with _lock:
        return _capture_session_id


def set_tax_invoice_name_trace_context(
    correlation: str, document_index: int
) -> Token[tuple[str, int] | None]:
    return _tax_invoice_name_trace_context.set((correlation[:36], document_index))


def reset_tax_invoice_name_trace_context(
    token: Token[tuple[str, int] | None],
) -> None:
    _tax_invoice_name_trace_context.reset(token)


def current_tax_invoice_name_trace_context() -> tuple[str, int] | None:
    return _tax_invoice_name_trace_context.get()


def correlation_id(candidate: str | None = None) -> str:
    """Accept only UUID correlation IDs; otherwise create a server-owned ID."""
    if candidate:
        try:
            return str(UUID(candidate))
        except (ValueError, TypeError, AttributeError):
            pass
    return str(uuid4())


def emit_event(
    *,
    event_code: str,
    component: str,
    stage: str,
    correlation: str,
    severity: str = "INFO",
    fields: dict[str, Any] | None = None,
) -> None:
    """Write bounded structured details only while diagnostics are enabled."""
    if not is_enabled():
        return
    safe_fields: dict[str, Any] = {}
    allowlist = _EVENT_FIELD_ALLOWLIST.get(event_code)
    for key, value in (fields or {}).items():
        if allowlist is not None:
            allowed = allowlist.get(key)
            if allowed is None:
                continue
            if isinstance(allowed, set) and (type(value) not in {str, int, float, bool, type(None)} or value not in allowed):
                continue
            if isinstance(allowed, type) and type(value) is not allowed:
                continue
        if key == "query" or key == "candidate_name":
            value = _safe_diagnostic_label(value, limit=120 if key == "candidate_name" else 80)
            if value is None:
                continue
        elif key in {"source_id", "package_id"}:
            if not isinstance(value, str) or not re.fullmatch(r"@?[A-Za-z0-9][A-Za-z0-9._+/@-]{0,159}", value):
                continue
        elif key == "candidate_version" or key == "selected_version":
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,79}", value):
                continue
        elif key in {"source_url", "manifest_url", "release_url"}:
            value = _safe_diagnostic_url(value) if isinstance(value, str) else None
            if value is None:
                continue
        elif (
            (
                key in {"document_index", "page_number", "line_count", "matched_line_index", "matched_pattern_index", "confidence_milli"}
                and (
                    type(value) is not int
                    or (key == "document_index" and not 1 <= value <= 5000)
                    or (key == "page_number" and not 1 <= value <= 30)
                    or (key == "line_count" and not 0 <= value <= 200)
                    or (key == "matched_line_index" and not -1 <= value <= 199)
                    or (key == "matched_pattern_index" and not 0 <= value <= 2)
                    or (key == "confidence_milli" and not 0 <= value <= 1000)
                )
            )
            or (
                key in {"label_line_indexes", "name_candidate_line_indexes"}
                and (
                    not isinstance(value, str)
                    or len(value) > 80
                    or not re.fullmatch(r"(?:[0-9]{1,3}(?:,[0-9]{1,3}){0,19})?", value)
                )
            )
            or (
                key == "exit_code"
                and (type(value) is not int or value < 0 or value > 0xFFFFFFFF)
            )
            or (
                key == "verification_attempts"
                and (type(value) is not int or value < 1 or value > 10)
            )
            or (
                key in {"candidate_count", "duration_ms", "installer_matching_count"}
                and (type(value) is not int or value < 0 or value > 600_000)
            )
        ):
            continue
        normalized_key = key.casefold().replace("-", "_")
        sensitive_markers = (
            "authorization", "cookie", "password", "token", "api_key",
            "secret", "totp", "body",
        )
        if any(marker in normalized_key for marker in sensitive_markers):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            value_limit = 1024 if key == "stack" else 256
            safe_fields[key[:64]] = str(value)[:value_limit] if isinstance(value, str) else value
        elif key in {"available_versions", "official_versions", "manifest_versions", "selectable_versions"} and isinstance(value, (list, tuple)):
            versions = [
                item[:80]
                for item in value[:20]
                if isinstance(item, str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,79}", item)
            ]
            if len(versions) == len(value) and len(value) <= 20:
                safe_fields[key] = versions
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "severity": severity if severity in {"DEBUG", "INFO", "WARNING", "ERROR"} else "INFO",
        "event_code": event_code[:64],
        "component": component[:64],
        "stage": stage[:64],
        "correlation_id": correlation[:36],
        "workflow_id": _workflow_context.get(),
        "capture_session_id": current_capture_session_id(),
        "fields": safe_fields,
    }
    serialized = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
    logger.log(getattr(logging, record["severity"]), "%s", serialized)
    with _store_lock:
        if _store is not None:
            try:
                _store.append(record)
            except Exception as exc:  # noqa: BLE001 - keep basic error logging if diagnostics persistence fails
                logger.error(
                    "Runtime diagnostics persistence failed error_type=%s",
                    type(exc).__name__,
                )


def emit_exception(
    *,
    event_code: str,
    component: str,
    stage: str,
    correlation: str,
    error: BaseException,
    severity: str = "ERROR",
    fields: dict[str, Any] | None = None,
) -> None:
    """Record exception type and bounded frame locations, never exception text."""
    if not is_enabled():
        return
    frames = traceback.extract_tb(error.__traceback__)
    safe_stack = " | ".join(
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
        for frame in frames[-12:]
    )
    safe_fields = dict(fields or {})
    safe_fields["exception_type"] = type(error).__name__
    safe_fields["stack"] = safe_stack
    emit_event(
        event_code=event_code,
        component=component,
        stage=stage,
        correlation=correlation,
        severity=severity,
        fields=safe_fields,
    )


def export_recent_events(limit: int = 5000, session_id: str | None = None) -> list[dict[str, Any]]:
    with _store_lock:
        if _store is None:
            return []
        events = _store.export_recent(limit)
    if session_id is None:
        return events
    return [event for event in events if event.get("capture_session_id") == session_id]


def store_available() -> bool:
    with _store_lock:
        return _store is not None
