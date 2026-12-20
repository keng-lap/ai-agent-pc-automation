# Threat Model — AWF-CI-RECOVERY Stage 2A

## Scope and security objective

Scope: construct an in-memory, bounded, provider-neutral diagnostic envelope from allowlisted GitHub Actions workflow/job/step metadata and render a safe summary on the associated PR. The objective is useful triage without exposing raw logs or enabling repository mutation.

This is an implementer-authored threat model for the bounded metadata-only feature. It is not an independent security review or certification.

## Assets and trust boundaries

Assets:
- Private repository and pull-request metadata.
- Workflow/run/job/step labels, commit identifiers and evidence URLs.
- GitHub token permissions used by the existing monitor workflow.
- PR discussion content, where the sanitized report is published.

Trust boundaries:
1. GitHub Actions event payload and REST metadata are untrusted input.
2. Workflow/job/step labels cross into a Markdown rendering context.
3. The pure helper receives normalized metadata and emits an allowlisted envelope/report.
4. The existing workflow uses GitHub API permissions to read run/PR metadata and create/update only the deduplicated PR comment.

No third-party AI provider, external destination, local PC, process runner, raw log endpoint, artifact endpoint, or persistent diagnostic store is in scope.

## Threats and controls

| Threat | Control | Evidence required |
|---|---|---|
| Markdown/HTML/mention injection through labels | Character filtering, control-character normalization, URL validation, no raw HTML rendering | Hostile label tests |
| Credential-like values embedded in labels | Redact known token/key/bearer patterns before output; do not copy raw payloads | Synthetic token/key tests |
| Resource exhaustion through huge/many jobs or labels | 8-job, 5-step, label, envelope and report bounds | Maximum-input tests |
| False root-cause claim | Fixed vocabulary only; explicit confidence/reason; conflicting or unsupported evidence is UNKNOWN | Positive, conflicting and unknown tests |
| Stale run confused with current PR status | Compare validated 40-character SHAs; missing/malformed evidence is stale | Current/stale/missing SHA tests |
| Unexpected payload fields copied | Construct a fixed envelope field-by-field; never spread input objects | Exact-key allowlist test |
| Provider or network data exfiltration | Helper remains pure; no provider/network imports or calls; no credentials/configuration | Static boundary test and workflow review |
| Repository mutation or arbitrary execution | No contents-write permission, shell/child-process helper, push/rerun/merge path | Workflow permission review and helper boundary test |
| Misleading link injection | Accept only a strict GitHub Actions run URL shape | URL validation tests |
| Duplicate delivery/noisy comments | Preserve existing run marker and update-existing-comment behavior | Existing deduplication regression test |

## Invariants

1. Only workflow conclusion `failure` is accepted by the diagnostic builder.
2. Only fixed, explicitly allowlisted fields enter schema version 1.
3. All user-controlled labels are bounded and sanitized before report construction.
4. No raw logs, artifacts, diffs, environment variables, tokens, secrets, or provider output enter the envelope/report.
5. No external provider or new network destination is called.
6. Unsupported or conflicting metadata produces `UNKNOWN`; classification is never represented as a proven root cause.
7. Missing or mismatched SHA evidence is stale, never current-head.
8. The feature does not write repository contents, push commits, rerun workflows, or merge pull requests.
9. Existing CI checks remain unchanged and required.

## Residual risks

- Secret redaction is pattern-based and cannot guarantee detection of every arbitrary secret-shaped string. The stronger control is the strict metadata allowlist and the prohibition on raw logs/artifacts/environment data.
- A malicious or misleading step name can trigger a category label. Confidence remains MEDIUM and the report exposes the exact sanitized label as evidence; UNKNOWN is preferred when signals conflict.
- GitHub API or workflow permission changes are outside the helper's control and must be reviewed against the actual workflow YAML.
- Metadata alone cannot establish the underlying code defect. Root-cause diagnosis requiring logs or AI remains disabled pending a separate decision.

## Stop conditions

Stop and report BLOCKED if implementation requires raw logs/artifacts, a new provider/network destination, credentials, broader permissions, persistence, repository writes, or changes to existing CI gates. Such scope requires a separate Product Owner decision and card.
