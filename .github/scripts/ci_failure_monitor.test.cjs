"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { buildReport, failedJobs, safeLabel } = require("./ci_failure_monitor.cjs");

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
  assert.doesNotMatch(body, /raw logs/i);
});

test("buildReport marks an older commit as stale", () => {
  const body = buildReport({ run, prHeadSha: "b".repeat(40), jobs: [] });
  assert.match(body, /STALE RUN/);
  assert.match(body, /not evidence for the current PR commit/);
});

test("buildReport rejects non-failure conclusions", () => {
  assert.throws(
    () => buildReport({ run: { ...run, conclusion: "cancelled" }, prHeadSha: run.head_sha, jobs: [] }),
    /Only failed workflow runs/,
  );
});

test("buildReport bounds and sanitizes untrusted job and step labels", () => {
  const body = buildReport({
    run: { ...run, name: "@all <img src=x>" },
    prHeadSha: run.head_sha,
    jobs: [{ name: "backend @here", conclusion: "failure", steps: [
      { name: "[inject](javascript:alert(1))", conclusion: "failure" },
    ] }],
  });
  assert.doesNotMatch(body, /@all|@here|<img|javascript:/);
});
