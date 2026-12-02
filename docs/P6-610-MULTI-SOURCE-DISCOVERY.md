# P6-610 — Multi-source Software Discovery

## Status
**Implementation in progress (2026-12-01).** Read-only Scoop and explicit-intent npm adapters, authenticated secondary discovery, a WinGet-first orchestration endpoint, and frontend `search-all` integration are implemented. Secondary candidates remain metadata-only and cannot enter the WinGet install flow. Local verification passed; final GitHub CI and independent review remain release gates.

- Base: main at b86e5cd1b10f04af29be2aee666a378f0825fc36
- Branch: feat/P6-610-multi-source-discovery
- Scope: backend discovery adapters, strict candidate contracts, and Thai/English Chat presentation for source-attributed candidates.
- Existing WinGet install, approval, TOTP, release authorization, queue, worker, and verification paths remain unchanged.

## User outcome
When WinGet has no suitable candidate, the app can report candidates from other approved discovery sources, with source-specific evidence and limitations, so the user can choose what to investigate next without silently changing the install source.

## Source policy and ordering
1. Publisher's official website/documentation is the vendor-of-record for product identity, edition, supported OS, official channels, and current release evidence.
2. WinGet remains the primary Windows application catalog.
3. Chocolatey is a desired secondary Windows application source, but its own documentation says custom direct API queries are unsupported and only Chocolatey CLI/chocolatey.lib are supported. Because this task forbids invoking package managers and adding an unreviewed dependency, Chocolatey integration is DEFERRED until a supported read-only client path is approved.
4. Scoop is an optional secondary Windows application catalog; bucket/manifests are untrusted metadata and are never executed in this task.
5. npm is queried only when the requested item is explicitly a Node.js package or developer CLI. It is not a source for generic Windows desktop applications.
6. CDN URLs are never treated as registries or trust anchors. A CDN asset may be reported only when referenced by an official publisher page or a source candidate whose provenance is recorded.

## Required behavior
- Existing WinGet search/discovery routes remain unchanged. The authenticated `/api/software/discovery/search-all` endpoint performs WinGet-first lookup and invokes secondary discovery only after a successful empty result. The Chat UI uses this endpoint, preserves source identity, and requires a user click to select any candidate. Selecting WinGet continues through the original manifest-verification and install-approval flow; selecting Scoop/npm only displays metadata and limitations. Chocolatey is deferred.
- The frontend sets `explicit_node_intent` only when the original user message explicitly mentions npm, Node.js, or a Node package/tool/library/module/dependency. Gemini's suggested source does not grant npm intent.
- Search requests are strict, bounded, read-only, rate-limited, and use fixed HTTPS origins. No arbitrary user-supplied URL, hostname, registry, bucket, feed, or API endpoint is accepted.
- Normalize results into a backend-owned immutable candidate schema while retaining exact source identity and source-specific IDs.
- Candidate metadata includes product/edition, publisher (or explicit unknown), source and source package identity, exact version, official/source URL, installer origin/domain if published as metadata, architecture/scope only when explicitly evidenced, digest/integrity evidence when present, signature evidence only when independently checked, checked-at time, and explicit limitations/trust outcome.
- Missing evidence remains missing; do not infer publisher, scope, architecture, digest, signature, or trust status.
- Deduplicate only when identity evidence supports equivalence; otherwise show separate candidates.
- Preserve source ordering and provenance in the UI. Clearly distinguish VERIFIED CANDIDATE, CONDITIONAL, BLOCKED, and NOT FOUND.
- No download, installer staging, script retrieval, package-manager invocation, npm install, package lifecycle execution, or Windows host change.
- No automatic source switch after a user selects a candidate. Any future install adapter must bind exact source, source package identity, version, architecture, scope, artifact URL, digest, and method into a separate immutable approval contract.

## Source-specific constraints
### Chocolatey — deferred
- Official documentation states that custom direct OData queries are unsupported; only Chocolatey CLI and chocolatey.lib are supported query clients.
- This task does not invoke the Chocolatey CLI or add chocolatey.lib. Do not implement a raw undocumented OData client.
- Reopen only with a supported, read-only, bounded client design and separate review.

### Scoop
- Use only a fixed allowlisted official repository/bucket metadata source; do not accept arbitrary bucket URLs.
- Do not clone arbitrary repositories or evaluate manifest fields as code.
- Treat bucket maintainers, manifests, installer URLs, and hashes as untrusted claims until corroborated by publisher evidence.
- Unknown/custom buckets are out of scope.

### npm
- Only enable for explicit Node.js package/developer-tool intent.
- Use fixed npm registry metadata endpoints and strict package-name/scope validation.
- Record exact package version, dist integrity, repository/homepage ownership, maintainers, provenance/attestation fields when present, dependency hints when safely available, and lifecycle-script presence only when included in bounded metadata.
- Do not fetch dependency tarballs, execute scripts, or install packages.
- npm metadata/integrity is not equivalent to Authenticode publisher verification.

