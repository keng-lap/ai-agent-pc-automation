# UI Screenshot & AI Review

## Purpose

Create repeatable, privacy-safe visual evidence for the Angular application and use a consistent rubric to review usability, visual hierarchy, accessibility, Thai text rendering, and responsive behavior.

This is an **advisory review process**. It does not change application runtime behavior, authorize Windows actions, or replace deterministic tests and human approval.

## Benchmark references

Use [`BENCHMARKS.md`](BENCHMARKS.md) to compare our screens with mature, shipped SaaS products (Linear, Vercel, Stripe, Supabase, and Notion). These are pattern references, not products with a shared verified numerical score. Record the source URL and exact visible pattern; score only our application with [`rubric.md`](rubric.md). The latest PR #204 screenshot-only review is in [`reports/PR-204.md`](reports/PR-204.md).

## Capture workflow

1. A pull request runs the existing Playwright E2E suite.
2. `ui-screenshots.spec.ts` captures the Thai-first application using synthetic fixtures only.
3. GitHub Actions uploads the candidate PNG files as the **UI review screenshots** artifact (14-day retention), including when another E2E test fails.
4. A reviewer downloads the artifact and evaluates it with `AI-REVIEW-PROMPT.md` and `rubric.md`.
5. Record findings in `reports/PR-<number>.md`. Each finding must identify the screenshot, visible evidence, impact, severity, and a concrete recommendation.
6. Fix approved findings in a follow-up PR and capture again.
7. Only screenshots explicitly accepted as the product baseline should ever be committed under `baseline/`.

## Current capture matrix

| Screen | Fixture / state | Viewport |
|---|---|---:|
| Dashboard / Chat | Unauthenticated, Gemini unconfigured | 1440×900 |
| Workflow Builder | Existing synthetic, non-executing prototype | 1440×900 |
| Job Monitor | Empty job lists, synthetic API responses | 1440×900 |
| Software Uninstall | Synthetic read-only inventory; no proposal or approval | 1440×900 |
| Dashboard / Chat | Unauthenticated | 390×844 |

The app currently exposes its default visual theme only in this capture suite. Do not claim dark-mode coverage unless a real supported theme is added and captured.

## Privacy and safety

- Never use a real conversation, account identity, email address, token, API key, TOTP, diagnostics log, package inventory, filesystem path, or other personal data in a screenshot fixture.
- Keep the authentication state disabled and mock the relevant API responses in Playwright.
- The uninstall fixture is read-only and the test must not call proposal, challenge, approval, or execution endpoints.
- Do not attach screenshots containing secrets or personal information to a PR. If a screenshot is contaminated, delete the artifact and fix the fixture/capture before review.
- Do not upload screenshots or repository content to a new external AI provider from CI. Any automated external review integration requires a separate Product Owner decision covering provider, data flow, credentials, retention, and cost.
- Do not commit every run's screenshots. GitHub artifacts are temporary candidate evidence; the baseline directory is curated and intentionally small.

## Review outputs

- Use `AI-REVIEW-PROMPT.md` as the review instruction.
- Score using `rubric.md` (100 points).
- Store a completed report under `reports/` using `REPORT-TEMPLATE.md`.
- Report objective defects separately from subjective design preferences.
- A high score never overrides a critical accessibility, privacy, safety, or functional defect.
