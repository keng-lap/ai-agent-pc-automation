# Google Lighthouse CI — UI Baseline

## Purpose

Run repeatable Lighthouse audits against the Angular frontend on GitHub Actions and make the results readable from each frontend pull request.

## Scope and privacy

- Audits the local CI instance at `http://127.0.0.1:4200/`; it does not audit a public deployment.
- Uses Google Lighthouse through the pinned `@lhci/cli@0.16.1` package.
- Runs three Lighthouse collections and reports the median category score.
- Covers Performance, Accessibility, Best Practices, and SEO.
- Uses the local filesystem upload target. It does not use Lighthouse Server, temporary public storage, a public report URL, an AI provider, or external screenshot evaluation.
- Uploads the generated report directory only to the GitHub Actions artifact for the workflow run (14-day retention).
- Posts/updates one scorecard comment on same-repository pull requests. Fork pull requests do not receive a write-capable token and therefore publish the artifact only.

## Baseline policy

The initial integration is informational. All four category assertions use warning-only thresholds with a minimum of zero so that the first measured score establishes a baseline without unexpectedly blocking existing UI work.

Do not change these to error-level gates or raise thresholds until the Product Owner reviews actual reports and approves explicit budgets. Lighthouse scores are lab measurements and can vary with runner load; compare repeated runs and inspect the underlying audits rather than treating a single score as an absolute UX verdict.

## Workflow

- Workflow: `.github/workflows/lighthouse-ci.yml`
- Configuration: `src/frontend/lighthouserc.js`
- Trigger: frontend changes in pull requests, frontend changes pushed to `main`, or manual dispatch.
- Artifact: `lighthouse-report`
- PR comment marker: `<!-- lighthouse-ci-scorecard -->` (updated in place on subsequent runs).

## Limitations

The current baseline audits the unauthenticated root page only. Authenticated workspace screens, interactive flows, desktop-specific runs, real-device behavior, and the repository's 10-category UI Quality Gate require separate Playwright/evidence coverage. Lighthouse does not replace the approved UI Quality Gate, accessibility interaction tests, or Product Owner acceptance.
