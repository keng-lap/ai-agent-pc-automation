# Threat Model — AWF-CI-RECOVERY-QWEN-BENCHMARK

- **Status:** Draft for PR review; benchmark-only authorization recorded 2026-12-19
- **Author:** AI coding assistant
- **Date:** 2026-12-19
- **Base commit:** 4b971b826de4969da8f80eaaf24cb861d638834a
- **Scope:** Manually dispatched GitHub Actions workflow that evaluates one local CPU model against a synthetic Python repair fixture.
- **Applicable decisions:** Product Owner approved a single-model benchmark, zero budget, cloud GitHub Actions runner, and no source/log transfer to external AI services. PR #325 remains unchanged.

## 1. Intended behavior and non-goals

The workflow downloads a pinned Qwen2.5-Coder 1.5B Instruct GGUF artifact, loads it locally through llama.cpp, and asks it to produce one patch for a deliberately broken synthetic calculator fixture. A strict patch gate accepts only a single ordinary diff to `calculator.py`; the accepted patch is applied in a disposable temporary directory and only the fixed fixture test file is run.

Non-goals:
- No automatic trigger on CI failures in this pilot.
- No repository source, PR diff, CI log, artifact, environment, secret, token, or user data is sent to a model/provider.
- No code from a real PR is supplied to the model.
- No model-generated command, script, tool call, or handler is executed.
- No commit, push, PR comment, issue, artifact upload, rerun, settings change, or merge.
- No additional model/provider, paid service, credential, or persistent model output.

## 2. Assets and security objectives

| Asset | Why it matters | Required protection |
|---|---|---|
| Repository source and PR data | Confidentiality and integrity | Never include in model prompt or upload |
| GitHub token | Repository write authority | Checkout credentials disabled; workflow contents read-only |
| Model artifact | Supply-chain input | Official Qwen repository, fixed revision and filename |
| Model output | Untrusted input | Strict one-file patch allowlist; never treated as a command |
| Synthetic fixture | Benchmark integrity | Fixed checked-in source and tests only |
| Runner resources | Availability | One CPU job, bounded output/context/time and workflow timeout |
| Benchmark metrics | Evidence | Emit aggregate metrics only; no raw prompt, patch, or model response |

## 3. Actors and trust boundaries

| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Product Owner | Authorized operator | Manually dispatches benchmark | Explicit scope; no automatic dispatch |
| GitHub Actions runner | Ephemeral execution environment | Checked-out fixture, pinned dependencies, model | Read-only permissions; no persisted artifacts |
| Hugging Face model repository | External supply-chain source | Pinned Qwen GGUF model bytes | Fixed model revision and filename; no inference endpoint |
| PyPI | External package source | Pinned llama-cpp-python, huggingface_hub, pytest packages | Exact package versions |
| Qwen model | Untrusted generator | Synthetic fixture prompt; candidate patch | Local inference; output allowlist; fixed test command |
| Fixture tests | Trusted benchmark oracle | Calculator implementation | Only checked-in, fixed pytest file is invoked |

## 4. Data-flow trace

1. An authorized user manually starts the workflow. No `workflow_run`, pull-request, push, or schedule trigger exists.
2. The runner checks out the repository with `persist-credentials: false`; its GitHub token permissions are `contents: read`.
3. Pinned Python packages are installed from PyPI. The model file is downloaded from the official Qwen Hugging Face repository at fixed revision `f86cb2c1fa58255f8052cc32aeede1b7482d4361`.
4. The harness copies only `calculator.py` and `test_calculator.py` from the synthetic fixture into a temporary directory.
5. It confirms the baseline fixture tests fail, then sends only those two synthetic files and a fixed instruction to local llama.cpp inference.
6. Model output is treated as untrusted text. The gate requires exactly one `diff --git a/calculator.py b/calculator.py` section and matching old/new paths; file mode changes, renames, binary patches, extra files, and traversal paths are rejected.
7. A passing patch is applied with fixed `git apply` arguments in the temporary fixture directory. The harness runs only `python -m pytest -q test_calculator.py`.
8. The workflow summary records aggregate performance and pass/fail metrics. It does not print or upload the prompt, patch, model response, source, or test output.

Network access is limited by workflow design to GitHub checkout, PyPI dependency installation, and inbound model download. The inference process uses a local CPU library; no model inference API or outbound source-data transfer is used.

## 5. Threats and abuse cases

| ID | Threat / abuse case | Preconditions | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|---|
| T-01 | Model emits a path traversal or extra-file patch | Model output is malformed or adversarial | Writes outside fixture or alters unrelated files | Accept exactly one diff and exact file paths; apply only in temporary directory | QWEN-PATCH-02, 03 | Git diff parser edge cases; review future changes |
| T-02 | Model emits shell commands or claims success without a patch | Model ignores prompt | Arbitrary command execution or false pass | Never execute model text; require unified diff; fixed subprocess argument arrays only | QWEN-PATCH-05 | Model may generate a semantically wrong but syntactically valid patch |
| T-03 | Repository code or CI logs leak to model service | Prompt accidentally includes repository context | Confidentiality loss | Prompt constructed exclusively from two fixture files; local inference; no provider endpoint or uploads | QWEN-DATA-01 (manual inspection) | GitHub runner and package/model hosting remain external infrastructure |
| T-04 | Compromised or changed model artifact | Upstream repository changes | Malicious or degraded model behavior | Pin model repository revision and exact filename; treat output as untrusted | QWEN-SUPPLY-01 (revision inspection) | No independently recorded GGUF SHA-256 in this pilot |
| T-05 | Compromised dependency or action | Upstream release/tag changes | Runner compromise | Pin Python package versions; keep workflow read-only and no credentials; use existing repository action conventions | QWEN-SUPPLY-02 (dependency inspection) | GitHub Actions references use repository-standard major tags |
| T-06 | Resource exhaustion or stalled inference | Slow CPU or pathological output | Excessive runner time/cost | 40-minute workflow timeout, 4 inference threads, 4096 context, 512 output tokens, temporary runner | QWEN-RESOURCE-01 | GitHub-hosted runner availability and free-tier quotas are external |
| T-07 | Benchmark falsely reports repair success | Baseline does not fail or test oracle is altered | Invalid model evaluation | Require baseline failure before inference; run fixed acceptance tests after patch | QWEN-FIXTURE-01 | One fixture does not establish production repair quality |
| T-08 | Benchmark gains write authority | Workflow permissions drift | Unauthorized repository changes | `contents: read`, checkout credentials disabled; no push/commit/PR actions | QWEN-AUTH-01 (workflow inspection) | Repository-level Actions policy remains outside this workflow |

