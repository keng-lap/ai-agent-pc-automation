# UI Benchmark Reference Set

**Purpose:** Compare AI Agent PC Automation against mature, shipped SaaS interfaces using repeatable visual patterns. These references are design benchmarks, not a claim that the products share a verified numerical UI score.

## Reference products and patterns

| Reference | Study these patterns | Apply to our screens |
|---|---|---|
| [Linear](https://linear.app) | Quiet visual chrome, strong hierarchy, compact but readable work lists, keyboard-oriented workflows | Dashboard, Workflow Builder, navigation |
| [Vercel](https://vercel.com) | Restrained color, status as information, clear deployment/error states, concise operational metadata | Job Monitor, install progress, error/unknown states |
| [Stripe](https://stripe.com) | Precise tables, aligned values, clear grouping, predictable forms and confirmation states | Software Install/Uninstall, package/version details |
| [Supabase](https://supabase.com) | Developer-console navigation, grouped settings, consistent component patterns | Settings, diagnostics, developer-facing configuration |
| [Notion](https://notion.so) | Helpful empty states, progressive disclosure, readable content and clear next steps | Chat, first-run guidance, empty/loading states |

### Screenshot libraries

- [SaaSUI — 354 real dashboard screens](https://www.saasui.design/best-saas-dashboard-ui-inspiration)
- [SaaSUI — real SaaS design-system examples](https://www.saasui.design/saas-design-system-examples)
- [SaaSUI — broader product UI inspiration](https://www.saasui.design/saas-design-inspiration)
- [2026 SaaS dashboard pattern roundup](https://adminlte.io/blog/saas-dashboard-design-examples/)

The galleries are discovery aids. Before adopting a pattern, inspect the original product or a clearly attributed screenshot and confirm the pattern fits our product's user/task context.

## Benchmark rules

1. Compare the same screen purpose and state. Do not compare our synthetic API-unavailable screen with a fully populated production dashboard and treat the data difference as a design defect.
2. Borrow the design decision, not the brand styling. Preserve our existing Angular architecture, tokens, Thai-first language, and safety boundaries.
3. Do not copy logos, illustrations, proprietary assets, or distinctive branded compositions.
4. Do not invent public ratings or numerical scores for reference products. Score our application only against the repository's 100-point rubric.
5. Every proposed change must identify: our screenshot, the reference pattern, the visible gap, user impact, and a bounded recommendation.
6. Separate screenshot-observable findings from items requiring interaction tests or measured accessibility tools.
7. Keep critical privacy, safety, and operational-trust blockers above any numerical score.

## Screen-to-reference mapping

| Our screen | Primary reference | Benchmark questions |
|---|---|---|
| Dashboard / Chat | Linear + Notion | Is the primary action obvious? Is the page calm? Does the empty state guide the next safe step? |
| Workflow Builder | Linear + Supabase | Are canvas, properties, and safety notes visually separated? Is metadata readable without dominating the workflow? |
| Job Monitor | Vercel | Can users identify running, completed, failed, pending, and unknown states without relying on color alone? |
| Software Install / Uninstall | Stripe + Vercel | Are package identity, version, scope, source, approval, and result easy to scan? Are destructive actions unmistakable? |
| Settings | Supabase | Are settings grouped predictably with consistent controls and concise explanations? |
| Chat | Notion | Is the conversation readable, and are suggestions/empty states useful without competing with the user's task? |

## Review procedure

1. Capture our current screens with synthetic fixtures at desktop (1440×900) and mobile (390×844).
2. Select a small reference set for the same screen purpose; record source URL and capture date when using a specific screenshot.
3. Compare hierarchy, typography, spacing, density, status communication, forms/tables, empty/error states, and responsive behavior.
4. Score our screenshots with `rubric.md`; do not score the reference product unless a separate, evidence-based evaluation is explicitly performed.
5. Prioritize categories below 90%, but fix critical blockers regardless of score.
6. Implement a bounded change, rerun deterministic tests, recapture, and report before/after scores with evidence.
7. Keep visual review advisory. CI, accessibility automation, and human approval remain separate evidence sources.

## Current benchmark baseline — PR #204

The latest reviewed screenshot set is the `ui-review-screenshots` artifact from CI run [#2324](https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/47569509489), captured at commit `9ffb8f9929e4a844fa91e344bb2d2ba8e57a4f80`.

The manual screenshot-only estimate is **88/100**. Category scores and evidence are recorded in [reports/PR-204.md](reports/PR-204.md). This is a human/AI visual estimate, not an automated benchmark result, Lighthouse score, axe result, or WCAG conformance claim.
