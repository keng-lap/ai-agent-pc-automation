# CI Diagnosis Foundation — Threat Model and Data Contract

**Status:** Design baseline for Issue #324. Provider-neutral and local/deterministic only.  
**Base:** PR #323 merge commit `4b971b826de4969da8f80eaaf24cb861d638834a`.

## 1. Objective and non-goals

Transform bounded GitHub Actions metadata already collected by the CI Failure Monitor into a deterministic, evidence-linked diagnostic envelope. This foundation must not call an AI provider, transmit repository data externally, read raw logs/artifacts, or perform repository or machine-changing actions.

This is not AI diagnosis. It is a deterministic evidence classifier. Unknown or ambiguous evidence remains `UNKNOWN`.

## 2. Trust boundaries and data flow

1. **GitHub Actions event boundary:** `workflow_run` payload is external input. Treat every string and nested value as untrusted, including workflow, branch, job, and step labels.
2. **GitHub API boundary:** job/step metadata and PR head SHA are untrusted API data. Validate shape, types, URL schemes, and bounds.
3. **Classifier boundary:** accept only a versioned allowlisted envelope. Do not pass arbitrary event objects through to downstream code.
4. **Report boundary:** render sanitized bounded text/Markdown. Evidence links must be HTTPS GitHub URLs; never interpolate arbitrary URLs.
5. **Future provider boundary:** disabled and absent in this task. Any future provider adapter requires a separate Product Owner decision covering provider/account, data categories, external destination, retention, credentials, and cost limits.

No raw logs, artifacts, full diffs, environment variables, secrets, tokens, prompts, or unrestricted repository content may cross these boundaries.

## 3. Assets and security objectives

- GitHub credentials and workflow token permissions.
- Private source code and repository metadata.
- Workflow diagnostics and PR association integrity.
- Correct current-HEAD versus stale-run status.
- Availability and integrity of the monitor/reporting workflow.

Security objectives:
- Minimize collected data and output size.
- Prevent Markdown/mention injection and unsafe links.
- Prevent false attribution to a PR or current commit.
- Prevent diagnostic labels from becoming executable instructions.
- Keep the monitor unable to write repository contents, push, rerun workflows, alter settings, or merge.
- Fail closed to `UNKNOWN` when evidence is missing, malformed, or conflicting.

## 4. STRIDE / abuse-case analysis

| Threat | Example | Required control |
|---|---|---|
| Spoofing | Event associates a failure with an unrelated PR | Use only explicit `workflow_run.pull_requests` associations; validate positive integer PR numbers; no branch-name fallback |
| Tampering | Hostile workflow/job/step label injects Markdown or mentions | Sanitize labels, remove control characters and Markdown delimiters, bound lengths |
| Repudiation | Report cannot be traced to source evidence | Include run ID, run URL, head SHA prefix, classifier rule ID, and evidence field names |
| Information disclosure | Logs or secrets appear in comments | Do not fetch raw logs/artifacts; allowlist fields; redact credential-like values; cap output |
| Denial of service | Oversized or adversarial API arrays flood comments | Bound jobs, steps, label lengths, envelope size, and report size |
| Elevation of privilege | Diagnostic content influences code execution or repository writes | Treat all labels as data; fixed code paths only; no shell, dynamic dispatch, provider, or write permission |

Additional abuse cases:
- A stale failed run is presented as a failure of the latest PR commit.
- Missing metadata is guessed from branch names or workflow titles.
- A timeout is misrepresented as a confirmed code defect.
- A lint/test/build label is used as the sole proof of a root cause.
- Duplicate or redelivered events produce unbounded comments.

## 5. Versioned diagnostic envelope

The implementation should define a strict schema with these conceptual fields only:

