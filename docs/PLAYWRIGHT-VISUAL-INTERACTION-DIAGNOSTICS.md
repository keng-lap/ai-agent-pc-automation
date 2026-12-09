# Playwright Visual Interaction Diagnostics

## Goal

Capture and inspect every application view except the Workflow Builder, exercise only deterministic and non-destructive UI controls, and retain evidence that can be reviewed for visual and interaction defects.

## Scope

Included views:
- Chat / Dashboard
- Settings Center (including local language/theme controls and the expandable Gemini settings form)
- Job Monitor
- Software Uninstall (read-only empty synthetic inventory)
- Primary sidebar navigation: visit every safe destination, verify active state, and explicitly exclude Workflow Builder
- Sidebar states: expanded/collapsed desktop rail, mobile navigation drawer open/close, and profile popover open/close

Explicitly excluded:
- Workflow Builder (Product Owner request)
- Real install, uninstall, approval, and other machine-changing operations
- Logout, credential entry, API-key save/test, authenticator enrollment, and diagnostics publishing
- Any action that sends data to an external provider or changes the user's PC

## Execution model

The Playwright test runs against the local Angular app using the existing E2E web server. It stubs authentication, provider status, job lists, and uninstall inventory with synthetic data. It must never connect to the user's live WinGet inventory or invoke a machine-changing endpoint.

For each included view and viewport (desktop 1920x1080, desktop 1440x900, and mobile 390x844), the test:
1. Opens the sidebar/drawer and captures its expanded state.
2. Clicks each safe navigation destination, verifies the active destination, and captures the selected state; Workflow Builder is recorded as excluded.
3. Tests desktop sidebar collapse/expand and mobile drawer close/reopen behavior.
4. Navigates to the view and captures a before-state screenshot.
5. Inventories visible buttons and links by accessible name.
6. Clicks only approved safe controls (profile open/close, language, theme, expand/collapse provider settings, read-only job history tab).
7. Captures screenshots after safe interactions.
8. Records browser errors, failed requests, HTTP errors, URL, headings, control inventory, and action outcomes in `visual-interaction-diagnostics.json`.

Controls outside the safe allowlist are reported as `NOT TESTED` with a reason. A test must never click a button merely because it is visible.

## Evidence

Evidence is written under `src/frontend/test-results/ui-review/`:
- `<view>__<viewport>__<state>.png`
- `visual-interaction-diagnostics.json` (written incrementally and again in `finally`, including on failure)\n- Playwright failure context and `trace.zip` under `test-results/`

The CI artifact named `ui-review-screenshots` uploads the complete Playwright `test-results/` directory, including screenshots, incremental diagnostics JSON, failure context, and retained-on-failure traces. The artifact and report are tied to the workflow commit.

## Analysis and limitations

The test produces deterministic diagnostics and screenshots; it does not call Gemini, another AI provider, or an external evaluator. An AI-assisted visual review is performed only after a reviewer inspects the retained evidence in the authorized repository workflow. Do not claim autonomous AI analysis, independent evaluation, accessibility certification, or UI Quality Gate PASS based on this test alone.

Static screenshots do not prove keyboard, screen-reader, hover, or every dynamic state. Such behavior requires dedicated interaction/accessibility tests. The existing UI Quality Gate v1.0 thresholds and evidence requirements remain unchanged.
