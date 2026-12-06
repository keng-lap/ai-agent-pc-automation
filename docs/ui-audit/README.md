# UI Screenshot & Review Evidence

## Purpose
Create repeatable, privacy-safe visual evidence for the Angular application and evaluate it using the canonical **UI Quality Gate v1.0** in `docs/UI-QUALITY-GATE.md`.

The canonical rubric has 10 categories and 100 points. `rubric.md` mirrors that standard; `REPORT-TEMPLATE.md` is the required scorecard format. Do not use the former six-category advisory rubric.

## Capture workflow
1. A pull request runs the existing Playwright E2E suite.
2. `ui-screenshots.spec.ts` captures the Thai-first application using synthetic fixtures only.
3. GitHub Actions uploads candidate PNG files as the `ui-review-screenshots` artifact (14-day retention).
4. A reviewer downloads the artifact and evaluates it against `rubric.md` and `docs/UI-QUALITY-GATE.md`.
5. Record findings and the 10-category scorecard in `reports/PR-<number>.md`.
6. Fix approved findings in a follow-up PR and capture again.
7. Only screenshots explicitly accepted as the product baseline should ever be committed under `baseline/`.

## Evidence coverage
The Playwright capture suite records its actual screen, theme, viewport, and state matrix in each run's artifact. Do not infer coverage from this document or claim a theme/state is covered unless a corresponding current-commit capture exists. The current automated capture suite includes desktop and mobile layouts and synthetic Job Monitor lifecycle scenarios; check the artifact inventory for exact coverage.

## Privacy and safety
- Use synthetic fixtures only. Never capture real conversations, identities, email addresses, tokens, API keys, TOTP values, diagnostics logs, package inventory, filesystem paths, or personal data.
- Keep authentication disabled and mock relevant API responses in Playwright.
- Uninstall fixtures are read-only; tests must not call proposal, challenge, approval, or execution endpoints.
- If a screenshot contains secrets or personal information, delete the artifact and fix the fixture/capture.
- Do not upload screenshots or repository content to an external AI provider. No external review integration or credentials are authorized.
- Do not commit every run's screenshots. GitHub artifacts are temporary candidate evidence.

## Review outputs
- Use `AI-REVIEW-PROMPT.md` only as a checklist for an authorized local reviewer; it does not replace the canonical gate.
- Score with the exact 10-category rubric in `rubric.md`.
- Store the completed scorecard under `reports/`.
- Report objective defects separately from subjective design preferences.
- Do not infer WCAG conformance, keyboard/screen-reader behavior, hover, or runtime correctness from screenshots.
- The implementation agent must not be the sole evaluator. If a separate evaluator is unavailable, record independent evaluation as **NOT VERIFIED** and do not claim formal PASS.
