# Threat Model — P6-613 Pre-install Disk Space Check

- **Status:** Draft for task-level review
- **Author:** Coding assistant
- **Reviewer:** Not assigned; no independent A4 review requested or claimed
- **Date:** 2026-12-06
- **Base commit:** `56eed17ab8078a5f3a3a0554919a3ba8560bfa1b`
- **Scope:** Read-only fixed-drive capacity reporting, Setup List pre-approval refresh, and worker-side staging-volume rechecks
- **Applicable decisions:** `docs/PHASE-6.md`, `docs/P6-612-LIVE-ENABLEMENT-DECISION.md`, `docs/SECURE-DEVELOPMENT-STANDARD.md`

## 1. Intended behavior and non-goals
Report current free/total capacity for Windows local fixed drives, mark the staging volume, refresh before bundle proposal creation, and recheck before installer staging and immediately before consuming the one-shot execution release authorization.

Non-goals: drive-content enumeration, free-space reservation, installed-size prediction, destination inference, Defender/SmartScreen/AMSI interaction, privilege elevation, new external destinations, or changing bundle approval/TOTP semantics.

## 2. Assets and security objectives
| Asset | Why it matters | Required protection |
|---|---|---|
| Local drive metadata | Reveals limited machine configuration | Return only drive letter and byte totals; no labels, serials, paths, or file inventory |
| Bundle approval flow | Must not start on an unverifiable staging volume | Refresh before proposal creation; fail closed when the staging volume is unavailable |
| One-shot install release authorization | Must not be consumed when staging cannot proceed | Recheck after download and before authorization consumption |
| Installer staging area | Must remain within the existing bounded work root | No caller-supplied paths; no elevation; no path exposure |

## 3. Actors and trust boundaries
| Actor/component | Trust level | Inputs/outputs | Boundary controls |
|---|---|---|---|
| Browser Setup List | Untrusted client | Displays snapshot and initiates refresh | Authenticated API; frontend state is not authorization |
| FastAPI storage endpoint | Trusted local backend | Returns fixed-drive capacity snapshot | Existing session dependency; no input path; bounded response schema |
| Windows logical-drive APIs | OS metadata source | Drive mask and drive type | Enumerate logical roots only; include DRIVE_FIXED only |
| Python disk usage reader | OS capacity source | Total/free bytes per fixed root | Validate non-negative and free <= total; skip inaccessible roots |
| Install worker | Trusted bounded executor | Rechecks staging volume | Backend-owned work root; fail before stage/dispatch if unavailable or zero free |
| WinGet installer | Untrusted package behavior | May choose its own final destination | Do not assume staging volume equals final destination; no invented size/destination |

## 4. Data-flow trace
1. Browser requests `GET /api/system/storage` with the existing local session.
2. Authenticated route derives the staging work root from backend settings; no client path is accepted.
3. Backend enumerates Windows logical drive letters and keeps only `DRIVE_FIXED`.
4. Backend calls `shutil.disk_usage` per root and validates the result.
5. Response contains only `drive`, `total_bytes`, `free_bytes`, and `is_staging_volume`, plus availability, reason, and timestamp.
6. Before creating bundle child proposals, Setup List refreshes and requires an available snapshot with a staging-volume marker.
7. Worker refreshes before staging and again after download immediately before consuming the one-shot release authorization.
8. No drive snapshot grants approval, changes the immutable bundle digest, or bypasses existing WinGet manifest SHA-256/AuthentiCode checks and TOTP.

## 5. Threats and abuse cases
| ID | Threat / abuse case | Impact | Mitigation / invariant | Test ID | Residual risk |
|---|---|---|---|---|---|
| T-01 | Unauthenticated local caller reads machine capacity | Limited machine metadata disclosure | Route is included under existing `require_session` dependency | Existing security/API auth tests | A fully compromised authenticated local session can read the same limited values |
| T-02 | Caller attempts to choose a path/drive to inspect | Path probing or arbitrary filesystem access | Endpoint accepts no query/body path; backend derives staging path | Endpoint path non-disclosure test | Local process compromise is out of scope |
| T-03 | Drive enumeration includes removable/network volumes | Incorrect or over-broad inventory | Keep only Windows `DRIVE_FIXED` roots | Fixed-drive enumeration test | Drive-letter aliases/mount points are not exhaustively modeled |
| T-04 | Drive becomes inaccessible or API fails | Stale/false capacity could authorize work | Explicit unavailable/partial state; approval fails closed if staging drive is not verified | Inaccessible drive and frontend error tests | A drive can become unavailable immediately after a successful read |
| T-05 | Disk fills between review and execution (TOCTOU) | Installer staging or execution fails | Recheck before stage and again before release-authorization consumption | Worker unavailable/zero-free tests | Capacity can still change after the last check |
| T-06 | Manifest or installer metadata omits required size/final target | False claim that enough space exists | Never infer size/destination; show unknown; only hard-block known zero-free/unavailable staging volume | UI copy and worker gate tests | Cannot detect all insufficient-space cases until trustworthy size and destination metadata exist |
| T-07 | Capacity values are malformed/impossible | Misleading display or unsafe decision | Validate totals/free values and reject impossible values | Invalid capacity test | OS API correctness is assumed |
| T-08 | Diagnostics expose local paths or excess machine details | Privacy leak | Log only availability, drive count, and capacity numbers; never log absolute paths, labels, serials, or file names | Diagnostics field assertions / code review | Exact free-byte values are still operational metadata |

