"""Export sanitized runtime diagnostic events for explicit GitHub publishing."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src" / "backend"))

from agent_backend.config import load_settings
from agent_backend.runtime_diagnostics import RuntimeDiagnosticsStore

ALLOWED_FIELDS = {
    "status_code",
    "intent",
    "status",
    "package_count",
    "upstream_status",
    "failure_code",
    "failure_reason",
    "query",
    "primary_source",
    "fallback_source",
    "fallback_attempted",
    "no_candidates_reason",
    "source",
    "reason_code",
    "source_id",
    "candidate_name",
    "candidate_version",
    "source_url",
    "manifest_url",
    "release_url",
    "version_source",
    "installer_evidence_source",
    "publisher_verification",
    "step",
    "mismatch_fields",
    "installer_type",
    "manifest_listing_item_count",
    "manifest_named_yaml_count",
    "manifest_yaml_file_count",
    "manifest_listing_summary",
    "duration_ms",
    "route",
    "method",
    "candidate_count",
    "available_version_count",
    "available_versions",
    "selectable_version_count",
    "selectable_versions",
    "manifest_version_count",
    "manifest_versions",
    "official_version_count",
    "official_versions",
    "latest_available_version",
    "selected_version",
    "version_limit",
    "version_sort_strategy",
    "package_id",
    "plan_id",
    "reservation_id",
    "version",
    "scope",
    "state",
    "result_code",
    "exit_code",
    "winget_error_hresult",
    "winget_error_name",
    "winget_error_description",
    "timed_out",
    "cancelled",
    "result",
    "architecture",
    "requested_architecture",
    "requested_scope",
    "installer_matching_count",
    "installer_architectures",
    "installer_scopes",
    "official_version",
    "response_bytes",
    "provider_error_code",
    "exception_type",
    "error_type",
    "execution_outcome",
    "verification_attempts",
    "verification_result",
    "document_index",
    "field_code",
    "page_number",
    "line_count",
    "lines_truncated",
    "label_line_indexes",
    "name_candidate_line_indexes",
    "matched_line_index",
    "matched_pattern_index",
    "match_status",
    "confidence_milli",
    "issuer_name_present",
    "recipient_name_present",
    "issuer_tax_id_present",
    "recipient_tax_id_present",
    "company_name_present",
    "tax_id_present",
    "field_count",
    "field_name_codes",
    "files_seen",
    "result_count",
    "review_count",
    "review_without_issue_count",
    "review_without_reason_count",
    "state_counts",
    "reason_counts",
    "identity_field_counts",
    "documents_with_any_company_name",
    "documents_with_any_tax_id",
    "documents_without_company_identity_fields",
    "limit_reached",
    "review_status",
    "reader_review_state",
    "document_kind",
    "extraction_path",
    "issue_codes",
    "review_reason_codes",
    "low_confidence_field_count",
    "missing_core_field_count",
    "ocr_used",
    "stack",
}

_SAFE_URL = re.compile(
    r"^https://(?:github\.com|raw\.githubusercontent\.com|api\.github\.com|cdn\.winget\.microsoft\.com|registry\.npmjs\.org)/"
    r"[A-Za-z0-9._~!$&'()*+,;=:@%/-]{1,480}$"
)


def _safe_label(value: str, maximum: int) -> bool:
    return (
        0 < len(value) <= maximum
        and all(char.isalnum() or char in " ._+@/-:#()[]" for char in value)
    )


def _safe_source_url(value: str) -> bool:
    if not _SAFE_URL.fullmatch(value):
        return False
    path = value.split("/", 3)[-1]
    return all(segment != ".." for segment in path.split("/"))


def sanitize_event(event: dict[str, Any]) -> dict[str, Any]:
    """Apply a second allowlist pass before any event leaves the local machine."""
    fields = event.get("fields")
    safe_fields = {}
    if isinstance(fields, dict):
        for key, value in fields.items():
            if key not in ALLOWED_FIELDS:
                continue
            if event.get("event_code") == "TAX_INVOICE_COMPANY_DIAG":
                if key in {
                    "issuer_name_present", "recipient_name_present",
                    "issuer_tax_id_present", "recipient_tax_id_present",
                    "company_name_present", "tax_id_present",
                } and type(value) is not bool:
                    continue
                if key == "field_count" and (
                    type(value) is not int or not 0 <= value <= 100
                ):
                    continue
                if key == "field_name_codes" and (
                    not isinstance(value, str) or len(value) > 256
                    or not re.fullmatch(r"(?:[a-z][a-z0-9_]{0,63}(?:;[a-z][a-z0-9_]{0,63}){0,29})?", value)
                ):
                    continue
            if event.get("event_code") == "TAX_INVOICE_SCAN_DIAG":
                count_fields = {
                    "files_seen", "result_count", "review_count",
                    "review_without_issue_count", "review_without_reason_count",
                    "documents_with_any_company_name", "documents_with_any_tax_id",
                    "documents_without_company_identity_fields",
                }
                if key in count_fields and (
                    type(value) is not int or not 0 <= value <= 5000
                ):
                    continue
                if key == "limit_reached" and type(value) is not bool:
                    continue
                if key in {"state_counts", "identity_field_counts"} and (
                    not isinstance(value, str) or len(value) > 256
                    or not re.fullmatch(r"(?:[a-z][a-z0-9_]{0,63}=[0-9]{1,5}(?:;[a-z][a-z0-9_]{0,63}=[0-9]{1,5}){0,29})?", value)
                ):
                    continue
                if key == "reason_counts" and (
                    not isinstance(value, str) or len(value) > 2048
                    or not re.fullmatch(r"(?:[a-z][a-z0-9_,:]{0,159}=[0-9]{1,5}(?:;[a-z][a-z0-9_,:]{0,159}=[0-9]{1,5}){0,19})?", value)
                ):
                    continue
            if event.get("event_code") == "TAX_INVOICE_DOCUMENT_DIAG":
                if key in {"field_count", "low_confidence_field_count", "missing_core_field_count"} and (
                    type(value) is not int or not 0 <= value <= 100
                ):
                    continue
                if key == "ocr_used" and type(value) is not bool:
                    continue
                if key in {"issue_codes", "review_reason_codes"} and (
                    not isinstance(value, str) or len(value) > 2048
                    or not re.fullmatch(r"(?:[a-z][a-z0-9_,:]{0,159}(?:;[a-z][a-z0-9_,:]{0,159}){0,29})?", value)
                ):
                    continue
            if event.get("event_code") == "TAX_INVOICE_NAME_MATCH_TRACE":
                if key == "field_code" and (
                    not isinstance(value, str) or value not in {"issuer_name", "recipient_name"}
                ):
                    continue
                if key == "match_status" and (not isinstance(value, str) or value not in {
                    "MATCHED", "MATCHED_NEXT_LINE", "NO_LABEL", "LABEL_WITHOUT_VALUE", "NO_PATTERN_MATCH"
                }):
                    continue
                if key == "lines_truncated" and type(value) is not bool:
                    continue
                if key in {"document_index", "page_number", "line_count", "matched_line_index", "matched_pattern_index", "confidence_milli"}:
                    bounds = {
                        "document_index": (1, 5000), "page_number": (1, 30),
                        "line_count": (0, 200), "matched_line_index": (-1, 199),
                        "matched_pattern_index": (0, 2), "confidence_milli": (0, 1000),
                    }
                    low, high = bounds[key]
                    if type(value) is not int or not low <= value <= high:
                        continue
                if key in {"label_line_indexes", "name_candidate_line_indexes"} and (
                    not isinstance(value, str) or len(value) > 80
                    or not re.fullmatch(r"(?:[0-9]{1,3}(?:,[0-9]{1,3}){0,19})?", value)
                ):
                    continue
            if isinstance(value, (str, int, float, bool)) or (
                key in {"available_versions", "official_versions", "manifest_versions", "selectable_versions"}
                and isinstance(value, list)
                and len(value) <= 20
                and all(
                    isinstance(item, str)
                    and len(item) <= 80
                    and item
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,79}", item)
                    for item in value
                )
            ):
                if key in {"query", "candidate_name"}:
                    if not isinstance(value, str) or not _safe_label(value, 80 if key == "query" else 120):
                        continue
                elif key in {"source_id", "package_id"}:
                    if not isinstance(value, str) or not re.fullmatch(r"@?[A-Za-z0-9][A-Za-z0-9._+/@-]{0,159}", value):
                        continue
                elif key in {"candidate_version", "selected_version", "version"}:
                    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,79}", value):
                        continue
                elif key in {"source_url", "manifest_url", "release_url"}:
                    if not isinstance(value, str) or not _safe_source_url(value):
                        continue
                elif key in {
                    "exit_code", "verification_attempts", "execution_outcome",
                    "verification_result", "error_type", "winget_error_hresult",
                    "winget_error_name", "winget_error_description",
                }:
                    if key == "winget_error_hresult" and value not in {"0x8A150030"}:
                        continue
                    if key == "winget_error_name" and value not in {
                        "APPINSTALLER_CLI_ERROR_EXEC_UNINSTALL_COMMAND_FAILED"
                    }:
                        continue
                    if key == "winget_error_description" and value not in {
                        "WinGet failed while running the package uninstall command."
                    }:
                        continue
                    if key == "exit_code" and (
                        type(value) is not int or value < 0 or value > 0xFFFFFFFF
                    ):
                        continue
                    if key == "verification_attempts" and (
                        type(value) is not int or value < 1 or value > 10
                    ):
                        continue
                    if key == "execution_outcome" and value not in {
                        "EXITED_ZERO", "EXITED_NONZERO", "TIMED_OUT", "CANCELLED",
                        "EXIT_CODE_UNAVAILABLE", "LAUNCH_OR_CONTAINMENT_ERROR",
                    }:
                        continue
                    if key == "verification_result" and value not in {
                        "PRESENT", "ABSENT", "UNKNOWN"
                    }:
                        continue
                    if key == "error_type" and (
                        not isinstance(value, str)
                        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", value)
                    ):
                        continue
                elif key in {"candidate_count", "duration_ms", "installer_matching_count"} and (
                    type(value) is not int or value < 0 or value > 600_000
                ):
                    continue
                safe_fields[key] = value
    return {
        "timestamp": str(event.get("timestamp", ""))[:40],
        "severity": event.get("severity") if event.get("severity") in {"DEBUG", "INFO", "WARNING", "ERROR"} else "INFO",
        "event_code": str(event.get("event_code", "UNKNOWN"))[:64],
        "component": str(event.get("component", "unknown"))[:64],
        "stage": str(event.get("stage", "unknown"))[:64],
        "correlation_id": str(event.get("correlation_id", ""))[:36],
        "workflow_id": str(event.get("workflow_id", ""))[:36],
        "fields": safe_fields,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument("--session-id", required=True)
    args = parser.parse_args()
    if not 1 <= args.limit <= 20000:
        parser.error("--limit must be between 1 and 20000")

    settings = load_settings()
    job_directory = Path(settings.job_store_path).parent
    diagnostics_database = job_directory.with_name(
        job_directory.name + "-Diagnostics"
    ) / "runtime.sqlite3"
    if not diagnostics_database.is_file():
        print("No runtime diagnostics database exists.", file=sys.stderr)
        return 2

    if not re.fullmatch(r"[0-9a-f-]{36}", args.session_id):
        parser.error("--session-id must be a capture session UUID")

    store = RuntimeDiagnosticsStore(diagnostics_database)
    events = [
        sanitize_event(event)
        for event in store.export_recent(args.limit)
        if event.get("capture_session_id") == args.session_id
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as output:
        for event in events:
            output.write(json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n")
    print(f"Exported {len(events)} sanitized diagnostic events.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
