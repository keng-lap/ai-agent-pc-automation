# P6-611 — Official Release First Manifest Discovery

- **Status:** Draft
- **Base commit:** `3d9c079fb395ed774ba9872e314388c6a9c8963e`
- **Scope:** Stop using GitHub's rate-limited REST Contents API to read `microsoft/winget-pkgs`; select release versions and corroborated installer URL/SHA-256 from the publisher's official release source when supported; retain the signed Microsoft WinGet catalog and pinned Microsoft manifest repository as fail-closed fallback.
- **Out of scope:** Authentication, TOTP, approval, authorization, install planning, queueing, worker, and WinGet execution changes.

## Assets and trust boundaries

| Asset | Trust treatment |
|---|---|
| Package ID and fallback latest version | Read from Microsoft's Authenticode-verified `source2.msix` catalog. |
| Official release version, asset URL, and SHA-256 | Read from the fixed official publisher GitHub Releases endpoint only when `PublisherUrl` identifies a supported GitHub repository; verify exact tag, release URL, asset URL, and SHA-256 against the selected WinGet manifest. |
| WinGet manifest fallback | Resolve a commit from the fixed Microsoft repository Atom feed, then fetch only exact manifest files from `raw.githubusercontent.com` at that immutable commit. Validate package ID/version/schema, installer URL, and SHA-256. |
| Installer bytes and publisher | Existing staging remains authoritative: compare downloaded bytes to the selected manifest SHA-256, verify Authenticode, and match signer identity to manifest Publisher before approval evidence. |
| Installation authorization | Existing exact-action TOTP, release authorization, queue, worker, and WinGet dispatch remain unchanged. |

## Failure behavior

- If official release metadata is unsupported, rate-limited, unavailable, or lacks a usable digest, use only the exact pinned Microsoft WinGet manifest as conditional fallback metadata.
- If the pinned manifest source, signed catalog fallback, package identity, or manifest validation fails, return unavailable/not-found; never construct a candidate from incomplete facts.
- If official and WinGet release facts conflict, return a source mismatch. Do not silently fall back across a detected mismatch.
- No retry/cache is added to conceal dependency on GitHub's REST API. Manifest reads use fixed GitHub web/Atom and raw-content origins, not `api.github.com/repos/microsoft/winget-pkgs`.

## Test plan

1. Official release supplies version choices and, after exact equality checks, its asset URL/digest populate the candidate.
2. A rate-limited/unavailable official release uses the signed-catalog latest version and pinned WinGet manifest as conditional fallback.
3. WinGet fallback requests are fixed-host, commit-pinned, bounded, and never call GitHub REST Contents/Commits endpoints.
4. Missing manifest files, invalid commit feed, raw-source errors, identity mismatch, and malformed digests fail closed.
5. Existing install/security suite proves no change to authorization or worker flow; hash and Authenticode checks remain before proposal evidence.
