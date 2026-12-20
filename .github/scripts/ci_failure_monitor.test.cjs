"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  associatedPullRequestNumbers,
  buildDiagnosticEnvelope,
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

test("safeLabel redacts common credential-shaped values before formatting", () => {
  const value = safeLabel("token=ghp_123456789012345678901234567890123456 Bearer abcdefghijklmnop");
  assert.doesNotMatch(value, /ghp_1234567890|abcdefghijklmnop/);
  assert.match(value, /REDACTED/);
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
    { name: "backend", conclusion: "failure", steps: [
      { name: "pytest", conclusion: "failure" },
    ] },
    { name: "timeout job", conclusion: "timed_out", steps: [
      { name: "build", conclusion: "timed_out" },
    ] },
  ]);
});

test("failedJobs bounds the number of jobs and failed steps", () => {
  const jobs = Array.from({ length: 12 }, (_, index) => ({
    name: "job-" + index,
    conclusion: "failure",
    steps: Array.from({ length: 8 }, (_, step) => ({
      name: "step-" + step,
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

test("classifier identifies test, lint, and build failures from failed step labels only", () => {
  for (const [name, expected] of [
    ["Run pytest suite", "TEST_FAILURE"],
    ["Run Ruff lint", "LINT_FAILURE"],
    ["Build frontend bundle", "BUILD_FAILURE"],
  ]) {
    const result = classifyFailure(run, failedJobs([{
      name: "backend",
      conclusion: "failure",
      steps: [{ name, conclusion: "failure" }],
    }]));
    assert.equal(result.category, expected);
    assert.equal(result.confidence, "MEDIUM");
    assert.equal(result.reasonCode, "FAILED_STEP_LABEL_MATCH");
  }
});

test("classifier returns UNKNOWN for unsupported or conflicting metadata", () => {
  const unsupported = classifyFailure(run, failedJobs([{
    name: "backend",
    conclusion: "failure",
    steps: [{ name: "Run custom script", conclusion: "failure" }],
  }]));
  assert.equal(unsupported.category, "UNKNOWN");
  assert.equal(unsupported.confidence, "NONE");

  const conflicting = classifyFailure(run, failedJobs([
    { name: "tests", conclusion: "failure", steps: [{ name: "pytest", conclusion: "failure" }] },
    { name: "lint", conclusion: "failure", steps: [{ name: "ruff", conclusion: "failure" }] },
  ]));
  assert.equal(conflicting.category, "UNKNOWN");
  assert.equal(conflicting.reasonCode, "CONFLICTING_METADATA_SIGNALS");
});

test("explicit timed-out job or step takes precedence as TIMEOUT", () => {
  const result = classifyFailure(run, failedJobs([{
    name: "backend",
    conclusion: "timed_out",
    steps: [{ name: "pytest", conclusion: "failure" }],
  }]));
  assert.equal(result.category, "TIMEOUT");
  assert.equal(result.confidence, "HIGH");
});

test("diagnostic envelope is versioned, allowlisted, bounded, and marks current HEAD", () => {
  const envelope = buildDiagnosticEnvelope({
    run,
    prNumber: 17,
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend", conclusion: "failure", steps: [
      { name: "Run pytest", conclusion: "failure" },
    ] }],
  });
  assert.equal(envelope.schemaVersion, 1);
  assert.deepEqual(Object.keys(envelope), [
    "schemaVersion", "source", "workflow", "pullRequest", "commit",
    "conclusion", "failedJobs", "classification",
  ]);
  assert.equal(envelope.source.system, "github_actions");
  assert.equal(envelope.source.workflowRunId, 1234);
  assert.equal(envelope.pullRequest.number, 17);
  assert.equal(envelope.commit.isStale, false);
  assert.equal(envelope.classification.category, "TEST_FAILURE");
  assert.ok(JSON.stringify(envelope).length <= 12000);
});

test("diagnostic envelope marks missing or obsolete SHA as stale", () => {
  const stale = buildDiagnosticEnvelope({
    run,
    prNumber: 17,
    prHeadSha: "b".repeat(40),
    jobs: [],
  });
  assert.equal(stale.commit.isStale, true);
  const missing = buildDiagnosticEnvelope({ run: { ...run, head_sha: "" }, jobs: [] });
  assert.equal(missing.commit.isStale, true);
});

test("diagnostic envelope rejects non-failure conclusions and invalid run IDs", () => {
  for (const conclusion of ["cancelled", "skipped", "neutral", "success"]) {
    assert.throws(
      () => buildDiagnosticEnvelope({
        run: { ...run, conclusion },
        prHeadSha: run.head_sha,
        jobs: [],
      }),
      /Only failed workflow runs/,
    );
  }
  assert.throws(
    () => buildDiagnosticEnvelope({ run: { ...run, id: 0 }, jobs: [] }),
    /positive safe integer/,
  );
});

test("buildReport identifies classification and sanitizes untrusted labels and secrets", () => {
  const body = buildReport({
    run: { ...run, name: "@all <img src=x> ghp_123456789012345678901234567890123456" },
    prNumber: 17,
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend @here", conclusion: "failure", steps: [
      { name: "[inject](javascript:alert(1)) Run pytest token=ghp_123456789012345678901234567890123456", conclusion: "failure" },
    ] }],
  });
  assert.match(body, /CURRENT HEAD/);
  assert.match(body, /TEST_FAILURE/);
  assert.match(body, /backend here/);
  assert.match(body, /ci-failure-monitor-run-1234/);
  assert.match(body, /does not contain raw logs/);
  assert.doesNotMatch(body, /@all|@here|<img|javascript:|\\[inject\\]|ghp_1234567890/);
});

test("buildReport marks an older commit as stale and keeps unknown classification honest", () => {
  const body = buildReport({ run, prHeadSha: "b".repeat(40), jobs: [] });
  assert.match(body, /STALE RUN/);
  assert.match(body, /not evidence for the current PR commit/);
  assert.match(body, /Classification: UNKNOWN/);
});

test("report output stays within the strict size limit for maximum bounded metadata", () => {
  const jobs = Array.from({ length: 20 }, () => ({
    name: "x".repeat(1000),
    conclusion: "failure",
    steps: Array.from({ length: 20 }, () => ({
      name: "y".repeat(1000),
      conclusion: "failure",
    })),
  }));
  const body = buildReport({ run, prHeadSha: run.head_sha, jobs });
  assert.ok(body.length <= 8000);
});

test("diagnosis helper is provider-neutral and does not import network or process execution APIs", () => {
  const source = require("node:fs").readFileSync(require.resolve("./ci_failure_monitor.cjs"), "utf8");
  assert.doesNotMatch(source, /require\\(["'](?:https?|node:https|child_process|node:child_process)["']\\)/);
  assert.doesNotMatch(source, /fetch\\s*\\(/);
  assert.doesNotMatch(source, /exec(?:Sync)?\\s*\\(/);
});
