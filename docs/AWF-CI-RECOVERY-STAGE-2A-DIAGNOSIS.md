# AWF-CI-RECOVERY Stage 2A — Provider-Neutral CI Diagnosis

- Issue: #324
- Parent/stage policy: #322 (closed)
- Prerequisite: Stage 1 monitor-only PR #323 (merged)
- Implementation branch: `feat/AWF-CI-RECOVERY-stage-2a-diagnosis`
- Base commit: `9a1fdc2ecd6decdaeccfcd8f1415655fface69f4`
- Scope: metadata-only diagnosis; no AI/provider integration

## Objective

Turn the already-allowlisted GitHub Actions workflow/job/step metadata into a small, versioned diagnostic envelope and a deterministic summary. This is a rule-based triage hint, not a root-cause engine. When metadata is insufficient or conflicting, the result is `UNKNOWN`.

## Data contract (schema version 1)

The envelope is constructed in memory for one failed workflow run and contains only:

- `schemaVersion`: integer, currently 1.
- `source`: fixed `github_actions` / `workflow_run` identifiers, positive run ID, and a validated GitHub Actions run URL.
- `workflow`: sanitized bounded workflow name, positive run number (or null), and sanitized bounded branch label.
- `pullRequest`: positive PR number (or null) and validated 40-character PR HEAD SHA (or empty).
- `commit`: validated 40-character workflow SHA (or empty) and `isStale`.
- `conclusion`: fixed `failure`.
- `failedJobs`: at most 8 failed/timed-out jobs, each with one bounded name, fixed conclusion, and at most 5 failed/timed-out step names/conclusions.
- `classification`: fixed category, confidence, reason code, and at most 4 bounded evidence labels.

No arbitrary object from GitHub is copied into the envelope. The builder validates the failure state and run ID, validates SHA/URL formats, applies allowlists and bounds, and rejects an envelope over 12,000 serialized characters. The rendered Markdown report is separately capped at 8,000 characters.

## Deterministic classification

Classification reads only failed job/step names and explicit timeout conclusions:

| Category | Supported evidence | Confidence |
|---|---|---|
| `TIMEOUT` | A failed job or step explicitly has `timed_out` conclusion | HIGH |
| `TEST_FAILURE` | One unambiguous failed step label matches a fixed test-runner vocabulary | MEDIUM |
| `LINT_FAILURE` | One unambiguous failed step label matches a fixed lint/type-check vocabulary | MEDIUM |
| `BUILD_FAILURE` | One unambiguous failed step label matches a fixed build/compile vocabulary | MEDIUM |
| `UNKNOWN` | No supported signal, or signals conflict | NONE |

A job name is considered only when GitHub returned no failed-step metadata for that job. A label match is not proof of root cause; the report explicitly describes it as a classification basis. Conflicting categories never get priority-ranked or guessed. Stale or incomplete SHA evidence is always marked stale and is never presented as a current-HEAD failure.

## Sanitization and bounds

- Workflow, branch, job, step, and evidence labels are treated as untrusted.
- Control characters are normalized; Markdown/mention/HTML-significant characters are removed.
- Common credential-shaped values (GitHub tokens, bearer values, cloud/API keys, and credential assignments) are redacted before formatting.
- Labels, job count, step count, evidence count, serialized envelope size, and final report size are bounded.
- Only a validated GitHub Actions run URL is rendered as a link.

## Data flow and non-goals

The existing monitor obtains job metadata through its existing least-privilege GitHub Actions integration, then invokes the pure local helper. The helper performs no network calls, provider calls, filesystem writes, process execution, persistence, or repository mutation.

Explicitly excluded: raw logs, artifacts, environment variables, secrets, tokens, repository diffs, provider prompts/responses, credentials, paid dependencies, automatic patches, commits, pushes, reruns, merge, and changes to CI gates. The existing Stage 1 monitor behavior remains non-mutating with respect to repository contents.

## Provider boundary — DISABLED

No AI diagnosis provider is selected or enabled. The future provider boundary is documentation only. Reopening it requires a separate Product Owner decision specifying provider/account, exact data categories, external destination, retention, credentials, cost limits, and failure behavior. Existing T-601 Gemini chat authorization does not authorize CI source/log transmission.

## Verification plan

- Synthetic unit tests cover supported categories, unknown/conflicting cases, timeout precedence, stale/missing SHA, malformed run IDs, non-failure conclusions, hostile labels, credential-shaped strings, bounds, and the pure/provider-neutral helper boundary.
- Focused command: `node --test .github/scripts/ci_failure_monitor.test.cjs`.
- Inspect applicable Core CI and CodeQL runs for the exact PR HEAD. A queued run is PENDING; an unavailable local runtime is NOT VERIFIED.
- No test reads raw workflow logs or artifacts.
