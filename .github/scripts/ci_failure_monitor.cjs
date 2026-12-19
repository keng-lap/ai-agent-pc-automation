"use strict";

const MAX_JOBS = 8;
const MAX_STEPS_PER_JOB = 5;

function safeLabel(value, maxLength = 100) {
  return String(value ?? "")
    .split("")
    .map((character) => {
      const code = character.charCodeAt(0);
      if (code < 32 || code === 127) return " ";
      if ("<>[]()_*\x60#|!@:/\\".includes(character)) return "";
      return character;
    })
    .join("")
    .replace(/ {2,}/g, " ")
    .trim()
    .slice(0, maxLength);
}

function failedJobs(jobs) {
  return (Array.isArray(jobs) ? jobs : [])
    .filter((job) => job && ["failure", "timed_out"].includes(job.conclusion))
    .slice(0, MAX_JOBS)
    .map((job) => ({
      name: safeLabel(job.name || job.workflow_name || "Unnamed job", 100),
      steps: (Array.isArray(job.steps) ? job.steps : [])
        .filter((step) => step && ["failure", "timed_out"].includes(step.conclusion))
        .slice(0, MAX_STEPS_PER_JOB)
        .map((step) => safeLabel(step.name || "Unnamed step", 120)),
    }));
}

function associatedPullRequestNumbers(run) {
  return [...new Set(
    (Array.isArray(run && run.pull_requests) ? run.pull_requests : [])
      .map((item) => item && item.number)
      .filter((number) => Number.isInteger(number) && number > 0),
  )];
}

function reportMarker(runId) {
  return `<!-- ci-failure-monitor-run-${Number(runId) || 0} -->`;
}

function findExistingReportComment(comments, runId) {
  const marker = reportMarker(runId);
  return (Array.isArray(comments) ? comments : []).find(
    (comment) => typeof comment?.body === "string" && comment.body.includes(marker),
  );
}


function classifyFailure({ run, jobs }) {
  const unknown = {
    classification: "UNKNOWN",
    confidence: "INSUFFICIENT_EVIDENCE",
    ruleId: null,
    evidenceFields: [],
  };
  if (!run || run.conclusion !== "failure" || !Array.isArray(jobs)) return unknown;

  const failed = [];
  for (const job of jobs.slice(0, MAX_JOBS)) {
    if (!job || !["failure", "timed_out"].includes(job.conclusion)) continue;
    if (job.conclusion === "timed_out") {
      failed.push({ kind: "TIMEOUT", field: "job.conclusion" });
    }
    for (const step of (Array.isArray(job.steps) ? job.steps : []).slice(0, MAX_STEPS_PER_JOB)) {
      if (!step || !["failure", "timed_out"].includes(step.conclusion)) continue;
      if (step.conclusion === "timed_out") {
        failed.push({ kind: "TIMEOUT", field: "step.conclusion" });
        continue;
      }
      const label = String(step.name ?? "").toLowerCase();
      const matches = [];
      if (/\b(pytest|unit tests?|e2e|playwright|jest|vitest|mocha|test suite)\b/.test(label)) matches.push("TEST_FAILURE");
      if (/\b(ruff|eslint|stylelint|lint)\b/.test(label)) matches.push("LINT_FAILURE");
      if (/\b(build|compile|bundl(e|ing))\b/.test(label)) matches.push("BUILD_FAILURE");
      if (matches.length === 1) failed.push({ kind: matches[0], field: "step.name" });
      else if (matches.length > 1) failed.push({ kind: "AMBIGUOUS", field: "step.name" });
    }
  }

  const kinds = [...new Set(failed.map((item) => item.kind))];
  if (kinds.length !== 1 || kinds[0] === "AMBIGUOUS") return unknown;
  const classification = kinds[0];
  const ruleIds = {
    TEST_FAILURE: "ci-step-label-test-v1",
    LINT_FAILURE: "ci-step-label-lint-v1",
    BUILD_FAILURE: "ci-step-label-build-v1",
    TIMEOUT: "github-conclusion-timeout-v1",
  };
  return {
    classification,
    confidence: "RULE_MATCH",
    ruleId: ruleIds[classification],
    evidenceFields: [...new Set(failed.map((item) => item.field))],
  };
}

function buildReport({ run, jobs, prHeadSha }) {
  if (!run || run.conclusion !== "failure") {
    throw new Error("Only failed workflow runs can be reported");
  }

  const runSha = typeof run.head_sha === "string" ? run.head_sha : "";
  const currentSha = typeof prHeadSha === "string" ? prHeadSha : "";
  const isStale = !runSha || !currentSha || runSha !== currentSha;
  const workflowUrl = typeof run.html_url === "string" &&
    run.html_url.startsWith("https://github.com/")
    ? run.html_url
    : "";

  const lines = [
    reportMarker(run.id),
    "## CI failure detected",
    "",
    isStale
      ? "**STALE RUN:** the PR HEAD has moved. This run is not evidence for the current PR commit."
      : "**CURRENT HEAD:** the failed run SHA matches the current PR HEAD.",
    "",
    `- Workflow: ${safeLabel(run.name || "Unknown workflow")}`,
    `- Run: ${Number(run.run_number) || "unknown"}`,
    `- Branch: ${safeLabel(run.head_branch || "unknown", 120)}`,
    `- Run SHA: ${safeLabel(runSha.slice(0, 12) || "unknown", 12)}`,
    `- PR SHA: ${safeLabel(currentSha.slice(0, 12) || "unknown", 12)}`,
  ];

  if (workflowUrl) lines.push(`- [Open failed workflow run](${workflowUrl})`);

  const diagnosis = classifyFailure({ run, jobs });
  lines.push("", "### Deterministic diagnosis");
  lines.push(`- Classification: ${diagnosis.classification}`);
  lines.push(`- Confidence: ${diagnosis.confidence}`);
  lines.push(`- Rule: ${diagnosis.ruleId || "none"}`);
  lines.push(`- Evidence fields: ${diagnosis.evidenceFields.join(", ") || "none"}`);
  lines.push("- Metadata-only heuristic; this is not a confirmed root cause.");

  const failures = failedJobs(jobs);
  lines.push("", "### Failed jobs and steps");
  if (failures.length === 0) {
    lines.push("- GitHub reported a failed workflow, but no failed job metadata was returned.");
  } else {
    for (const job of failures) {
      lines.push(`- **${job.name}**`);
      if (job.steps.length === 0) {
        lines.push("  - No failed step details were returned.");
      } else {
        for (const step of job.steps) lines.push(`  - ${step}`);
      }
    }
  }

  lines.push(
    "",
    "_This monitor reports bounded job metadata only. It does not copy raw logs, execute repository code, push commits, rerun workflows, or merge pull requests._",
  );
  return lines.join("\n");
}

module.exports = {
  associatedPullRequestNumbers,
  buildReport,
  classifyFailure,
  failedJobs,
  findExistingReportComment,
  reportMarker,
  safeLabel,
};
