# P6-613 — Pre-install Disk Space Check

## Status
Implementation proposal on branch `feat/P6-613-disk-space-check`, tracked by issue #217. This task is separate from PR #216.

## User journey
1. Setup List loads a read-only snapshot of local fixed-drive capacity.
2. Each drive shows free and total capacity. The volume used by the installer's staging directory is explicitly marked.
3. The user can refresh the snapshot. Creating bundle proposals refreshes it again and requires a readable staging volume.
4. Immediately before each approved install stages its installer, the worker refreshes capacity again. If the staging volume is missing, unreadable, or reports zero free bytes, that item fails before installer preparation; bundle processing can continue with independent items.
5. The UI never treats this capacity snapshot as proof that the final application destination has enough space.

## Data and privacy boundary
- Read only Windows logical-drive metadata and `shutil.disk_usage` capacity values.
- Include local fixed drives only; do not enumerate files, directories, volumes' contents, network shares, or removable media.
- API response contains drive letter, total bytes, free bytes, and whether the drive hosts the staging work directory. It never returns an absolute path, username, volume label, serial number, or file inventory.
- No elevation, UAC, external provider, new network destination, or persistent machine inventory.
- Non-Windows and unavailable states are explicit unknown/unavailable states, never fabricated zero-capacity readings.

## Size and destination limitations
WinGet manifests do not consistently provide trustworthy package download size, installed size, or final destination. Installer behavior may choose a destination dynamically. Therefore:
- Show drive capacity, but label package size and final destination as unknown when not reliably known.
- Do not derive package size from unrelated metadata or use arbitrary thresholds.
- The worker rechecks staging capacity immediately before staging. It blocks only when the staging volume cannot be identified/read or has zero free bytes. It does not claim to detect all possible insufficient-space cases.
- A future enhancement may block on insufficient capacity only when a package-bound required size and actual destination are both reliably established.

Threat model: [P6-613 Threat Model](P6-613-THREAT-MODEL.md).

## Verification plan
- Backend unit tests: fixed-drive mapping, staging-volume marking, inaccessible/malformed drives, impossible capacity values, non-Windows behavior, and path non-disclosure.
- Frontend unit tests: drive display, staging marker, refresh before proposal creation, and fail-closed behavior when the staging volume cannot be verified.
- Core CI: backend tests/Ruff, frontend unit tests, Playwright E2E, and production build.
- Worker changes must also pass the applicable Windows process-containment workflow. Windows-specific behavior is not verified by Linux tests alone.

## Preserved invariants
- One bundle-wide approval and one TOTP; no per-app approval change.
- Dependency order and independent-item continuation remain unchanged.
- Existing WinGet manifest SHA-256 and Authenticode integrity checks remain unchanged.
- Publisher Verification remains disabled.
- Backend/worker never elevate to Administrator.
