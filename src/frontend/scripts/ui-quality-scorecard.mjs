import { mkdir, readFile, writeFile } from 'node:fs/promises';

const reportPath = process.argv[2] ?? 'test-results/playwright-report.json';
const outputDirectory = 'test-results';
await mkdir(outputDirectory, { recursive: true });

let report = { suites: [] };
try {
  report = JSON.parse(await readFile(reportPath, 'utf8'));
} catch (error) {
  console.warn(`Playwright JSON report unavailable; recording NOT VERIFIED evidence: ${error.message}`);
}

function collectSpecs(suites, parents = []) {
  const rows = [];
  for (const suite of suites ?? []) {
    const titles = [...parents, suite.title].filter(Boolean);
    for (const spec of suite.specs ?? []) {
      const title = [...titles, spec.title].filter(Boolean).join(' › ');
      for (const test of spec.tests ?? []) {
        const statuses = (test.results ?? []).map((result) => result.status);
        const status = statuses.length === 0
          ? (test.status ?? 'unknown')
          : statuses.every((value) => value === 'passed')
            ? 'passed'
            : statuses.some((value) => value === 'failed' || value === 'timedOut')
              ? 'failed'
              : statuses.every((value) => value === 'skipped' || value === 'interrupted')
                ? 'skipped'
                : 'unknown';
        rows.push({ title, status });
      }
    }
    rows.push(...collectSpecs(suite.suites, titles));
  }
  return rows;
}

const tests = collectSpecs(report.suites);
const categories = [
  { name: 'Visual Hierarchy', weight: 15, match: null, reason: 'Primary/secondary emphasis and visual scan order require human inspection of fresh rendered screenshots.' },
  { name: 'Color & Contrast', weight: 10, match: /contrast|semantic text, status, and focus colors/i, reason: 'Automated contrast assertions only; semantic color meaning and all rendered states still need review.' },
  { name: 'Typography', weight: 10, match: /thai text remains usable|font|typography/i, reason: 'Automated font/viewport assertions do not establish overall type hierarchy or readability.' },
  { name: 'Spacing & Alignment', weight: 10, match: /layout|workspace shell|spacing|alignment|clipping/i, reason: 'Layout/overflow tests are partial evidence, not a full spacing-scale or alignment audit.' },
  { name: 'Component Consistency', weight: 10, match: null, reason: 'Cross-screen component variants and design-token consistency require visual comparison.' },
  { name: 'Navigation & Usability', weight: 10, match: /navigation|dashboard navigation|primary navigation/i, reason: 'Automated navigation tests cover exercised paths only; discoverability and overall usability need review.' },
  { name: 'Information Density', weight: 10, match: null, reason: 'Signal-to-noise balance and content prioritization require human review across key states.' },
  { name: 'Responsive Design', weight: 10, match: /mobile|responsive|viewport|overflow|320px|320x|compact widths/i, reason: 'Automated viewport and overflow assertions cover only the tested widths and states.' },
  { name: 'Interaction & Feedback', weight: 10, match: /keyboard|focus|interaction|controls|language switch|reduced-motion/i, reason: 'Playwright validates exercised browser interactions; real screen-reader behavior remains unverified.' },
  { name: 'Professional Polish', weight: 5, match: null, reason: 'Overall product finish, icon quality, and micro-detail consistency require human visual review.' },
];

function categoryResult(category) {
  if (!category.match) return { ...category, status: 'NOT VERIFIED', evidence: [] };
  const evidence = tests.filter((test) => category.match.test(test.title));
  if (evidence.length === 0) return { ...category, status: 'NOT VERIFIED', evidence: [] };
  const status = evidence.every((test) => test.status === 'passed')
    ? 'PASS'
    : evidence.some((test) => test.status === 'failed')
      ? 'FAIL'
      : 'NOT VERIFIED';
  return { ...category, status, evidence: evidence.map(({ title, status }) => ({ title, status })) };
}

const results = categories.map(categoryResult);
const counts = {
  passed: tests.filter((test) => test.status === 'passed').length,
  failed: tests.filter((test) => test.status === 'failed').length,
  skipped: tests.filter((test) => test.status === 'skipped').length,
  other: tests.filter((test) => !['passed', 'failed', 'skipped'].includes(test.status)).length,
};
const evidenceBacked = results.filter((item) => item.evidence.length > 0).length;
const failedCategories = results.filter((item) => item.status === 'FAIL').length;
const allVerified = results.every((item) => item.status === 'PASS');
const gate = failedCategories > 0 || counts.failed > 0 ? 'FAIL' : allVerified ? 'AUTOMATED EVIDENCE COMPLETE — HUMAN REVIEW STILL REQUIRED' : 'NOT VERIFIED';

