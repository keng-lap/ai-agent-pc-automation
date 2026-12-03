# P6-611 — Secure Software Uninstall Technical Specification

## Status and authority

- Work item: P6-611 Secure Software Uninstall.
- Base: `main` after PR #174; implementation branch: `feat/P6-611-secure-uninstall`.
- Product Owner authorized work to begin on 2026-12-02.
- The Product Owner explicitly excluded a separate A4 Security Review from this work. This specification does not create an A4 review task or make any claim that such a review was performed.
- This document is a design deliverable. It does not enable real uninstall, inspect or modify the user's Windows machine, or authorize a live uninstall.
- No changes to the existing Install capability are in scope.

## 1. Verified current architecture

The following facts were checked against source on `main`:

| Area | Current implementation | Consequence for Uninstall |
|---|---|---|
| Tool catalog | `tools.py` registers `software.install` and `software.remove`; both return dry-run previews. | Keep the legacy `software.remove` path preview-only until the dedicated flow is complete. |
| Plan API | `plan_api.py` creates a generic removal preview from a user-named target. | A display name is not sufficient execution identity; real removal needs a separate exact Package ID plan. |
| Install proposal | `software_install_api.py` rediscovers exact WinGet package/version/architecture/scope and stages verified installer evidence. | Reuse only general patterns; installer evidence/staging is irrelevant to uninstall. |
| Approval API | `software_approval_api.py` binds install evidence to plan digest, creates exact-action TOTP challenge, persists approval, and reserves a queue row. | Add a distinct uninstall binding and routes; do not reuse Install evidence or allow cross-action approvals. |
| Durable store | `approval_reservation_store.py` has Install-specific tables, methods, state constraints, and append-only events. | Add uninstall-specific durable records and transitions; do not overload install rows or silently change their schema semantics. |
| Install worker | `software_install_worker.py` performs pre-install check, installer staging, release authorization consumption, contained execution, post-install verification, and no retry on ambiguity. | Build a separate uninstall worker; no installer preparation or install release token. |
| WinGet executor | `winget_execution.py` accepts only immutable Install binding and prepared manifest, starts a suspended process and assigns a Windows Job Object before resume. | Implement a fixed uninstall executor with equivalent process-containment guarantees, but a separate typed binding and argv builder. |
| App lifecycle | `main.py` starts one Install worker on Windows outside test mode and refuses elevated backend execution. | Register a distinct Uninstall worker thread; retain single-worker/process-local assumptions and non-elevated backend. |
| Diagnostics | Runtime diagnostics support allowlisted lifecycle events and IDs. | Add uninstall-specific events with no raw output, commands, secrets, or arbitrary inventory dumps. |

The current `docs/P6-601-SOURCE-MAP.md` and portions of `docs/PHASE-6.md` predate the merged P6-609-C implementation and must not be treated as a current code map for Install.

## 2. Product behavior

The app owns the complete workflow:

1. User asks to uninstall a named application.
2. Backend performs read-only installed-package discovery.
3. UI displays exact candidate identity and uncertainty.
4. User selects one exact candidate.
5. Backend creates an immutable Uninstall Plan.
6. UI shows the exact target and consequences.
7. User completes the existing authenticated exact-action TOTP step-up.
8. Backend atomically consumes a one-use approval and queues the exact action.
9. A dedicated local worker executes only the approved WinGet uninstall.
10. Backend verifies the exact package is no longer installed and reports a terminal state.

The legacy generic `software.remove` preview remains available as a preview only. It must not dispatch into the real Uninstall worker.

## 3. Discovery contract

### Initial supported source

- WinGet installed-package inventory only for the first implementation.
- No Chocolatey, Scoop, npm, CDN, registry, or arbitrary uninstall-string fallback in P6-611.
- Discovery is read-only. It must not invoke an uninstall, download, execute a package script, or edit registry entries.

### Inventory record

Each candidate must contain backend-derived values:

- stable candidate ID;
- display name;
- exact WinGet Package ID, when available;
- installed version, when available;
- publisher, when available;
- source;
- scope (User or Machine) only when positively established;
- package-manager uninstall capability;
- discovery timestamp;
- evidence status and explicit limitations.

Do not infer package ID from display name. Do not invent publisher/version/scope. If WinGet cannot disambiguate duplicate entries, scope, or package identity, mark the candidate ambiguous and block real execution.

### API proposal

- `GET /api/software/uninstall/inventory` — authenticated, bounded read-only inventory.
- Response is capped (initial limit 100), contains only allowlisted metadata, and does not expose raw WinGet output.
- A nonzero exit, timeout, malformed output, unsupported WinGet version, or ambiguous parse is an error/unknown result, never an empty successful inventory.
- The initial UI supports explicit refresh; no aggressive background polling.

