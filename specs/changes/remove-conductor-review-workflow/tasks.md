<!-- opsx:tdd-header:begin -->
## Test rule for this change

A test case (TC) in this file names a behaviour that must hold. It is not a request for a new test function.

1. Before you write a test, find the tests that already drive the same code. Extend one, or add a parametrize row.
2. Write a new test function only for a behaviour that no existing test fails on.
3. See each new test fail without your change. A test that passes before the change proves nothing.
4. Cover every TC: with a new test, with an extended test, or with a note under the task, `covered by <test name>`.
5. State two numbers in the pull request: new unit test functions and added source lines. Above 5 new tests and above 1 test for each 10 added source lines, state the reason.
6. A task on a Makefile, a prompt, a document, a preset or a migration gets no unit test. Its proof is the command in its Validation line, run and quoted in the pull request.

The `testing` context has the full rules. It wins over any other test instruction in this file.
<!-- opsx:tdd-header:end -->

<!-- opsx:repos-table:begin -->
## Repositories & Branches

| Repo | Path | Branch | Role |
|------|------|--------|------|
| `chat-engine-py` | `.` | `feat/remove-conductor-review-workflow` | Code changes — delete .github/workflows/conductor-review.yml |
<!-- opsx:repos-table:end -->

## 1. Remove the workflow

<!-- opsx:phase-summary:1:begin -->
**Goal**: Remove the legacy GitHub Actions review caller before its secret and shared workflow are deleted.
**Input**: origin/main @ 2de2120 with .github/workflows/conductor-review.yml present
**Output**: The file is deleted; no reference remains outside specs/
**Validation**: The grep in task 1.2 prints nothing and CI passes on the pull request
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 Delete `.github/workflows/conductor-review.yml` (design D1). Change no other file.
- [ ] 1.2 Run `git grep -nE 'conductor-review|CONDUCTOR_REVIEW_TOKEN|CONDUCTOR_URL' -- ':!specs/'`;
      it prints nothing (design D2). Commit with a `ci:` Conventional Commit message (design D3).
<!-- opsx:tdd:1.2:begin -->
  - **Input**: git grep -nE 'conductor-review|CONDUCTOR_REVIEW_TOKEN|CONDUCTOR_URL' -- ':!specs/'
  - **Expected Output**: No output (git grep exits 1)
  - **Validation**: Empty output; git diff --stat origin/main -- ':!specs/' shows only the one deleted file
<!-- opsx:tdd:1.2:end -->
- [ ] 1.3 Open the pull request and confirm the `CI` workflow passes on it.

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-15
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 1 task(s)
- 0 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