- `schema_version`: fixed supported version string.
- `workflow_run_id`: positive integer.
- `workflow_name`: sanitized, bounded label.
- `workflow_url`: validated HTTPS GitHub Actions run URL.
- `run_conclusion`: allowlisted conclusion; diagnosis accepts `failure` only.
- `run_head_sha`: validated hexadecimal commit SHA, bounded to the full SHA.
- `pr_number`: positive integer only when explicitly associated by GitHub.
- `pr_head_sha`: validated hexadecimal commit SHA when fetched successfully.
- `head_state`: `CURRENT`, `STALE`, or `UNKNOWN`.
- `failed_jobs`: bounded array of sanitized job labels and failed step labels with allowlisted conclusions.
- `classification`: `TEST_FAILURE`, `LINT_FAILURE`, `BUILD_FAILURE`, `TIMEOUT`, or `UNKNOWN`.
- `classification_confidence`: `RULE_MATCH` or `INSUFFICIENT_EVIDENCE`; this is not a probability.
- `rule_id`: stable identifier for the exact deterministic rule, or null for unknown.
- `evidence_fields`: bounded names of fields that caused the rule to match; never raw content.
- `limitations`: bounded fixed statements explaining missing logs, ambiguity, or stale state.

Do not add arbitrary `metadata`, `context`, `prompt`, `logs`, `diff`, `environment`, or free-form provider fields.

## 6. Classification rules

- Classify only when a failed step label provides a clear, allowlisted signal.
- Match normalized labels against narrow rule patterns for test, lint, build, or timeout categories.
- If multiple incompatible categories match, return `UNKNOWN`.
- A timeout conclusion may be classified as `TIMEOUT` only when the GitHub conclusion itself is `timed_out`; a label containing the word “timeout” is not sufficient.
- A failed job with no failed step metadata is `UNKNOWN`.
- Never infer a code root cause from a category. A test failure category does not identify the faulty code or establish that the failure is non-flaky.
- A stale or unknown head state must be explicitly carried into the report and must not be represented as current-HEAD evidence.

## 7. Redaction, bounds, and output

- Use explicit allowlists and schema validation before classification.
- Sanitize all labels; redact credential-like substrings before rendering.
- Validate URLs against the exact GitHub host and expected Actions run path.
- Set documented maximums for jobs, steps/job, label length, envelope bytes, and rendered report bytes.
- On truncation, mark the result as truncated; never silently imply completeness.
- Do not include raw API objects, raw exception messages, provider responses, or log excerpts.
- No persistence is introduced by this task.

## 8. Negative security invariants and tests

Tests must prove:
- malformed or unknown fields are rejected or discarded before classification;
- hostile labels cannot inject Markdown, mentions, links, or control characters;
- credential-like values are redacted;
- oversized arrays and strings remain within fixed bounds;
- stale SHA cannot produce a current-head status;
- ambiguous/missing evidence returns `UNKNOWN`;
- untrusted URL hosts and non-HTTPS URLs are rejected;
- the classifier performs no network calls, filesystem writes, subprocess execution, repository writes, or provider calls;
- the existing monitor's least-privilege permissions and no-raw-logs behavior remain unchanged.

Use synthetic fixtures only. A test must not contact a live AI provider or read the user's machine.

## 9. Future AI provider gate

AI-assisted diagnosis is **NOT ENABLED**. Before any provider implementation or call, obtain a separate explicit Product Owner decision for:
1. provider and account;
2. exact data categories allowed to leave GitHub;
3. external destination and region where applicable;
4. provider retention/training handling;
5. credential storage and least-privilege access;
6. per-run and monthly cost ceilings, rate limits, and stop conditions;
7. redaction and human review requirements.

Existing Gemini text-chat approval does not authorize sending CI logs, diffs, repository metadata, or workflow diagnostics to Gemini. No provider may authorize a patch, push, rerun, merge, or PC action.

## 10. Acceptance and verification

Issue #324 defines the implementation acceptance criteria. The current base commit is `4b971b826de4969da8f80eaaf24cb861d638834a`. This document is a design artifact only; implementation and CI verification remain pending until completed on the task branch.