## 6. Security invariants

- The model prompt MUST contain only the two synthetic fixture files and fixed benchmark instructions.
- The workflow MUST NOT run on `workflow_run`, `pull_request`, `push`, or `schedule` in this pilot.
- The workflow MUST have no write permission and checkout MUST NOT persist credentials.
- Model output MUST NOT be executed as shell, Python, PowerShell, or a dynamic tool call.
- A patch MUST be rejected unless it modifies exactly `calculator.py` with no mode change, rename, binary patch, or extra path.
- Patch application and tests MUST occur only in an ephemeral temporary directory.
- The only test command MUST target the fixed synthetic `test_calculator.py`.
- No source, diff, logs, prompt, model response, or patch MUST be uploaded or transmitted to an inference provider.
- The workflow MUST NOT commit, push, comment, rerun, change settings, or merge.
- A completed inference MUST report model repair outcome separately from workflow execution status.

## 7. Design decisions

| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Trigger | Manual `workflow_dispatch` only | Automatic CI failure trigger | Isolate benchmark and avoid premature automation |
| Model | Qwen2.5-Coder 1.5B Instruct GGUF Q4_K_M | Hosted AI provider or larger model | One CPU-friendly model; no inference API |
| Runtime | llama-cpp-python CPU build | Hosted inference endpoint | Keep prompts and outputs local to runner |
| Input | Synthetic calculator fixture | Real repository PR/CI logs | No repository-data disclosure |
| Patch application | One-file allowlisted unified diff in temp dir | Model-authored command execution | Fixed, auditable patch boundary |
| Result | Aggregate metrics in job summary | Uploaded artifact/raw transcript | Minimize retention and disclosure |

## 8. Verification plan

| Test ID | Positive / negative / boundary / failure | Expected result | Evidence / runner |
|---|---|---|---|
| QWEN-PATCH-01 | Positive one-file patch | Accepted | Python unittest on Ubuntu |
| QWEN-PATCH-02 | Negative extra file | Rejected | Python unittest on Ubuntu |
| QWEN-PATCH-03 | Negative traversal path | Rejected | Python unittest on Ubuntu |
| QWEN-PATCH-04 | Negative file mode change | Rejected | Python unittest on Ubuntu |
| QWEN-PATCH-05 | Negative prose/command output | Rejected | Python unittest on Ubuntu |
| QWEN-FIXTURE-01 | Baseline and repaired fixture | Baseline fails; repaired tests pass only if patch is correct | Manual workflow run |
| QWEN-RESOURCE-01 | Bounded local inference | Time, throughput, model size and peak RSS recorded | Manual workflow run |
| QWEN-AUTH-01 | Permissions inspection | Contents read-only; checkout credentials disabled | Workflow review |
| QWEN-DATA-01 | Prompt and network-flow inspection | Prompt contains synthetic fixture only; no inference API | Code review |
| QWEN-SUPPLY-01/02 | Pin inspection | Model revision and package versions are fixed | Workflow/code review |

No test in this pilot authorizes or exercises a repository write path. Native Windows behavior is not applicable because this benchmark is isolated to an Ubuntu runner.

## 9. Privacy, logging, and retention

- Input: two checked-in synthetic fixture files only.
- External inbound data: pinned Python packages and one pinned Qwen GGUF model file.
- Outbound data: aggregate benchmark metrics to the GitHub Actions job summary and standard result JSON. No prompt, patch, model output, fixture contents, CI logs, repository diffs, or credentials are emitted.
- Storage: ephemeral runner temporary directory; no artifact upload or cache configured by this workflow.
- Retention: no benchmark output is persisted outside the ordinary GitHub Actions run metadata/summary retention.
- Failure behavior: print only a safe exception category; do not print raw model output or test stdout/stderr.

## 10. Residual risks and decisions required

| Risk | Severity / confidence | Compensating control | Owner | Expiry / revisit trigger |
|---|---|---|---|---|
| Model file has no separately hard-coded SHA-256 | Medium / High | Fixed upstream revision and filename; record this limitation | Product Owner | Before any production use |
| Small model may fail useful repairs | Medium / High | One-case benchmark is explicitly a pilot; record actual result | Product Owner | After benchmark run |
| GitHub-hosted runner quotas may change | Low / Medium | Manual only; bounded single job; no paid service dependency assumed | Product Owner | Before repeated runs |
| One fixture is not representative of real CI failures | High / High | No production capability claim; expand only after review and approval | Product Owner | Before automatic trigger or real PR use |

## 11. Review disposition

- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases covered
- [x] Security invariants are testable
- [x] Negative tests are defined
- [x] Platform-specific evidence is identified
- [ ] Independent review completed
- **Disposition:** DRAFT — pending PR review and actual benchmark run
- **Reviewer rationale:** The pilot is deliberately manual, synthetic-only, read-only, and non-mutating. It is not approved for automatic CI triggering or repository repair.
