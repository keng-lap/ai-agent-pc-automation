# Qwen Benchmark Rejection Diagnostics — Threat Model

## Scope
This change adds diagnostic metadata to the existing manually dispatched, synthetic-only Qwen CPU benchmark. It does not enable CI-triggered model repair, repository-code prompts, automatic patching, commits, pushes, or external AI-provider calls.

## Assets and trust boundaries
- Model completion metadata and generated text are untrusted.
- The benchmark runner and its step summary are observable CI outputs.
- The synthetic calculator fixture is the only source content provided to the model.
- GitHub Actions metadata is not a trusted source of patch correctness.

## Threats and mitigations
| Threat | Mitigation |
|---|---|
| Model output or fixture text leaks through logs | Never log prompt, completion text, patch, stderr, or raw exception text. |
| Model-controlled metadata injects arbitrary text into logs | Normalize finish reason to the fixed values `stop`, `length`, or `other`. |
| Parser exceptions reveal unexpected content | Map known parser errors to fixed allowlisted diagnostic codes; collapse unknown errors. |
| Invalid or malicious patch is applied | Preserve the existing single-file path checks and `git apply --check`; no relaxation of patch acceptance. |
| Diagnostic change accidentally enables automation | Workflow remains manual-dispatch for model execution; permissions remain read-only; no commit, push, PR comment, or artifact upload. |

## Security invariants
1. Only fixed diagnostic codes and normalized completion categories may be emitted.
2. Raw model output, prompt, patch, fixture content, stderr, and exception text MUST NOT be emitted.
3. A patch is applied only after the existing parser restrictions and Git apply check pass.
4. This instrumentation MUST NOT add network destinations, provider credentials, persistence, or write permissions.
5. A benchmark process exit of zero continues to mean the benchmark completed, not that the model repaired the fixture.

## Verification plan
- Unit tests cover every allowlisted parser rejection, apply-check failure, truncated generation, unknown parser errors, and finish-reason normalization.
- Existing patch safety tests remain unchanged and must pass.
- GitHub Actions PR workflow runs the safety tests without downloading the model.
- The manual benchmark may be rerun only after the diagnostic PR is merged; its safe summary should identify the rejection category without exposing generated content.

## Residual limitations
This change diagnoses future runs only. The previous run did not retain the reason code or raw completion, so its exact rejection reason cannot be reconstructed retrospectively.
