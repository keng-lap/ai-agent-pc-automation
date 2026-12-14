# Repository Instructions for AI Coding Agents

## 1. Source of truth and required reading

Before acting, read:
- `README.md`
- `docs/PROJECT.md`
- `docs/ROADMAP.md`
- The active phase document (currently `docs/PHASE-6.md`)
- `docs/SECURE-DEVELOPMENT-STANDARD.md`
- `docs/AI-ASSISTED-AUTOMATIC-TESTING.md`
- `docs/UI-QUALITY-GATE.md` when changing frontend UI, design tokens, components, responsive behavior, or visual states
- Task-specific decisions, architecture documents, and review findings

If source-of-truth documents conflict, stop and reconcile them before implementation. Proposals are not approved requirements.

## 2. Mandatory workflow

1. Confirm the current branch, base commit, working-tree state, task scope, and applicable Product Owner authorization.
2. Preserve approved safety boundaries. Phase-level authorization is not capability-level authorization.
3. For non-trivial/security-sensitive changes, complete a threat model and secure design before implementation using `docs/templates/THREAT-MODEL-TEMPLATE.md`.
4. Define positive and negative tests. Prove rejected requests cannot reach side-effect handlers.
5. Use fixed backend-owned tool IDs, strict typed schemas, policy checks, exact-action approvals, and fixed dispatch only. Never add arbitrary shell/PowerShell/CMD/script execution, dynamic imports, eval, or model-selected handlers.
6. Use synthetic fixtures, mocks, spies, and isolated temporary directories. Never inspect or mutate the user's live PC.
7. Run the local checks applicable to the changed files and the CI workflows described below.
8. Inspect the full diff for unrelated changes, weakened tests, secrets, and scope expansion.
9. Before recommending or integrating any external tool, AI provider, API, or reviewer, read `.agents/skills/evidence-first-tool-adoption/SKILL.md`; require independent usage evidence and end-to-end proof of the intended workflow before asking the Product Owner to configure credentials or adopting it.
10. Report PASS, FAIL, PENDING, and NOT VERIFIED accurately. Never infer a pass.
11. Stop with BLOCKED when authorization, a security invariant, or meaningful verification is missing.

## 3. Continuous CI verification loop (mandatory)

**Do not declare the task complete, stop after a push, or report success until every applicable local check and every applicable GitHub Actions check for the current task branch has completed successfully.** A green result from an earlier commit, another branch, or a different workflow run is not evidence for the current HEAD.

### 3.1 Establish the verification baseline

- Record the branch name and exact HEAD SHA before running checks.
- Read the current workflow definitions in `.github/workflows/` and their path/branch/event filters. Do not rely on remembered commands or this summary if workflow files have changed.
- Determine which workflows apply to the changed paths and event (pull request, push, or manual dispatch). A path-filtered workflow that does not apply is NOT APPLICABLE; a workflow that should have triggered but has not appeared is PENDING, not PASS.
- Treat the workflow commands below as the repository's current baseline. The YAML files are authoritative.

### 3.2 Local checks from the CI workflows

Run the relevant commands from the repository root, using the specified working directories and environment. Install dependencies before running checks.

**Core CI — backend** (working directory: `src/backend`):

```powershell
python -m pip install -e ".[dev]"
$env:APP_ENV = "test"
$env:BACKEND_HOST = "127.0.0.1"
$env:BACKEND_PORT = "8000"
$env:FRONTEND_PORT = "4200"
$env:LOCAL_AGENT_TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
python -m pytest ../../tests/backend
ruff check agent_backend ../../tests/backend
```

**Core CI — frontend** (working directory: `src/frontend`):

```powershell
npm ci
npm test -- --watch=false
npx playwright install --with-deps chromium
$env:CI = "true"
$env:LOCAL_AGENT_TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
npm run test:e2e
npm run build
```

Use the Node and Python versions pinned in the workflow (currently Node 24 and Python 3.12). Do not silently substitute a different runtime version.

**Windows-specific workflows:** when a changed path matches a Windows workflow's `on.pull_request.paths` or `on.push.paths`, run the corresponding commands locally on Windows when possible, and always wait for the matching Windows GitHub Actions job. The current workflow checks include:

- `windows-authenticator.yml`: install `src/backend[dev]`; parse `scripts/P516-01-setup-google-oauth.ps1` with the PowerShell AST parser; run:
  `python -m pytest tests/backend/test_authenticator.py tests/backend/test_step_up.py tests/backend/test_totp.py tests/backend/test_runtime_privilege.py -q`
  and
  `python -m pytest tests/backend/test_software_catalog_windows.py -q`.
- `windows-process-containment.yml`: install `src/backend[dev]`; run `python -m ruff check --select F src/backend/agent_backend tests/backend`; run the workflow's listed pytest files, PowerShell AST parsing, Ruff, `py_compile`, and acceptance-script CLI smoke checks. Read this workflow and execute its current commands exactly when it applies.
- `windows-installer-integrity.yml`: create a Python virtual environment, install `src/backend[dev]`, and run `scripts/acceptance/P6-609-C/verify_installer_integrity.ps1` in Windows PowerShell. This verifies manifest SHA-256 and Authenticode integrity only; it must not perform Publisher Verification.
- `windows-real-install-frontend.yml`: in `src/frontend`, run `npm ci`, `npm test -- --watch=false`, and `npm run build`.
- `windows-winget-adapter.yml`: install `src/backend[dev]` and run
  `python -m pytest tests/backend/test_winget_adapter.py tests/backend/test_winget_execution.py -q`.

The Windows workflow YAML is the definitive source for exact file lists, shells, setup, and commands. Never claim a Windows-only check passed based only on a non-Windows local run.

**Separate legacy API smoke test:** `gemini-api-smoke-test.yml` is an existing, manually dispatched workflow unrelated to UI evaluation or the UI Quality Gate. It is not a routine branch CI gate and must not be invoked for UI capture, scoring, review, or remediation. The UI workflow must not call Gemini or any other external AI provider, require provider credentials, or upload repository data/screenshots to an external evaluator. Do not modify or invoke this separate legacy workflow as part of UI-quality work.

### 3.3 Verify GitHub Actions for the current branch and commit

After every push, PR update, or code change that creates a new commit:

1. Capture the exact pushed HEAD SHA.
2. Inspect workflow runs for the current branch and commit. With GitHub CLI, use:

   ```powershell
   gh run list --branch <branch-name> --limit 30
   gh run list --commit <head-sha> --limit 30
   ```

3. For each applicable run, inspect its conclusion and jobs. For failed runs, retrieve the actual failed-step logs:

   ```powershell
   gh run view <run-id> --verbose
   gh run view <run-id> --log-failed
   ```

   If GitHub CLI is unavailable, use the connected GitHub integration or GitHub Actions UI to inspect the same run, job, step, and failure logs. Do not replace direct log inspection with assumptions or a summary badge.

4. Wait for queued/in-progress runs to finish. Refresh the run list and inspect all applicable checks associated with the current HEAD. A successful PR run for an older SHA does not satisfy the current commit.
5. Check required PR status/checks as well as branch push runs where applicable. A missing expected run is PENDING until its trigger/filter has been verified.
6. Record each applicable workflow/job as PASS, FAIL, PENDING, NOT VERIFIED, or NOT APPLICABLE, with its run URL/ID and commit SHA.

### 3.4 Failure diagnosis and automatic repair

When any local check or CI job fails:

1. Read the complete relevant error output and, for CI, the failed job log using `gh run view <run-id> --log-failed` (or the equivalent GitHub integration/UI log).
2. Identify the failing command, test, file, and root cause. Classify it as a product/code defect, test defect, workflow/environment issue, external dependency failure, or flaky test.
3. Fix the root cause within the authorized task scope. Do not change acceptance criteria merely to make the failure disappear.
4. Re-run the failing test/check locally, then the broader affected local checks.
5. Review the diff, commit, and push the fix when appropriate. Then repeat the GitHub Actions verification process against the new HEAD SHA.
6. Continue this diagnose → fix → local verify → push → inspect CI cycle until all applicable checks pass, subject to the retry guardrail below.

Do not treat transient network/provider failures as proof that product code is correct. Retry only when safe and appropriate; do not repeat side-effecting operations unless idempotency and duplicate-effect behavior are proven.

### 3.5 Retry limit and stop conditions