## 4. Immutable Uninstall Plan

Proposed backend model: `SoftwareUninstallPlan`.

Required fields:

- schema version and action literal `software.uninstall`;
- opaque plan ID;
- owner digest;
- candidate/evidence ID;
- exact Package ID;
- exact installed version;
- exact scope;
- source identifier;
- created/expiry timestamps;
- canonical SHA-256 plan digest.

Strict, frozen schema; reject extra fields. The client may submit only the selected opaque candidate ID (or exact server-issued inventory token), never a command, executable path, uninstall string, URL, arbitrary source, or handler name.

Initial plan lifetime: 5 minutes. Re-read exact installed state before approval and immediately before execution. If identity, version, scope, source, or installed state changes, invalidate the plan and require fresh discovery.

### Impact and exclusions

- Remove only the selected application through WinGet.
- Do not pass `--purge` or other switches that explicitly request user-data removal.
- Do not remove dependencies, related packages, plugins, profiles, documents, or user data as a separate action.
- Do not claim that vendor uninstallers preserve every setting; disclose that the package's own uninstaller may have product-specific behavior.
- No automatic downgrade, source switch, package substitution, or fallback to a vendor uninstall string.

## 5. Approval and authorization

- Require authenticated owner/session and existing authenticator enrollment.
- Create a TOTP challenge bound to owner, session, plan ID, action literal, and exact Uninstall Plan digest.
- Persist the approval and queue reservation in durable protected SQLite storage.
- Consume the TOTP challenge and reserve the job once; reject replay, expiry, owner/session mismatch, plan mismatch, and duplicate idempotency keys.
- Uninstall approval must be a different action domain from Install; an Install challenge, binding, nonce, release authorization, or reservation cannot authorize Uninstall.
- The worker revalidates the exact immutable binding and consumes the one-use uninstall authorization immediately before invoking WinGet.
- Storage unavailable, integrity mismatch, stale inventory, or missing authorization means no process launch.

No A4 review task is included. Implementation still requires focused unit/API/negative tests and CI for the code being added.

## 6. Durable job and worker

Use a dedicated Uninstall job type/table and lifecycle, rather than altering Install job state meanings.

Proposed states:

`QUEUED → CLAIMED → RUNNING → VERIFYING → SUCCEEDED | FAILED | UNKNOWN`

- One uninstall execution attempt only; no automatic retry of the side-effecting WinGet command. Read-only post-uninstall inventory verification may be repeated within a fixed bound.
- Atomic claim with worker lease, heartbeat, versioned transitions, and owner-scoped status lookup.
- Immutable job payload binds action, owner, plan ID/digest, Package ID, version, scope, source, and approval digest.
- Dedicated worker class: `SoftwareUninstallWorker`.
- Dedicated executor: fixed WinGet executable resolved from the current user's packaged alias; `shell=False`/explicit Windows process creation, fixed argv, no model/user command fragments.
- Use the existing Windows Job Object/process-containment primitive. If containment cannot be established, do not resume the process.
- Backend must not elevate. Machine-scope uninstall may cause the normal Windows/UAC behavior of WinGet; the app/backend must not self-elevate or bypass it.
- Bounded execution timeout and shutdown/lease-loss cancellation. If process termination or state is ambiguous, transition to `UNKNOWN`.

Proposed WinGet invocation is a fixed argument vector using exact `--id`, `--exact`, version/scope constraints where supported by the installed WinGet CLI, `--silent`, and `--disable-interactivity`. Do not use `--force`, `--purge`, or arbitrary uninstall strings. Confirm exact CLI option compatibility in implementation tests before enabling execution.

## 7. Post-uninstall verification

Threat analysis and verification test mapping: `docs/threat-models/P6-611-POST-UNINSTALL-VERIFICATION.md`.

- After the single WinGet execution attempt completes, transition the job to `VERIFYING` and query installed state using the exact Package ID and version.
- Allow up to five read-only inventory checks, two seconds apart, to tolerate inventory propagation delay. The worker may use a lower bound in deterministic tests; production defaults remain five checks / two-second spacing. The constructor rejects more than ten checks and intervals above 30 seconds.
- Keep the job in `VERIFYING` during these checks. The UI must explain that it is waiting for another read-only inventory check and that no additional uninstall command will be sent.
- Stop checking immediately when the exact approved package version is positively absent.
- `SUCCEEDED` only when the exact selected package is positively absent and the execution result is not ambiguous.
- `FAILED` when the exact approved package version remains present after the bounded checks.
- `UNKNOWN` for timeout, process/containment failure, unparseable inventory after the bounded checks, storage/lease failure, cancellation, or any ambiguous outcome.
- Never auto-retry the side-effecting uninstall command or `UNKNOWN`; after an ambiguous terminal result, the user must refresh inventory before deciding what to do next.
- No `ACTION_REQUIRED` / user-click state is introduced: the fixed WinGet invocation uses `--silent` and `--disable-interactivity`, so a required interactive confirmation must not be inferred without concrete execution evidence.
- A nonzero exit code alone is not sufficient to determine whether the package was removed.

