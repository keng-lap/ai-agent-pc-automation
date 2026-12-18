"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  associatedPullRequestNumbers,
  buildReport,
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
