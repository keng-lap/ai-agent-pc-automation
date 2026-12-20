# AWF-E02 — Fixed Workflow Node Registry Catalog

- **Status:** Implemented on branch `feat/AWF-E02-node-registry-catalog`; exact-head CI and review pending.
- **Parent Epic:** #260 — Workflow Definition, Node Registry & Data Foundation
- **Delivery card:** #345
- **Contract:** Registry v1.0; node contract version v1.0
- **Runtime owner:** C12-B / #291 / PR #338. This document does not create a second executor.

## 1. Purpose

Provide one backend-owned, versioned catalog describing the Workflow node types that the product may author, validate or execute. The catalog is metadata, not a plugin loader, capability-discovery result, authorization decision or execution dispatch surface.

The accepted AWF-P0-005 architecture requires stable node/capability IDs, versioned input/output schemas and platform requirements. C12-B already owns the fixed pure-control handlers; AWF-E02 adds the metadata contract around those handlers.

## 2. Registry entry contract

Each entry exposes:

- `type_id`: stable backend-owned identifier.
- `node_version`: explicit node contract version. A definition that omits the field receives the backward-compatible v1.0 default; unsupported versions fail closed at runtime preflight.
- `display_name` and bounded `description`: informational UI metadata.
- `input_schema` / `output_schema`: JSON Schema objects for typed configuration/output, or null when no executable contract is defined.
- `input_ports` / `output_ports`: fixed port IDs and direction.
- `supported_platforms`: platform compatibility of the node implementation, not proof that the complete Workflow Runtime or secure storage is available on that OS.
- `implementation_status`: `IMPLEMENTED` or `UNAVAILABLE`.
- `side_effect_class`: `PURE` or `CAPABILITY`.
- `required_capabilities`: stable capability IDs only; never permissions or credentials.
- `availability_note`: bounded explanation that does not disclose handlers or internal paths.

The API returns a registry version and a fixed ordered list. It does not return Python handler names, module paths, arbitrary executable identifiers, per-machine provider status, secrets, or user data.

## 3. v1.0 catalog

| Node type | Node version | Implementation | Side effect | Platform metadata |
|---|---:|---|---|---|
| `core.start` | 1.0 | IMPLEMENTED | PURE | Windows, macOS, Linux |
| `core.end` | 1.0 | IMPLEMENTED | PURE | Windows, macOS, Linux |
| `core.condition` | 1.0 | IMPLEMENTED | PURE | Windows, macOS, Linux |
| `capability.request` | 1.0 | UNAVAILABLE | CAPABILITY | None |

The three core nodes use bounded, OS-neutral logic. Platform metadata describes the node implementation only; the Workflow Runtime also depends on native secure storage and other platform infrastructure. A platform label never marks a provider AVAILABLE or grants authorization.

`core.condition` accepts only finite JSON scalar literals and a fixed comparison operator. It does not support expressions, variables, scripts, dynamic imports or model-selected handlers.

`capability.request` remains a reserved unavailable type. Its input/output schemas are null because no provider-specific contract has been approved. The runtime rejects it before queue state mutation. No side-effecting node is enabled by this catalog.

## 4. Runtime enforcement

- `NodeDefinition.node_version` is part of the immutable definition and therefore the definition digest.
- C12-B's existing `validate_registered_node` resolves the descriptor from the same fixed registry and checks the exact node version.
- Only entries marked IMPLEMENTED and PURE reach the existing fixed enum-to-function dispatch.
- Unknown type IDs are rejected by the closed NodeType schema; unknown versions and unavailable/capability entries fail closed.
- The catalog is not an authorization source. Capability readiness, policy, exact-action approval and native provider support remain separate gates.
- No Jobs/Bundles/process/installer/provider call is added.

## 5. Read-only API and consumers

Authenticated endpoint:

`GET /api/workflow-node-registry`

Response shape:

```json
{
  "registry_version": "1.0",
  "nodes": [
    {
      "type_id": "core.start",
      "node_version": "1.0",
      "implementation_status": "IMPLEMENTED",
      "side_effect_class": "PURE",
      "supported_platforms": ["windows", "macos", "linux"]
    }
  ]
}
```

The actual response includes the full entry fields defined above. The endpoint is read-only and requires the existing authenticated application session.

A typed Angular API client is provided for Workflow Studio consumers. The existing P6-603 Builder remains a synthetic in-memory prototype: its `trigger`, `ai`, `approval`, `script`, `install` and related palette types are not aliases for backend node IDs and must not be treated as executable. Wiring the visible Builder palette and Properties panel to this catalog is a separate UI integration step; the current client only establishes the typed read contract.

No AI workflow-generation API exists in the current implementation. Future AI proposals must emit only catalog `type_id` and `node_version` values, then pass the same backend definition validation. This task adds no AI provider, credential, outbound request or repository-data transfer.

## 6. Verification

Backend tests cover catalog version, stable type set, JSON schemas, platform metadata, unavailable capability semantics, no handler metadata, unsupported node-version rejection, authenticated API access and unauthenticated denial.

Frontend unit tests cover the typed read-only API client and GET route.

Exact-head Core CI, frontend tests/build, CodeQL and applicable platform workflows remain pending until the PR head is available. Local tests are NOT VERIFIED in the GitHub-only session. UI Quality Gate is not claimed as run because this slice does not change rendered Builder UI; a future visible Builder integration must follow `docs/UI-QUALITY-GATE.md`.

## 7. Authority and boundaries

- Accepted architecture: `docs/AWF-P0-005-CROSS-PLATFORM-ARCHITECTURE-ADRS.md`, ADR-001–005 and ADR-007.
- Workflow definition/run contract: `docs/AWF-C03-WORKFLOW-DEFINITION-RUN-CONTRACTS.md`.
- Runtime implementation: `docs/AWF-C12-B-DURABLE-WORKFLOW-RUN-STORE.md` and PR #338.
- Builder prototype boundary: `docs/P6-603-VISUAL-WORKFLOW-BUILDER-PROTOTYPE.md`.
- Repository engineering and CI rules: `AGENTS.md`.

No independent security review is created or claimed. No Publisher Verification is introduced.
