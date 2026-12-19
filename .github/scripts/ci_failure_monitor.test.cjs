"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  associatedPullRequestNumbers,
  buildReport,
  classifyFailure,
  failedJobs,
  findExistingReportComment,
  safeLabel,
} = require("./ci_failure_monitor.cjs");

const run = {
  id: 1234,
  run_number: 56,
  name: "Core CI",
  conclusion: "failure",
  head_branch: "feat/example",
  head_sha: "a".repeat(40),
  html_url: "https://github.com/keng-lap/ai-agent-pc-automation/actions/runs/1234",
};

test("safeLabel removes control characters and Markdown/mention injection characters", () => {
  assert.equal(safeLabel("hello\n@everyone [click](url) <tag>"), "hello everyone clickurl tag");
});

test("failedJobs includes only failed or timed-out jobs and steps", () => {
  const result = failedJobs([
    { name: "backend", conclusion: "failure", steps: [
      { name: "pytest", conclusion: "failure" },
      { name: "cleanup", conclusion: "success" },
    ] },
    { name: "cancelled job", conclusion: "cancelled", steps: [] },
    { name: "timeout job", conclusion: "timed_out", steps: [
      { name: "build", conclusion: "timed_out" },
    ] },
  ]);
  assert.deepEqual(result, [
    { name: "backend", steps: ["pytest"] },
    { name: "timeout job", steps: ["build"] },
  ]);
});

test("failedJobs bounds the number of jobs and failed steps", () => {
  const jobs = Array.from({ length: 12 }, (_, index) => ({
    name: `job-${index}`,
    conclusion: "failure",
    steps: Array.from({ length: 8 }, (_, step) => ({
      name: `step-${step}`,
      conclusion: "failure",
    })),
  }));
  const result = failedJobs(jobs);
  assert.equal(result.length, 8);
  assert.equal(result[0].steps.length, 5);
});

test("missing PR association returns no target and duplicate PR numbers are removed", () => {
  assert.deepEqual(associatedPullRequestNumbers({ pull_requests: [] }), []);
  assert.deepEqual(associatedPullRequestNumbers({ pull_requests: [
    { number: 12 }, { number: 12 }, { number: 13 }, { number: 0 }, {},
  ] }), [12, 13]);
});

test("duplicate workflow delivery finds the existing run comment", () => {
  const comments = [
    { id: 1, body: "unrelated" },
    { id: 2, body: "report <!-- ci-failure-monitor-run-1234 -->" },
  ];
  assert.equal(findExistingReportComment(comments, 1234).id, 2);
  assert.equal(findExistingReportComment(comments, 9999), undefined);
});

test("buildReport clearly identifies a failure on the current PR HEAD", () => {
  const body = buildReport({
    run,
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend", conclusion: "failure", steps: [
      { name: "pytest", conclusion: "failure" },
    ] }],
  });
  assert.match(body, /CURRENT HEAD/);
  assert.match(body, /backend/);
  assert.match(body, /pytest/);
  assert.match(body, /ci-failure-monitor-run-1234/);
  assert.match(body, /does not copy raw logs/);
});

test("buildReport marks an older commit as stale", () => {
  const body = buildReport({ run, prHeadSha: "b".repeat(40), jobs: [] });
  assert.match(body, /STALE RUN/);
  assert.match(body, /not evidence for the current PR commit/);
});

test("buildReport rejects cancelled, skipped, and neutral conclusions", () => {
  for (const conclusion of ["cancelled", "skipped", "neutral", "success"]) {
    assert.throws(
      () => buildReport({ run: { ...run, conclusion }, prHeadSha: run.head_sha, jobs: [] }),
      /Only failed workflow runs/,
    );
  }
});

test("buildReport sanitizes untrusted workflow, job, and step labels", () => {
  const body = buildReport({
    run: { ...run, name: "@all <img src=x>" },
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend @here", conclusion: "failure", steps: [
      { name: "[inject](javascript:alert(1))", conclusion: "failure" },
    ] }],
  });
  assert.doesNotMatch(body, /@all|@here|<img|javascript:|\[inject\]/);
});

test("classifyFailure identifies a single evidence-backed test, lint, or build category", () => {
  const cases = [
    [{ conclusion: "failure", steps: [{ name: "Run pytest", conclusion: "failure" }] }, "TEST_FAILURE"],
    [{ conclusion: "failure", steps: [{ name: "Ruff lint", conclusion: "failure" }] }, "LINT_FAILURE"],
    [{ conclusion: "failure", steps: [{ name: "Frontend build", conclusion: "failure" }] }, "BUILD_FAILURE"],
    [{ conclusion: "timed_out", steps: [] }, "TIMEOUT"],
  ];
  for (const [job, expected] of cases) {
    const result = classifyFailure({ run, jobs: [job] });
    assert.equal(result.classification, expected);
    assert.equal(result.confidence, "RULE_MATCH");
    assert.ok(result.ruleId);
  }
});

test("classifyFailure returns UNKNOWN for ambiguous, missing, or conflicting evidence", () => {
  const cases = [
    [{ conclusion: "failure", steps: [{ name: "Run lint and build", conclusion: "failure" }] }],
    [{ conclusion: "failure", steps: [{ name: "Run custom command", conclusion: "failure" }] }],
    [
      { conclusion: "failure", steps: [{ name: "Run pytest", conclusion: "failure" }] },
      { conclusion: "failure", steps: [{ name: "Ruff lint", conclusion: "failure" }] },
    ],
  ];
  for (const jobs of cases) {
    assert.equal(classifyFailure({ run, jobs }).classification, "UNKNOWN");
  }
  assert.equal(classifyFailure({ run: { ...run, conclusion: "cancelled" }, jobs: [] }).classification, "UNKNOWN");
});

test("buildReport includes deterministic classification but never claims a confirmed root cause", () => {
  const body = buildReport({
    run,
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend", conclusion: "failure", steps: [
      { name: "Run pytest", conclusion: "failure" },
    ] }],
  });
  assert.match(body, /Classification: TEST_FAILURE/);
  assert.match(body, /^- Metadata-only heuristic; this is not a confirmed root cause\.$/m);
});
