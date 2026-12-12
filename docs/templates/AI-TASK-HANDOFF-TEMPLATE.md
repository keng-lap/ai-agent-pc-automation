# AI Task Handoff Template

> A task must be independently actionable by a new AI agent or human contributor without access to the prior conversation.

## Task
- **Card ID / Title:**
- **Status:** Backlog / Ready / In Progress / In Review / Blocked / Done
- **Owner agent / contributor:**
- **Last updated (UTC):**

## 1. Context / Why
Describe the user problem, product context, current behavior, and why this task is needed. Link relevant source-of-truth documents.

## 2. Objective
State one clear outcome. Avoid implementation-only goals unless the task is specifically technical debt.

## 3. Scope
### In scope
- 

### Out of scope
- 

### Expected files / modules
- 

## 4. Dependencies
- **Prerequisite cards:**
- **Required decisions / ADRs:**
- **Related APIs, schemas, or components:**

## 5. Acceptance criteria
- [ ] Observable, testable criterion
- [ ] Relevant negative/security behavior
- [ ] Regression behavior preserved

## 6. Test plan
| Check / command / workflow | Environment / assumptions | Expected result | Actual status |
|---|---|---|---|
| | | | NOT RUN |

Include fixtures, test data constraints, and platform-specific requirements. Never use live user machines or real side effects for tests unless separately authorized.

## 7. Handoff state
- **Branch:**
- **HEAD commit SHA:**
- **PR / issue:**
- **Completed:**
- **Changed files:**
- **Evidence links:**
- **Remaining work (ordered):**

## 8. Known issues / risks
- **Blockers:**
- **Unresolved questions:**
- **Compatibility / migration risks:**
- **Security cautions:**

## 9. Decision record
Record explicit Product Owner decisions and link the authoritative ADR/spec/issue. Do not rely on chat excerpts without preserving the decision in a durable source-of-truth document.

## 10. Next-agent pickup checklist
- [ ] Read this card and all linked source-of-truth documents.
- [ ] Verify current branch, HEAD, PR state, and working-tree/repository state.
- [ ] Check dependencies and whether another agent owns overlapping files.
- [ ] Confirm scope and approval boundaries before editing.
- [ ] Record pickup note and intended files.
- [ ] Continue from the exact remaining-work list; do not repeat completed work blindly.
- [ ] Update this handoff with new commit, evidence, check statuses, blockers, and next action before handing off.

## Status reporting rules
Use only **PASS**, **FAIL**, **PENDING**, **NOT VERIFIED**, or **NOT APPLICABLE** for checks. A prior commit's green CI does not prove the current HEAD. A handoff or review does not authorize merge or real machine-changing actions.
