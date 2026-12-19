# Qwen CI Diagnosis Benchmark — Threat Model

## Status and scope

This is a manual, synthetic-only benchmark for the already pinned Qwen2.5-Coder
1.5B Instruct Q4_K_M model. It tests whether local inference can classify one
synthetic CI test failure and return a constrained diagnosis object.

It does not connect to the CI Failure Monitor, fetch workflow logs, inspect PR
source, diagnose real repository failures, create patches, execute commands,
comment on PRs, or write repository contents.

## Data flow and trust boundaries

1. A checked-in synthetic JSON fixture is read by the benchmark.
2. The fixture is serialized into a bounded prompt on an ephemeral GitHub-hosted
   Ubuntu runner.
3. Qwen inference runs locally on that runner using llama.cpp.
4. The harness parses the completion as untrusted data and accepts only four
   exact keys whose values belong to fixed enumerations.
5. Only the allowlisted diagnosis fields and non-content telemetry are printed.

No real CI logs, repository source, pull-request diffs, credentials, secrets,
or provider API keys enter the prompt. No inference request is sent to an
external AI API. The model artifact is downloaded from the pinned public model
revision; no source or diagnostic payload is uploaded to the model host.

## Security invariants

- workflow_dispatch is the only event that runs model inference.
- Pull-request CI runs CPU-free contract tests only.
- Workflow token permission is contents: read; checkout does not persist credentials.
- Model output is never executed, evaluated, imported, or used to build a patch.
- Unknown keys, arbitrary values, malformed JSON, and missing fields are rejected.
- Raw model output and prompt content are never printed or uploaded.
- No artifacts, caches, comments, commits, pushes, or repository writes are produced.
- The model cannot select tools, commands, files, URLs, or workflow actions.
- A successful synthetic diagnosis is not evidence of general diagnosis quality.

## Test plan

- Positive: exact allowlisted diagnosis object is accepted.
- Negative: malformed JSON, missing/extra fields, and arbitrary values are rejected.
- Prompt boundary: fixture is explicitly treated as untrusted data.
- Workflow: PR event executes contract tests only; manual dispatch is required for model download and inference.

## Acceptance

The manual benchmark passes only when the model returns the expected
TEST_FAILURE, ASSERTION_MISMATCH, and
INSPECT_IMPLEMENTATION_AND_ASSERTION categories with an allowlisted confidence
value. This is a narrow capability check, not approval for real CI-log access
or automated code repair.
