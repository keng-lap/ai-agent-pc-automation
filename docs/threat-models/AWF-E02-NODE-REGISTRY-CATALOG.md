# Threat Model — AWF-E02 Fixed Workflow Node Registry Catalog

- **Status:** Implementer-authored design/threat model; not an independent security review.
- **Issue:** #345 / Epic #260.
- **Base:** `13bb3d135ca7dd8cc5efd4c93329e05b77acf063`.
- **Scope:** Versioned fixed node metadata, authenticated read-only catalog API and runtime version enforcement.
- **Authority:** AGENTS.md; accepted AWF-P0-005 ADR-001–005 and ADR-007; C03 v1.0; C12-B / PR #338.
- **Non-goals:** Dynamic plugins, capability execution, provider discovery, AI workflow generation, Studio visual redesign, arbitrary code, Jobs/Bundles dispatch and machine-changing actions.

## 1. Assets and objectives

| Asset | Required property |
|---|---|
| Stable node identity/version | Backend-owned and immutable for a given catalog contract |
| Node schemas and ports | Strict, bounded, versioned and consistent with runtime validation |
| Implementation status | Cannot be forged by client or interpreted as authorization |
| Platform metadata | Describes node implementation compatibility only; never implies native provider readiness |
| Runtime handler mapping | Fixed backend mapping; no handler/module/path returned by API |
| Authenticated catalog endpoint | Read-only, authenticated, no owner data or mutation |
| Workflow definitions and historical digests | Existing immutable-version and digest behavior preserved |
| Jobs, Bundles and PC | No calls or behavior changes |

## 2. Trust boundaries

- Browser/Studio is an untrusted presentation client. Catalog data is informational; backend validation remains authoritative.
- The catalog module is trusted static backend metadata. It contains no dynamic import, plugin discovery or user-supplied handler name.
- The Workflow Definition API requires the existing authenticated SessionPrincipal.
- The runtime worker is the only consumer that may execute nodes, and it still dispatches only fixed PURE implementations.
- Capability availability and authorization are separate systems. This catalog does not query providers or grant permissions.

## 3. Abuse cases and controls

| Threat | Control | Required test/evidence |
|---|---|---|
| Unauthenticated caller enumerates runtime catalog | Require existing session dependency on GET route | API test expects auth failure |
| Client forges a node type/version | Closed NodeType schema; exact node_version lookup in runtime preflight | Unknown type/schema and version-mismatch tests |
| Client marks an unavailable node executable | Implementation status is backend-owned; runtime rejects UNAVAILABLE or CAPABILITY entries | Capability node rejection before queue mutation |
| Platform label is mistaken for provider readiness | Documentation and API note state compatibility only; capability registry/policy remain separate | Contract assertions and documentation review |
| Catalog leaks handler internals | DTO has no handler/module/executable fields | API response allowlist test |
| Catalog endpoint mutates workflow state | GET-only route; no store access | Zero Job/store calls in API test; route inspection |
| Schema metadata drifts from actual runtime validation | Runtime resolves same fixed registry entry and checks node version before config handler | Registry/runtime compatibility tests |
| Old definitions break when node_version is absent | Backward-compatible v1.0 default; no destructive migration | Existing C03/C12-A definition tests and full backend suite |
| New metadata weakens existing run or side-effect boundary | Only PURE entries with IMPLEMENTED status are executable; capability.request remains unavailable | Existing queue rejection and zero-call regression tests |

## 4. Data flow

Authenticated local request → LocalWebSecurityMiddleware → require_session / SessionPrincipal → fixed read-only catalog serialization → client.

Workflow execution remains unchanged in shape: immutable definition snapshot → fixed Node Registry lookup → exact node-version and implementation-status checks → existing pure enum-to-function handler. Catalog data never selects a handler.

## 5. Invariants

1. Catalog output contains metadata only.
2. Only authenticated callers can read the catalog.
3. The API never mutates a workflow, run, job or bundle.
4. Unknown node types and versions fail closed.
5. Only IMPLEMENTED + PURE entries may reach the existing pure-control handlers.
6. UNAVAILABLE or CAPABILITY entries cannot be queued/executed.
7. Supported-platform metadata does not imply secure-storage, runtime or capability availability.
8. No provider calls, outbound data transfer, secrets, prompts, raw logs or PC actions are introduced.
9. Existing historical workflow definitions without node_version resolve to the explicit v1.0 compatibility default; existing stored digests are not rewritten by this task.

## 6. Verification plan

- Unit: registry version, fixed node set, input/output schemas, port metadata, platform metadata, status/side-effect class and unsupported version.
- API: authenticated GET, unauthenticated denial, response allowlist, no handler metadata and no store/Job side effects.
- Frontend: typed API client GET contract test.
- Regression: C03 definition validation, C12-A storage/versioning and C12-B queue/runtime tests.
- CI: Core CI, CodeQL and applicable platform workflows on the exact PR HEAD.
- Local checks: NOT VERIFIED until run in a matching local checkout/runtime.

## 7. Residual limitations

- Workflow Studio's P6-603 palette remains a frontend-local prototype and is not yet mapped to backend node IDs. The typed Angular client is the integration boundary only; a visible palette/Properties integration requires a separate UI task and UI Quality Gate evidence.
- There is no AI workflow-generation consumer/API yet. This task establishes the versioned backend contract only.
- Runtime storage/provider support remains platform-dependent. Node-level platform metadata must not be read as full application support.
- This is not an independent security review, penetration test or certification.
