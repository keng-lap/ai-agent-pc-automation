# AWF-P0-003 — Existing Chat, Workflow Builder and Job Monitor Contracts

**Status:** Source-backed discovery draft  
**Task:** [#270 — Document existing Chat, Workflow Builder and Job Monitor contracts](https://github.com/keng-lap/ai-agent-pc-automation/issues/270)  
**Parent epic:** [#258 — Architecture Discovery & Product Baseline](https://github.com/keng-lap/ai-agent-pc-automation/issues/258)  
**Architecture map:** [PR #274](https://github.com/keng-lap/ai-agent-pc-automation/pull/274)  
**OS dependency inventory:** [PR #275](https://github.com/keng-lap/ai-agent-pc-automation/pull/275)  
**Baseline:** `main` at inspection time; source links below point to `main` and should be pinned to the reviewed commit during final acceptance.

## 1. Executive summary

The current application already has three related but materially different capabilities:

1. **Chat is implemented** as a local Angular workspace connected to a FastAPI endpoint and the configured Gemini provider. The response is schema-validated and returns a normalized intent/result contract. Conversation turns are held in a bounded, process-local in-memory store with expiration; they are not a durable conversation database.
2. **Workflow Builder is a UX prototype only.** It supports editing a local graph (nodes, ports, edges, branches, selection, deletion, movement, zoom and panels), but graph data is synthetic/in-memory, resets on reload, and has no Workflow Definition API, persistence, publish or execution connection.
3. **Job Monitor is partially real today.** It reads existing PC install/uninstall job APIs and a generic authenticated read-only Job Status API. A separate Bundle Monitor reads actual bundle status and event APIs. None of these is yet a general Workflow Run Monitor with workflow version, current node, per-node execution state or a workflow execution engine.

**Product implication:** extend the existing application shell, API client, and proven job-status infrastructure. Do not replace Chat or PC job monitoring with a second unrelated workspace. The production Workflow Studio and Workflow Run Monitor need new, explicitly versioned workflow contracts and a separate execution runtime.

## 2. Capability matrix

| Capability | Current state | Evidence / contract | Gap before production Workflow Studio |
|---|---|---|---|
| Chat UI and local API | Implemented | Angular Chat workspace; `POST /api/chat` | Durable, owner-bound conversation persistence and provider abstraction require separate decisions if product scope demands them. |
| Structured assistant intent | Implemented | `GeminiConversationResponse` schema includes conversation/system help/software install/remove/environment intents | Model output is advisory data; it is not a workflow graph, tool dispatch command or authorization. |
| Conversation history | Partial | `GET /api/chat/{conversation_id}`, `DELETE /api/chat/{conversation_id}`; in-memory store | Process restart, TTL expiry, eviction and multiple processes do not provide durable history. No owner binding is visible in these route signatures. Review before expanding retention or exposing shared history. |
| PC software discovery/install/uninstall | Implemented, Windows-oriented | Dedicated typed discovery, proposal, approval, job and uninstall APIs in `ChatApi`; existing fixed backend adapters/workers | Preserve exact-action approval, TOTP where currently required, bounded execution, integrity controls and Windows-specific capability gates. These are not generic workflow nodes. |
| Workflow Builder graph editing | Prototype | Angular component with local node/edge models and synthetic seed graph | No persisted workflow definition, schema version, API, draft lifecycle, validation service, publication or run binding. |
| AI-generated workflows | Not implemented in this surface | Prototype document explicitly excludes Agent-generated workflow API/provider call | Requires separate AI-to-workflow contract, strict validation, user review/editing and no automatic execution/approval. |
| Generic Job Status API | Implemented, read-only | `GET /api/jobs`, `GET /api/jobs/{job_id}`; owner-scoped SQLite records | Records generic bounded background jobs; not linked to Workflow Definition/Workflow Run or node execution. |
| Install/uninstall monitor | Implemented | Polls install and uninstall job endpoints every 5 seconds | Separate domain-specific status contracts remain; normalize only through a deliberate API design, not by hiding source semantics. |
| Bundle monitor | Implemented for install bundles | Bundle status + paginated event API; monitor polls every 2 seconds | Bundle child execution is not a general workflow run or reusable Node execution record. |
| Workflow Run Monitor | Not implemented | P6-605 document contains only synthetic workflow run fixture concepts | Needs backend Workflow Run/Node Run contracts, durable events, safe logs, lifecycle, retention, authorization and read-only monitoring API. |

## 3. Chat contract

### Frontend

- Main API client: [`chat-api.ts`](../src/frontend/src/app/chat/chat-api.ts).
- Chat submission: `ChatApi.sendMessage(message, language, conversationId)` → `POST /api/chat`.
- History retrieval: `GET /api/chat/{conversationId}`.
- Clear conversation: `DELETE /api/chat/{conversationId}`.
- Typed response includes `request_id`, `gemini_response`, `gemini_raw_json`, provider/model metadata and provider-connected status.
- The normalized conversation response carries schema version, user-facing message, intent, status, package/environment data, checks, notes and clarification fields.

### Backend

- Router and schemas: [`chat.py`](../src/backend/agent_backend/chat.py).
- `POST /api/chat` rejects requests if the Gemini provider is not configured, sends bounded conversation context to the provider, validates the returned JSON against `UniversalConversationResponse`, and performs at most one bounded schema-correction attempt.
- Malformed/untrusted provider output is not accepted as a valid structured response. Provider errors are sanitized into HTTP 502 responses.
- Only after validation are the user/assistant turns appended to the in-memory conversation store; context is bounded to `MAX_CONTEXT_PAIRS`.
- Conversation store has TTL expiry and a maximum conversation count; it is process-local and guarded with locks.
- `GET /api/chat/{conversation_id}` returns 404 when the process-local conversation is absent/expired.
- `DELETE` removes the conversation from the in-memory store.

### Chat → PC automation boundary

Chat intent interpretation is distinct from the machine-changing APIs. Software discovery, proposal creation, approval challenge/confirmation, bundle approval, install job status, uninstall inventory/proposal/approval and plan review/approval are separate typed methods in `ChatApi` and corresponding backend routers.

The Chat model response is not itself an approval and must not dispatch arbitrary commands. Continue using fixed backend-owned API/tool identifiers, strict schemas, policy checks, exact-action approvals and bounded adapters. Preserve existing Windows install/uninstall behavior. Do not introduce Publisher Verification; the Product Owner's explicit decision remains binding.

### Chat known gaps / decisions needed

- Conversation data is not durable and is not shown to be owner-bound at the route layer. Before enabling multi-user/shared organization history, define owner/tenant authorization, retention, deletion, encryption and migration.
- Gemini is directly represented in the API response and settings contract. A provider-neutral interface is a possible future design decision, not an existing capability.
- Chat output includes raw JSON in the current response. Review whether this is required by the frontend/product contract before carrying it into any new cross-provider or workflow contract.
- Clarify whether conversation history should survive process restarts and how it should be retained/deleted. Do not silently persist it as part of unrelated Workflow Engine work.

## 4. Workflow Builder contract

### Current frontend implementation

- Component: [`workflow-builder.ts`](../src/frontend/src/app/workflow-builder/workflow-builder.ts).
- Template: [`workflow-builder.html`](../src/frontend/src/app/workflow-builder/workflow-builder.html).
- Prototype decision: [`P6-603-VISUAL-WORKFLOW-BUILDER-PROTOTYPE.md`](P6-603-VISUAL-WORKFLOW-BUILDER-PROTOTYPE.md).
- Node model is frontend-local: stable local ID, type, Thai/English labels/descriptions and canvas coordinates.
- Edge model is frontend-local: local ID, source node ID, source output port ID and target node ID.
- Node types include trigger, AI, approval, condition, software, script, install, batch install, success and blocked.
- Port IDs are next/yes/no. Conditional nodes expose yes/no outputs.
- Supports sample graph, add via click/drag, node movement, edge connection via pointer or accessible click flow, selection, label/description editing, deletion, zoom, canvas pan and full-screen/panel controls.
- UI validation rejects self-connections, duplicate edges, multiple edges into one input and cycles. These are client-side UX checks only and are not a trusted backend validation boundary.
- No API call or third-party graph dependency is used by the prototype. Graph state resets on reload.

### Explicit non-capabilities

- No workflow persistence or versioning.
- No backend workflow schema or definition API.
- No publish/draft/revision lifecycle.
- No server-side validation or authorization for graph topology.
- No Workflow Engine, node dispatch, scheduling, retries, cancellation or execution logs.
- No AI-generated workflow endpoint.
- Script/install/batch-install nodes are design-time concepts only; they do not execute anything.

### Production contract still required

A later, separately reviewed design must define at minimum:
- Versioned Workflow Definition schema and stable node/edge IDs.
- Typed node catalog and versioned input/output schemas.
- Validation rules, graph topology and cycle/branch semantics enforced by backend.
- Draft/revision/publish/disable lifecycle and ownership/sharing model.
- Explicit capability requirements and platform availability per node.
- Credential references without exposing secret material in graph JSON.
- Immutable run snapshot bound to a specific workflow version.
- AI generation as a draft proposal that the user can inspect/edit; never implicit publish, approval or execution.
- Migration and compatibility behavior for existing prototype node types.
- Import/export and organization sharing boundaries, if approved by product direction.

Do not choose a production graph library solely because it was used in the UX prototype. Follow the existing P6-603 comparison criteria and measure accessibility, Angular compatibility, maintenance, licensing, custom ports/edges, bundle size and graph performance.

## 5. Job Monitor and execution status contracts

### Generic Job Status API

- Backend: [`jobs_api.py`](../src/backend/agent_backend/jobs_api.py), [`job_store.py`](../src/backend/agent_backend/job_store.py).
- Contract: [`P6-602-JOB-STATUS-API-CONTRACT.md`](P6-602-JOB-STATUS-API-CONTRACT.md).
- Endpoints:
  - `GET /api/jobs?limit=25`
  - `GET /api/jobs/{job_id}`
- Requires an authenticated session and returns only records owned by the current principal.
- List is bounded to 25 jobs; each job has at most 20 bounded recent events. Messages/result codes are constrained and normalized.
- Uses local SQLite with WAL, full synchronous commits, owner-scoped idempotency and versioned state transitions, behind the secure storage adapter.
- Read-only: does not start, resume, retry, cancel, dispatch a worker or consume approval.
- States include QUEUED, STARTING, RUNNING, VERIFYING, REBOOT_REQUIRED, CANCEL_REQUESTED, SUCCEEDED, FAILED, CANCELLED and UNKNOWN.
- `UNKNOWN` is not a safe automatic retry signal.

### Job Monitor frontend

- Component/template: [`job-monitor.ts`](../src/frontend/src/app/job-monitor/job-monitor.ts), [`job-monitor.html`](../src/frontend/src/app/job-monitor/job-monitor.html).
- Uses Active and History views, search, selected-job detail and status counters.
- Generic `/api/jobs`, install jobs and uninstall jobs are polled independently every 5 seconds.
- Uses bounded RxJS polling and cancels subscriptions when the component is destroyed.
- When the generic job API fails, it clears the visible generic snapshot and shows an unavailable state rather than retaining fabricated success data.
- Install/uninstall histories remain separate views with their own availability and reconciliation states.

### Bundle Monitor

- Component: [`bundle-monitor.ts`](../src/frontend/src/app/bundle-monitor/bundle-monitor.ts).
- Reads bundle status and paginated event history from dedicated bundle APIs.
- Polling interval is 2 seconds while a bundle is selected.
- Bundle status is a distinct domain: bundle lifecycle, current item, topological order, child item state and bundle event stream.
- Bundle execution states include APPROVED, RUNNING, PAUSED_REBOOT, SUCCEEDED, COMPLETED_WITH_FAILURES, COMPLETED_WITH_UNKNOWN, FAILED and BLOCKED; child states include NOT_STARTED, QUEUED, CLAIMED, RUNNING, VERIFYING, SUCCEEDED, FAILED, UNKNOWN, REBOOT_REQUIRED and BLOCKED_DEPENDENCY.
- These records are not yet Workflow Run / Node Run entities. Reuse patterns and UI components, but do not mislabel bundle IDs as workflow run IDs.

### Workflow Run Monitor still missing

The P6-605 document described synthetic Active Jobs / Run History, workflow version, current node, per-node status/duration and sanitized sample logs, but explicitly stated no API, persistence, polling or execution. Those fields are design concepts only.

A production Workflow Run Monitor needs its own contract for:
- Workflow ID + immutable workflow version + run ID + initiating owner.
- Run lifecycle and timestamps, current node and bounded progress.
- Per-node run ID, node type/version, status, start/end/duration and normalized result.
- Ordered, bounded, redacted run/node events and log references.
- Owner/organization authorization, retention and deletion.
- Read-only monitor endpoints separated from start/cancel/retry/approve endpoints.
- Unknown/timeout/restart semantics that never imply automatic replay.
- Correlation IDs linking UI, workflow run, node run, worker and diagnostics without leaking secrets.

## 6. Reusable assets and integration boundaries

| Reuse | Why | Constraint |
|---|---|---|
| Existing Angular application shell/navigation | Chat, Workflow Builder, Job Monitor and Bundle Monitor are already integrated into the same application | Add capabilities into the existing shell; avoid a duplicate app/workspace without a product decision. |
| `ChatApi` typed HTTP client | Central existing frontend API client and domain interfaces | Split into focused services only when contract ownership/size justifies it; avoid duplicating endpoint definitions. |
| Existing authenticated session dependencies | Owner-scoped job API pattern exists | New workflow endpoints must apply explicit owner and organization authorization. |
| SQLite Job Store and bounded event pattern | Durable owner-scoped operational job records already exist | Do not reuse Job record as a Workflow Run by overloading `tool_id`; design explicit workflow entities/relations. |
| Job Monitor UI states and unavailable handling | Real polling/error states exist | Preserve honest unavailable behavior; no mock/fabricated execution states in production. |
| Bundle status/event API patterns | Existing parent/child execution state and event pagination are useful references | Bundle domain remains distinct; define generic workflow/node lifecycle only after reviewing both domains. |
| Existing fixed install/uninstall adapters | Real PC automation is already implemented in a bounded Windows path | Keep as explicit capability providers/nodes with the current approval/security boundary; do not expose shell/script execution. |

## 7. Regression-sensitive behavior

- Chat: schema validation, one bounded repair attempt, sanitized provider failures, context bounds, TTL/eviction, no secret exposure in settings, and clear/history behavior.
- Workflow Builder: graph edit operations, branch labels, rejection of invalid local edges, keyboard alternatives, narrow viewport, pan/zoom/full-screen, and explicit no-execution state.
- Generic Job Monitor: authenticated owner-only records, bounded responses, active/history partition, status labels, selected detail, five-second polling, unavailable state, and no fabricated records.
- Install/uninstall monitor: preserve separate job sources, domain-specific statuses, and post-job reconciliation behavior.
- Bundle Monitor: preserve bundle/child state, event sequence pagination, two-second polling, dependency ordering and pause/reboot semantics.
- PC automation: exact approval binding, no arbitrary shell, real installation only through the existing approved fixed adapter, and no Publisher Verification check.

## 8. Test and evidence map

| Area | Tests / evidence | Coverage demonstrated |
|---|---|---|
| Chat backend | [`test_chat.py`](../tests/backend/test_chat.py) | Gemini settings/key secrecy, provider/model selection, schema response, errors and conversation behavior. |
| Workflow Builder browser | [`workflow-builder.spec.ts`](../src/frontend/e2e/workflow-builder.spec.ts) | Node creation/connection/editing, keyboard movement, zoom, mobile viewport, direct port drag, unauthenticated navigation boundary and no-execution node types. |
| Job Status API | [`test_jobs_api.py`](../tests/backend/test_jobs_api.py) | Real persisted summaries, owner isolation, auth fail-closed, bounded limits and read-only/no-dispatch behavior. |
| Job lifecycle/store | [`test_job_lifecycle.py`](../tests/backend/test_job_lifecycle.py), [`test_job_store.py`](../tests/backend/test_job_store.py) | State transitions, lease/store behavior and persistence invariants. |
| Job Monitor frontend | [`job-monitor.spec.ts`](../src/frontend/src/app/job-monitor/job-monitor.spec.ts) | API data rendering, status labels, history, error/unavailable behavior and no mock data. |
| Bundle Monitor | [`bundle-monitor.ts`](../src/frontend/src/app/bundle-monitor/bundle-monitor.ts), relevant bundle API/tests | Dedicated bundle status/event contract; verify the full test file list when implementing changes. |

No local test commands were run for this documentation-only discovery task. The source and test references above identify existing coverage; they are not a claim that tests ran during this task.

## 9. Decisions and open questions for P0-005

1. Should Chat history remain ephemeral or become durable, owner-bound and optionally organization-shared? Define retention and deletion before implementation.
2. Should provider selection be abstracted behind a provider contract, or remain Gemini-only for the initial product release?
3. What is the canonical Workflow Definition schema and how are nodes versioned?
4. What is the lifecycle boundary between Workflow Definition, Workflow Run, Node Run, existing Background Job and Bundle Execution?
5. Which existing job status/event patterns can be generalized without conflating unrelated IDs, state machines or approval semantics?
6. What are the ownership/sharing permissions for personal vs organization workflows and runs?
7. How should Workflow Run and Node Run correlate with current PC install/uninstall and bundle child jobs?
8. Which workflow nodes are OS-neutral, and which advertise Windows/Linux/macOS capability availability?
9. How are AI-generated workflows kept as editable drafts and prevented from implicitly publishing, approving or executing?

## 10. Handoff state

- **Branch:** `docs/AWF-P0-003-chat-workflow-monitor-contracts`
- **Base:** `main` (verify exact base/head SHA on PR).
- **Changed files:** This document only.
- **Completed:** Source inspection of Chat API/backend, Workflow Builder component and prototype decision, Job Monitor, Bundle Monitor, generic Job API/SQLite store, relevant tests and E2E specs.
- **Local tests:** NOT RUN — documentation-only discovery.
- **Runtime behavior:** Unchanged.
- **PR / CI:** To be recorded after PR creation and checks trigger.
- **Remaining:** Review this map against Product Owner decisions and P0-001 architecture map; verify exact base commit and CI; address any source changes made since inspection; do not mark implementation Ready until P0-005 contracts are approved.

## 11. Next-agent pickup checklist

- [ ] Read issue #270, parent #258, PR #274, PR #275, `AGENTS.md`, and the linked P6-601/602/603/605 documents.
- [ ] Verify current main SHA and PR HEADs before changing anything.
- [ ] Confirm no other agent is editing this document or the same branch.
- [ ] Re-fetch source files and validate every contract claim against current main.
- [ ] Do not infer workflow persistence or execution from the prototype.
- [ ] Keep Chat history durability and sharing as explicit decisions; do not silently add storage.
- [ ] Keep generic jobs, install/uninstall jobs, bundle execution and workflow runs distinct unless an approved schema explicitly relates them.
- [ ] Update this issue with final PR, exact HEAD SHA, applicable CI status, findings and blockers.
- [ ] Do not merge without explicit Product Owner approval.