### Official publisher discovery
- Do not crawl arbitrary websites or follow model-supplied URLs.
- Only use official URLs established by trusted existing product identity evidence or a user-provided product name resolved through bounded search.
- Treat search-engine snippets as discovery hints, not trust evidence. A publisher claim requires a publisher-controlled page or repository.

## Security invariants
1. Discovery endpoints are read-only and cannot reach install, approval, staging, or worker handlers.
2. All external origins are fixed in backend code; user/model input cannot select a host, URL, repository, bucket, or registry.
3. Every HTTP request has bounded connect/read timeouts, response size, redirect policy, and concurrency/rate limits.
4. Redirects are rejected unless a source-specific policy explicitly validates the destination; default behavior is no redirects.
5. Strict schemas reject unknown fields and malformed/oversized query values.
6. Candidate source identity and evidence are immutable and preserved end-to-end; no cross-source identity coercion.
7. Missing, conflicting, stale, or unverifiable evidence never upgrades a candidate to VERIFIED.
8. Discovery failures are source-specific and observable without leaking tokens, raw response bodies, prompts, or secrets.
9. Existing WinGet-only approval digest and install adapter contracts are not modified by this task.
10. Discovery results never trigger download or execution.

## Acceptance criteria
- AC1: Existing WinGet routes and contracts remain unchanged; the separate authenticated `search-all` route performs WinGet-first orchestration.
- AC2: Explicit secondary Scoop search and the `search-all` fallback return clearly attributed CONDITIONAL candidates. The fallback occurs only after a successful empty WinGet result. Chocolatey remains deferred.
- AC3: npm results appear only for explicit Node.js/developer-tool intent; desktop-app requests never fall through to npm.
- AC4: source IDs, versions, origins, integrity fields, and evidence limitations are preserved exactly.
- AC5: duplicate/ambiguous identities remain separate rather than being incorrectly merged.
- AC6: invalid input, arbitrary URLs, unsupported sources, redirects, oversized responses, timeouts, rate limits, malformed JSON, and upstream failures fail closed per source without crashing the entire response.
- AC7: no HTTP path invokes WinGet, Chocolatey, Scoop, npm CLI, download/staging, installer, or script execution.
- AC8: tests prove discovery-only routes cannot create approval evidence, queue records, or worker calls.
- AC9: the Chat UI consumes `search-all`, shows source, version, and trust limitations, requires manual selection, and never routes Scoop/npm candidates to WinGet discovery or installation.
- AC10: CI, Ruff, backend tests, frontend tests/build, and applicable security checks must pass before PR is ready. Results are recorded after the final run.

## Test plan
- Positive: exact WinGet result; fallback Scoop; explicit npm CLI query; publisher corroboration.
- Negative: desktop request cannot query npm; arbitrary URL/host/bucket rejected; no fallback when WinGet has a valid exact candidate; unknown source rejected; missing publisher/hash remains conditional; source mismatch blocked.
- Boundary: query/name/version lengths, result counts, response sizes, timeout and concurrency caps, duplicate package IDs, prerelease versions.
- Failure injection: timeout, DNS/TLS error, 3xx redirect, 4xx/5xx, malformed/truncated JSON, invalid content type, oversized body, partial source outage.
- Isolation: spies assert zero calls to installer/download/staging/approval/queue/worker/package-manager handlers.
- Frontend positive: authenticated Chat search calls `search-all`; a WinGet click continues to the existing manifest flow; secondary candidates retain source/version/limitations and can be selected for review.
- Frontend negative: npm intent is false for ordinary desktop requests; malformed or install-authorized responses fail closed; selecting Scoop/npm makes zero manifest, proposal, approval, download, or install calls.
- Error privacy: synthetic exception text/traceback is absent from direct and orchestrated discovery responses; only fixed source/status codes are returned.
- Regression: all existing WinGet discovery, manifest, trust, approval and install tests remain unchanged and pass.

## Local verification (2026-12-01)
- PASS `npm test -- --watch=false` — 56 frontend tests passed, including the existing WinGet manifest/version/install approval path and rejection of exception details in source metadata.
- PASS `npm run test:e2e` — 19 desktop/mobile E2E tests passed.
- PASS `npm run build` — production build completed; Angular reported existing bundle and `app.css` budget warnings.
- PASS `python -m pytest ../../tests/backend -q` from `src/backend` — 737 passed, 15 skipped, including source-failure response privacy regressions.
- PASS `ruff check agent_backend ../../tests/backend` from `src/backend`.
- PENDING GitHub Actions for the final pushed commit; independent review remains pending.

## Explicit non-goals
- No Chocolatey/Scoop/npm install adapter. Chocolatey discovery is deferred pending a supported non-executing client.
- No installer download, staging, signature verification of downloaded binaries, or script inspection/execution.
- No machine-scope/admin/UAC/helper work.
- No changes to WinGet install authorization, TOTP, Release Authorization, queue, worker, or post-install verification.
- No arbitrary web crawling, arbitrary registry/bucket support, or new AI provider.
- No changes to chat history persistence or diagnostics retention.
- No claim that a package is safe solely because it appears in a registry.
- No secondary-source installer adapter or automatic source switching is added by the frontend integration.
