# Qwen Benchmark Repair Path — Threat Model

## Scope

This change improves the manually dispatched, synthetic-only Qwen CPU benchmark so the model returns replacement source for one fixed fixture file. The trusted harness validates the source, constructs the Git patch itself, applies it in a disposable temporary repository, and runs the fixture tests. It does not enable CI-triggered repair of repository code, automatic commits, pushes, PR comments, or external AI-provider calls.

## Assets and trust boundaries

- Model completion and fixture text are untrusted.
- The only source supplied to the model is the synthetic calculator fixture and its acceptance tests.
- The only writable path is the temporary workspace's `calculator.py`.
- GitHub Actions metadata and a successful workflow conclusion are not proof of model repair.

## Threats and mitigations

| Threat | Mitigation |
|---|---|
| Model emits malformed Git diff | Model does not author diff syntax; trusted harness builds a deterministic unified diff. |
| Model attempts extra files, imports, or executable behavior | Parse source with Python AST; allow only one fixed function, its exact public signature/docstring, and a restricted arithmetic expression grammar. |
| Model output escapes the intended file/workspace | No model-selected paths or commands; fixed filename and disposable temporary directory. |
| Model output or fixture text leaks through logs | Never log prompt, completion, replacement source, patch, stderr, or raw exception text. |
| Invalid patch is applied | Preserve single-file patch validation and mandatory `git apply --check`. |
| A green workflow is mistaken for a successful repair | Report workflow completion separately from `model_result`, `patch_accepted`, and `fixture_tests_passed`. |
| Change accidentally enables production automation | Benchmark remains manual-dispatch, read-only token permissions, no commit/push/comment/artifact upload. |

## Security invariants

1. Model output is treated as untrusted source and must pass the fixed AST policy before use.
2. The model cannot select paths, shell commands, imports, or additional files.
3. The harness constructs the only patch; it applies only after the existing path checks and `git apply --check`.
4. The test process runs only against the synthetic fixture in a disposable workspace.
5. Raw model output, prompt, patch, fixture content, stderr, and exception text MUST NOT be emitted.
6. No new network destination, provider credential, persistence, or write permission is added.
7. Workflow exit success means the benchmark completed; only `PATCH_AND_TESTS_PASS` means the model repaired the fixture.

## Verification plan

- Unit tests cover source extraction, syntax and AST allowlisting, public contract preservation, deterministic patch generation, and all existing patch rejection categories.
- PR CI runs the CPU-free safety/unit tests.
- Manual benchmark downloads the pinned model and executes it against the synthetic fixture only.
- Acceptance requires patch application and all fixture tests passing; a successful Actions run with model rejection remains a failed repair result.

## Residual limitations

The AST policy is intentionally narrow and suitable only for this synthetic calculator proof-of-capability. It is not a general-purpose sandbox or authorization to run arbitrary model-generated code. A successful fixture repair demonstrates only this bounded task, not general CI repair capability.