- Allow at most **5 repair attempts for the same underlying problem**. Count a repair attempt when a corrective change is made in response to that problem; repeated runs without a code/configuration correction do not reset the counter.
- Track attempts separately for distinct root causes. If one correction exposes a genuinely different failure, diagnose it as a separate problem; do not relabel the same unresolved cause to reset its counter.
- After the fifth unsuccessful repair attempt for the same problem, stop modifying that problem and report **BLOCKED**. Include the exact branch and HEAD SHA, failing workflow/run/job/step, relevant error-log excerpt, root-cause analysis, five attempted corrections, and what remains unverified.
- Other independent, in-scope failures may be addressed within their own five-attempt limits, provided doing so does not bypass the blocked issue or violate an approval boundary.
- Never claim completion while any applicable check is FAIL, PENDING, or NOT VERIFIED. If the retry limit is reached, the mandatory outcome is a transparent BLOCKED report, not a false success.

### 3.6 CI integrity and prohibited shortcuts

Without explicit Product Owner authorization, never:
- Delete, skip, quarantine, weaken, or remove tests/assertions to make CI pass.
- Disable, suppress, or relax linter, type-checker, security, build, or test rules.
- Edit, disable, bypass, or weaken files under `.github/workflows/` to avoid a failure.
- Add broad `continue-on-error`, ignore exit codes, or mask a failed command.
- Report an untriggered, queued, cancelled, skipped, or unavailable check as PASS.
- Push directly to protected branches or merge a PR without the separate approval described below.

A workflow defect may be fixed only when it is a genuine, authorized task requirement—not as a workaround to conceal a failing product check. Any approved workflow change must preserve or strengthen verification and be explicitly reviewed.

## 4. Approval boundaries

- Never merge a PR or enable a real machine-changing capability without separate explicit Product Owner approval.
- Do not interpret “continue”, phase authorization, or successful Dry Run as authorization for real execution or merge.
- Independent security review must not be self-certified by the implementer.
- Do not claim independent external review unless actual review output is supplied or the reviewer integration was genuinely used.

Detailed engineering requirements are in `docs/SECURE-DEVELOPMENT-STANDARD.md`. Provider-specific instructions must not weaken that standard.

## 5. AI-assisted automatic testing

- Follow `docs/AI-ASSISTED-AUTOMATIC-TESTING.md` for every code change.
- Before coding, map changed behavior to acceptance criteria and existing tests; write a test plan for positive, negative, boundary, and regression behavior as applicable.
- Add or update deterministic tests in the same task branch. For security rejections, assert denied requests make zero calls to side-effect handlers.
- Run focused tests, then the full relevant suite and configured checks. Inspect actual CI results after PR creation/update.
- AI-generated tests must assert independently grounded expected behavior; never weaken, delete, skip, or rewrite assertions merely to obtain a green result.
- Treat test-runner/CI output as authoritative. Report exact commands and PASS / FAIL / PENDING / NOT VERIFIED; never infer a pass.
- AI PR review or autonomous test-repair services that transmit repository data externally are not authorized by this workflow and require separate Product Owner approval.

## 6. UI quality gate

For any task that changes frontend UI, design tokens, shared components, responsive behavior, or visual/interaction states:

- Read and follow `docs/UI-QUALITY-GATE.md` and the approved UI decisions, design tokens, and shared components maintained in this repository. Do not use Canva, Figma, Gemini, v0, or another external design/evaluation service as a dependency for UI quality work.
- Use fresh screenshots of the running application captured by the existing Playwright setup; evaluate the rendered UI, not mockups or source-code claims.
- Use the exact 10-category, 100-point rubric and weights. Do not change thresholds or inflate scores.
- A UI review can PASS only when the total is strictly greater than 95/100, every category is at least 90% of its allocated points, all required evidence is verified, and there are zero unresolved Critical defects.
- Attach supported screenshot captures to the relevant GitHub Actions run/PR and retain the scorecard with task evidence. Do not add bulky generated screenshots to source directories by default.
- Record missing evidence as NOT VERIFIED. Do not claim that static screenshots prove keyboard, screen-reader, hover, or other unobserved behavior.
- The implementation agent must not be the sole evaluator of its own work. If a separate evaluator is unavailable, disclose that independent evaluation is NOT VERIFIED.
- The evaluator is advisory. It must not silently edit code, approve its own changes, create backlog items, or bypass Product Owner approval.
- UI evaluation must use the in-repository rubric, local Playwright evidence, and repository CI. Do not call Gemini or any external AI provider, request provider API keys, or transmit repository data/screenshots externally for UI evaluation. This standard does not authorize a new AI provider, API, credential, external data flow, or required CI integration.
- Once the Quality Gate passes, present the scorecard and evidence to the Product Owner. Create Agile backlog items only after explicit Product Owner approval.