## 8. API proposal

- `GET /api/software/uninstall/inventory` — list installed candidates.
- `POST /api/software/uninstall/proposals` — accepts selected server-issued candidate ID; returns immutable plan and digest.
- `POST /api/software/uninstall/proposals/{plan_id}/approval` — creates exact-action TOTP challenge.
- `POST /api/software/uninstall/proposals/{plan_id}/approval/confirm` — consumes TOTP, durably reserves one uninstall job.
- `GET /api/software/uninstall/jobs` — owner-scoped bounded job list.
- `GET /api/software/uninstall/proposals/{plan_id}/job` — recover status after an ambiguous HTTP response.

All state-changing routes require the existing local Host/Origin/token protections and authenticated session. Responses expose fixed safe error codes, not process output or internal exception strings.

## 9. Diagnostics

Allowlisted events:

- `UNINSTALL_INVENTORY_STARTED/COMPLETED/FAILED`
- `UNINSTALL_PLAN_CREATED/REJECTED/EXPIRED`
- `UNINSTALL_APPROVAL_CHALLENGE_CREATED/DENIED/QUEUED`
- `UNINSTALL_WORKER_CLAIMED`
- `UNINSTALL_PRECHECK_COMPLETED`
- `UNINSTALL_EXECUTION_STARTED/COMPLETED`
- `UNINSTALL_POSTCHECK_COMPLETED`
- `UNINSTALL_JOB_STATE_CHANGED`

Allowed fields: Run/workflow/correlation IDs, plan/job IDs, package ID, version, scope, state, fixed result code, exit code, timeout/cancellation booleans. Never record TOTP, session/agent tokens, authorization nonce, command line, raw stdout/stderr, installer/uninstaller paths, or complete machine inventory.

## 10. Frontend

- Add a dedicated Uninstall section to the existing software workflow.
- Show inventory candidates with name, publisher/version when known, package ID, scope, and evidence/ambiguity warnings.
- Require explicit selection of one exact candidate.
- Show a review screen with package identity, scope, user-data caveat, and explicit confirmation before TOTP.
- Display queue/running/verifying/terminal states and Run ID.
- On `UNKNOWN`, clearly state “ผลการถอนยังยืนยันไม่ได้” and require inventory refresh; never offer automatic retry.
- Do not make the AI model or frontend authoritative for package identity or approval.

## 11. Tests and acceptance criteria

### Backend tests

- inventory parser fixtures: English and localized headers, duplicate IDs, missing IDs, unknown scope, malformed rows, nonzero exit, timeout;
- exact candidate selection and owner binding;
- plan canonical digest, expiry, tamper and stale-inventory rejection;
- Install approval cannot authorize Uninstall and vice versa;
- TOTP wrong/expired/replayed challenge and duplicate reservation;
- durable store unavailable/integrity/lease-loss behavior;
- wrong package/version/scope never reaches executor;
- process containment failure prevents process resume;
- executor receives only fixed argv and `shell=False`;
- one-shot semantics and no retry;
- post-check success/failed/unknown classification.

### Frontend tests

- exact candidate selection and ambiguity warnings;
- plan review displays the same package ID/version/scope as backend;
- TOTP flow and job polling;
- unknown outcome requires refresh and cannot trigger retry.

### Regression / CI

- Ruff, backend tests, TypeScript/frontend tests, existing workflow CI.
- Existing Install tests and behavior must remain unchanged.
- No test may inspect or uninstall real machine software; use fixtures, fakes, and spy executors.
- A real Windows uninstall is a separate target-machine acceptance step requiring the user to choose the exact package and explicitly confirm that action.

### Definition of done

- Inventory is read-only and exact enough to identify a single installed package.
- Approval binds the exact immutable Uninstall action.
- Only the dedicated worker can execute the fixed WinGet uninstall.
- Backend never elevates and model output never becomes a command.
- Post-uninstall verification produces SUCCEEDED/FAILED/UNKNOWN correctly.
- CI passes and Install regression tests remain green.
- No A4 Security Review work item is created or claimed complete.
