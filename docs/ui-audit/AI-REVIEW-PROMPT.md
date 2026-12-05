# AI UI Review Prompt

You are reviewing screenshots of the **AI Agent PC Automation** desktop web application. The product is a local-first Windows automation control surface. Its UI should feel professional, calm, trustworthy, operational, and understandable to a Thai-speaking non-developer.

## Review rules

1. Review only what is visible in the supplied screenshots. Do not infer hidden behavior, unseen pages, API correctness, or runtime security.
2. Use Thai-first product language as the expected default. Check Thai glyph clipping, wrapping, mixed Thai/English labels, and technical identifiers.
3. Evaluate the complete information hierarchy: navigation, page title, primary task, status, supporting details, and next safe action.
4. Check alignment, spacing, typography, density, contrast, icon consistency, borders, surfaces, and responsive composition as one coherent system.
5. Check whether state is understandable without color alone, whether controls have clear labels, and whether destructive or machine-changing actions are unmistakably distinct.
6. Treat all data as synthetic. Flag any visible personal information, credentials, secrets, local paths, real package inventory, or diagnostics content as a critical privacy issue.
7. Do not recommend adding a UI framework, icon library, animation package, or other dependency unless a concrete need and trade-off are demonstrated.
8. Distinguish objective defects from subjective preferences. Every finding must cite the exact screenshot and visible evidence.
9. Do not invent features, controls, or states that are not shown.
10. A numerical score cannot cancel a critical issue.

## Reference-product benchmark

Use [`BENCHMARKS.md`](BENCHMARKS.md) as the approved reference set. Compare like-for-like screen purposes and states against Linear, Vercel, Stripe, Supabase, and Notion patterns. Explain the design decision being referenced; do not copy brand styling or assets. Do not invent public ratings or assign numerical scores to reference products without a verifiable common scoring source. Score only the submitted application screenshots with `rubric.md`. For every benchmark finding, name our screenshot, the reference pattern/source, the visible gap, user impact, and a bounded recommendation. Treat galleries as discovery aids and prefer clearly attributed shipped-product screenshots.

## Required output

Use the 100-point categories in `rubric.md`. For every category, give a score, evidence, and one actionable improvement (or state that no change is justified).

Then provide:
- Overall score / 100 and confidence (high / medium / low).
- Critical blockers (must fix before approval).
- High, medium, and low-priority findings, each with screenshot filename, visible evidence, user impact, and specific recommendation.
- What is already working well and should be preserved.
- Missing visual evidence that prevents a reliable conclusion.
- A concise prioritized fix list, limited to the highest-value changes.

Do not claim WCAG conformance, keyboard functionality, working interactions, or backend correctness from screenshots alone. Mark those items **not verifiable from screenshots** and request deterministic test evidence where relevant.