## Product Owner decision — Publisher Verification disabled (2026-12-04)

The Product Owner explicitly decided that software installation must **not perform Publisher Verification**. This is a binding requirement for discovery, version selection, staging, evidence registration, proposal validation, and approval preparation:

- Do not call publisher/developer release APIs to corroborate package versions, installer URLs, or hashes.
- Do not compare the WinGet manifest Publisher field with the Authenticode signer subject or certificate organization.
- Do not reject or block a candidate because Publisher Verification is missing, unavailable, mismatched, or not checked. Publisher metadata is informational only.
- Use the exact pinned WinGet manifest for Package ID, version, architecture, scope, installer URL, and installer SHA-256.
- Continue to require the downloaded file's SHA-256 to match the manifest and a valid Authenticode signature/certificate chain. Bind the observed certificate fingerprint as integrity evidence, but do not use it to verify Publisher identity.
- Preserve HTTPS source/redirect restrictions, exact package/version binding, TOTP approval, fail-closed behavior, and all other existing execution controls.

This decision supersedes earlier requirements that mandated Publisher Trust, publisher-source corroboration, or manifest-Publisher-to-signer identity matching for this install path. Do not reintroduce those checks without a new explicit Product Owner decision. See `docs/P6-609-PUBLISHER-VERIFICATION-DECISION.md`.

## 7. AI-to-AI task handoff (mandatory for every Agile card)

Every task card must be independently actionable by a different AI agent or human contributor who has no access to the prior conversation. Never make task correctness depend on chat history, an agent's private memory, or undocumented verbal context.

Before a card is marked Ready, ensure it includes:
1. **Context / Why:** product and technical background, user problem, and relevant approved decisions.
2. **Objective:** one clear, verifiable outcome.
3. **Scope:** in-scope modules/files and explicit out-of-scope boundaries.
4. **Dependencies:** prerequisite cards, decisions, APIs, and required ordering.
5. **Acceptance criteria:** observable, testable conditions, including relevant negative/security cases.
6. **Test plan:** exact commands or workflow names, fixtures/environment assumptions, and expected results.
7. **Handoff state:** completed work, current branch/commit/PR, changed files, evidence, and precise remaining work.
8. **Known issues / risks:** blockers, unresolved questions, compatibility concerns, and cautions.
9. **Decision record:** links to the authoritative ADR/spec/issue and any Product Owner decisions that constrain implementation.

### Agent pickup and handoff protocol

- On pickup, the receiving agent reads the card, linked source-of-truth documents, latest handoff notes, and current repository/branch/PR state before editing.
- The receiving agent posts or records a pickup note identifying the intended scope, current HEAD, dependencies, and files it expects to change.
- Check for an active owner or overlapping work before editing. Do not concurrently modify the same files or duplicate an in-progress card; coordinate ownership or split the scope explicitly.
- On pause, reassignment, or completion, update the card with the exact current state: branch, HEAD SHA, PR, changed files, checks and their PASS/FAIL/PENDING/NOT VERIFIED status, evidence links, decisions, blockers, and next concrete action.
- A reviewer/next agent must be able to continue from the recorded handoff without asking the previous agent to reconstruct context.
- Never claim a task is Ready or Done when required context, acceptance criteria, or verification evidence is missing. Mark it BLOCKED or NOT VERIFIED and state what is needed.
- Preserve Product Owner approval boundaries. A handoff does not transfer authority to merge, enable real machine-changing capabilities, or alter approved security decisions.

Use `docs/templates/AI-TASK-HANDOFF-TEMPLATE.md` when creating or refining Agile cards. This requirement applies to platform, workflow, UI, backend, testing, documentation, release, and maintenance work.
