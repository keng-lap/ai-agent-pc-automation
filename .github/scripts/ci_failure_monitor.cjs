"use strict";

const MAX_JOBS = 8;
const MAX_STEPS_PER_JOB = 5;
const MAX_LABEL_LENGTH = 120;
const MAX_REPORT_CHARS = 8000;
const CLASSIFICATIONS = Object.freeze([
  "TEST_FAILURE",
  "LINT_FAILURE",
  "BUILD_FAILURE",
  "TIMEOUT",
  "UNKNOWN",
]);

function safeLabel(value, maxLength = 100) {
  let text = String(value ?? "");
  text = text
    .replace(/\\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,})\\b/gi, "[REDACTED]")
    .replace(/\\b(Bearer)\\s+[^\\s,;]+/gi, "$1 [REDACTED]")
    .replace(/\\b(token|password|secret|api[_-]?key|authorization)\\s*[:=]\\s*[^\\s,;]+/gi, "$1=[REDACTED]");
  return text
    .split("")
    .map((character) => {
      const code = character.charCodeAt(0);
      if (code < 32 || code === 127) return " ";
      if ("<>[]()_*\\x60#|!@:/\\".includes(character)) return "";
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
      conclusion: job.conclusion,
      steps: (Array.isArray(job.steps) ? job.steps : [])
        .filter((step) => step && ["failure", "timed_out"].includes(step.conclusion))
        .slice(0, MAX_STEPS_PER_JOB)
        .map((step) => ({
          name: safeLabel(step.name || "Unnamed step", MAX_LABEL_LENGTH),
          conclusion: step.conclusion,
        })),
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
  return "<!-- ci-failure-monitor-run-" + (Number(runId) || 0) + " -->";
}

function findExistingReportComment(comments, runId) {
  const marker = reportMarker(runId);
  return (Array.isArray(comments) ? comments : []).find(
    (comment) => typeof comment?.body === "string" && comment.body.includes(marker),
  );
}

function classifyFailure(run, jobs) {
  if (run.conclusion === "timed_out" || jobs.some((job) =>
    job.conclusion === "timed_out" || job.steps.some((step) => step.conclusion === "timed_out"))) {
    return {
      category: "TIMEOUT",
      confidence: "HIGH",
      reasonCode: "EXPLICIT_TIMEOUT_CONCLUSION",
      evidence: [{ source: "conclusion", value: "timed_out" }],
    };
  }

  const rules = [
    { category: "TEST_FAILURE", pattern: /\\b(test|tests|pytest|jest|vitest|playwright|unittest)\\b/i },
    { category: "LINT_FAILURE", pattern: /\\b(lint|ruff|eslint|flake8|mypy|typecheck|type-check)\\b/i },
    { category: "BUILD_FAILURE", pattern: /\\b(build|compile|compilation|bundle)\\b/i },
  ];
  const matches = [];
  for (const job of jobs) {
    for (const step of job.steps) {
      for (const rule of rules) {
        if (rule.pattern.test(step.name)) {
          matches.push({ category: rule.category, source: "failed_step_name", value: step.name });
        }
      }
    }
    if (job.steps.length === 0) {
      for (const rule of rules) {
        if (rule.pattern.test(job.name)) {
          matches.push({ category: rule.category, source: "failed_job_name", value: job.name });
        }
      }
    }
  }
  const categories = [...new Set(matches.map((item) => item.category))];
  if (categories.length !== 1) {
    return {
      category: "UNKNOWN",
      confidence: "NONE",
      reasonCode: categories.length > 1 ? "CONFLICTING_METADATA_SIGNALS" : "NO_SUPPORTED_METADATA_SIGNAL",
      evidence: matches.slice(0, 4).map(({ source, value }) => ({ source, value })),
    };
  }
  return {
    category: categories[0],
    confidence: "MEDIUM",
    reasonCode: "FAILED_STEP_LABEL_MATCH",
    evidence: matches
      .filter((item) => item.category === categories[0])
      .slice(0, 4)
      .map(({ source, value }) => ({ source, value })),
  };
}

function buildDiagnosticEnvelope({ run, jobs, prNumber, prHeadSha }) {
  if (!run || run.conclusion !== "failure") {
    throw new Error("Only failed workflow runs can be diagnosed");
  }
  if (!Number.isSafeInteger(Number(run.id)) || Number(run.id) <= 0) {
    throw new Error("Workflow run ID must be a positive safe integer");
  }

  const runSha = typeof run.head_sha === "string" && /^[a-f0-9]{40}$/i.test(run.head_sha)
    ? run.head_sha.toLowerCase()
    : "";
  const currentSha = typeof prHeadSha === "string" && /^[a-f0-9]{40}$/i.test(prHeadSha)
    ? prHeadSha.toLowerCase()
    : "";
  const normalizedJobs = failedJobs(jobs);
  const url = typeof run.html_url === "string" &&
    /^https:\\/\\/github\\.com\\/[A-Za-z0-9_.-]+\\/[A-Za-z0-9_.-]+\\/actions\\/runs\\/[0-9]+$/.test(run.html_url)
    ? run.html_url
    : "";

  const envelope = {
    schemaVersion: 1,
    source: {
      system: "github_actions",
      event: "workflow_run",
      workflowRunId: Number(run.id),
      workflowRunUrl: url,
    },
    workflow: {
      name: safeLabel(run.name || "Unknown workflow", 100),
      runNumber: Number.isSafeInteger(Number(run.run_number)) && Number(run.run_number) > 0
        ? Number(run.run_number)
        : null,
      branch: safeLabel(run.head_branch || "unknown", 120),
    },
    pullRequest: {
      number: Number.isSafeInteger(Number(prNumber)) && Number(prNumber) > 0 ? Number(prNumber) : null,
      headSha: currentSha,
    },
    commit: {
      runSha,
      isStale: !runSha || !currentSha || runSha !== currentSha,
    },
    conclusion: "failure",
    failedJobs: normalizedJobs,
    classification: classifyFailure(run, normalizedJobs),
  };
  if (!CLASSIFICATIONS.includes(envelope.classification.category)) {
    throw new Error("Unsupported diagnostic classification");
  }
  if (JSON.stringify(envelope).length > 12000) {
    throw new Error("Diagnostic envelope exceeds the maximum serialized size");
  }
  return envelope;
}

function buildReport({ run, jobs, prHeadSha, prNumber }) {
  const envelope = buildDiagnosticEnvelope({ run, jobs, prHeadSha, prNumber });
  const lines = [
    reportMarker(run.id),
    "## CI failure detected",
    "",
    envelope.commit.isStale
      ? "**STALE RUN:** the PR HEAD has moved or commit evidence is incomplete. This run is not evidence for the current PR commit."
      : "**CURRENT HEAD:** the failed run SHA matches the current PR HEAD.",
    "",
    "- Workflow: " + envelope.workflow.name,
    "- Run: " + (envelope.workflow.runNumber ?? "unknown"),
    "- Branch: " + envelope.workflow.branch,
    "- Run SHA: " + (envelope.commit.runSha.slice(0, 12) || "unknown"),
    "- PR SHA: " + (envelope.pullRequest.headSha.slice(0, 12) || "unknown"),
    "- Classification: " + envelope.classification.category,
    "- Confidence: " + envelope.classification.confidence,
    "- Classification basis: " + envelope.classification.reasonCode,
  ];

  if (envelope.source.workflowRunUrl) {
    lines.push("- [Open failed workflow run](" + envelope.source.workflowRunUrl + ")");
  }

  lines.push("", "### Failed jobs and steps");
  if (envelope.failedJobs.length === 0) {
    lines.push("- GitHub reported a failed workflow, but no failed job metadata was returned.");
  } else {
    for (const job of envelope.failedJobs) {
      lines.push("- **" + job.name + "**");
      if (job.steps.length === 0) {
        lines.push("  - No failed step details were returned.");
      } else {
        for (const step of job.steps) lines.push("  - " + step.name);
      }
    }
  }

  if (envelope.classification.evidence.length > 0) {
    lines.push("", "### Classification evidence");
    for (const item of envelope.classification.evidence) {
      lines.push("- " + item.source + ": " + item.value);
    }
  } else {
    lines.push("", "Classification is UNKNOWN because the available metadata does not support a deterministic category.");
  }

  lines.push(
    "",
    "_Metadata-only diagnosis. This report does not contain raw logs, artifacts, environment variables, secrets, tokens, or diffs. It does not call an AI provider, execute code, modify repository contents, push commits, rerun workflows, or merge pull requests._",
  );
  const report = lines.join("\n");
  if (report.length > MAX_REPORT_CHARS) {
    throw new Error("Diagnostic report exceeds the maximum output size");
  }
  return report;
}

module.exports = {
  associatedPullRequestNumbers,
  buildDiagnosticEnvelope,
  buildReport,
  classifyFailure,
  failedJobs,
  findExistingReportComment,
  reportMarker,
  safeLabel,
};