## 6. Security invariants
- The endpoint MUST NOT accept a caller-supplied path or drive.
- The endpoint MUST NOT enumerate files, directories, volume labels, serials, or file contents.
- Only Windows local fixed logical drives are reported.
- Unknown/unavailable data MUST NOT be represented as zero bytes or success.
- Bundle proposal creation MUST NOT proceed unless the staging volume can be identified from a current snapshot.
- The worker MUST recheck staging capacity before staging and before consuming the one-shot release authorization.
- If staging is unavailable or reports zero free bytes, the affected item MUST fail before installer execution.
- Capacity snapshots MUST NOT grant approval, alter bundle TOTP binding, or bypass existing package integrity checks.
- The system MUST NOT claim the final install destination or required package size unless authoritative metadata provides them.
- No Admin/UAC elevation or new network destination is introduced.

## 7. Design decisions
| Decision | Chosen design | Alternatives rejected | Reason |
|---|---|---|---|
| Drive enumeration | Windows logical-drive mask + `GetDriveTypeW == DRIVE_FIXED` | Scan directories/volumes or query third-party services | Minimal read-only OS metadata |
| Capacity | Python `shutil.disk_usage` | Guessing from package metadata | Live OS capacity values |
| Staging mapping | Compare drive letter of backend-owned work root | Return absolute path to frontend | No path disclosure |
| Unknown package size/destination | Display unknown and disclose limitation | Invent threshold or assume staging == install target | Avoid false assurance |
| Execution recheck | Before stage and immediately before one-shot release consumption | Rely on stale frontend snapshot | Reduce TOCTOU window without changing approval contract |

## 8. Verification plan
| Test ID | Type | Expected result |
|---|---|---|
| S-01 | Positive | Fixed drives return total/free values and only matching staging drive is marked |
| S-02 | Negative | Removable/network drives are excluded |
| S-03 | Negative | Inaccessible/malformed drives are skipped or reported unavailable |
| S-04 | Boundary | Negative values and free > total are rejected |
| S-05 | Privacy | Endpoint JSON contains no absolute staging path |
| S-06 | Platform | Non-Windows returns explicit unavailable state without drive access |
| S-07 | UI | Free/total and staging label render in Thai and English; refresh and unknown states remain explicit |
| S-08 | Approval | HTTP error or missing staging marker prevents child proposal creation |
| S-09 | Worker | Unavailable/zero-free staging state fails before installer preparation and release authorization consumption |
| S-10 | Regression | Existing bundle dependency ordering, partial-failure continuation, one bundle TOTP, WinGet integrity, and worker containment tests remain green |

## 9. Privacy, logging, and retention
No new persistence. The endpoint response is transient. Runtime diagnostics may record only boolean availability, fixed-drive count, and staging free/total bytes; no path, volume label, serial number, username, or file inventory. Existing diagnostics controls and retention remain authoritative.

## 10. Residual risks and decisions required
- The actual installation target may differ from the staging drive.
- Package download/installed size is not consistently available in trusted WinGet metadata.
- Free space is subject to TOCTOU changes after any snapshot.
- The current hard block is limited to unavailable/unidentifiable staging volume or zero free bytes; it is not a proof that all installations have sufficient capacity.
- No independent A4 review is performed or claimed. The Product Owner has previously excluded a separate A4 task; normal PR/CI verification still applies.

## 11. Review disposition
- [x] Scope and source-of-truth decisions reconciled
- [x] Trust boundaries and data flow documented
- [x] Threats and abuse cases covered
- [x] Security invariants are testable
- [x] Negative tests are defined
- [x] Platform-specific evidence is identified
- **Disposition:** Draft pending PR review and applicable CI