let githubEvent = {};
if (process.env.GITHUB_EVENT_PATH) {
  try {
    githubEvent = JSON.parse(await readFile(process.env.GITHUB_EVENT_PATH, 'utf8'));
  } catch (error) {
    console.warn(`GitHub event payload unavailable; source commit falls back to checked-out SHA: ${error.message}`);
  }
}
const checkedOutSha = process.env.GITHUB_SHA ?? process.env.GIT_COMMIT_SHA ?? 'NOT PROVIDED';
const sourceSha = githubEvent.pull_request?.head?.sha ?? githubEvent.workflow_run?.head_sha ?? checkedOutSha;
const pullRequestNumber = githubEvent.pull_request?.number ?? null;
const runUrl = process.env.GITHUB_SERVER_URL && process.env.GITHUB_REPOSITORY && process.env.GITHUB_RUN_ID
  ? `${process.env.GITHUB_SERVER_URL}/${process.env.GITHUB_REPOSITORY}/actions/runs/${process.env.GITHUB_RUN_ID}`
  : 'Not available outside GitHub Actions';

const markdown = [
  '# Playwright UI Quality Evidence Report',
  '',
  '> This report measures deterministic Playwright evidence coverage. It does not invent or calculate subjective UI quality points. The approved 100-point UI Quality Gate still requires human visual evaluation and verification of all required evidence.',
  '',
  '## Run identity',
  '',
  `- Source commit: \`${sourceSha}\``,
  `- Checked-out commit: \`${checkedOutSha}\``,
  ...(pullRequestNumber ? [`- Pull request: #${pullRequestNumber}`] : []),
  `- Run: ${runUrl}`,
  `- Generated: ${new Date().toISOString()}`,
  '- Rubric: UI Quality Gate v1.0',
  '',
  '## Playwright results',
  '',
  `- Passed: ${counts.passed}`,
  `- Failed: ${counts.failed}`,
  `- Skipped: ${counts.skipped}`,
  `- Other / unknown: ${counts.other}`,
  `- Categories with mapped automated evidence: ${evidenceBacked}/10`,
  '',
  '## Ten-category evidence matrix',
  '',
  '| Category | Weight | Automated evidence | Evidence tests |',
  '|---|---:|---|---|',
  ...results.map((item) => `| ${item.name} | ${item.weight} | **${item.status}** | ${item.evidence.length ? item.evidence.map((entry) => entry.title + ' (' + entry.status + ')').join('<br>') : item.reason} |`),
  '',
  '## Quality Gate decision',
  '',
  `**${gate}**`,
  '',
  '- No numeric UI score is emitted: Playwright test pass rates are not equivalent to the rubric’s subjective category points.',
  '- Categories without mapped deterministic evidence remain NOT VERIFIED; they are not assigned guessed points.',
  '- A full PASS still requires total score strictly greater than 95/100, every category at least 90%, zero unresolved Critical defects, complete fresh evidence, and Product Owner acceptance.',
  '- Static screenshots and browser automation do not prove real screen-reader behavior. Assistive-technology validation remains a separate task.',
  '',
  '## Evidence limitations',
  '',
  ...results.filter((item) => item.status !== 'PASS').map((item) => `- **${item.name} — ${item.status}:** ${item.reason}`),
  '',
  '## Full test inventory',
  '',
  ...tests.map((test) => `- ${test.status.toUpperCase()}: ${test.title}`),
  '',
].join('\n');

await writeFile(`${outputDirectory}/ui-quality-scorecard.md`, markdown, 'utf8');
await writeFile(`${outputDirectory}/ui-quality-scorecard.json`, JSON.stringify({
  schemaVersion: 1,
  rubric: 'UI Quality Gate v1.0',
  sourceCommit: sourceSha,
  checkedOutCommit: checkedOutSha,
  pullRequestNumber,
  runUrl,
  generatedAt: new Date().toISOString(),
  playwright: counts,
  automatedEvidenceCategories: evidenceBacked,
  gate,
  categories: results.map(({ name, weight, status, reason, evidence }) => ({ name, weight, status, reason, evidence })),
  note: 'No subjective or weighted UI score is calculated from Playwright pass rates.',
}, null, 2), 'utf8');

console.log(`UI quality evidence report written. Playwright: ${counts.passed} passed, ${counts.failed} failed, ${counts.skipped} skipped. Evidence mapped: ${evidenceBacked}/10. Gate: ${gate}.`);
