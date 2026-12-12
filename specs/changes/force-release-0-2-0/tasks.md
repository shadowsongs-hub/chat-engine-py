# Tasks: force-release-0-2-0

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `openspec/force-release-0-2-0` | Code changes — one empty commit with the Release-As: 0.2.0 footer, no file edits outside openspec/ |
<!-- opsx:repos-table:end -->


## 1. Footer commit

<!-- opsx:phase-summary:1:begin -->
**Goal**: Put a commit with the footer Release-As: 0.2.0 into a PR to main (D1, D2, D3).
**Input**: main at 10ad996; release PR #7 proposes 0.1.1.
**Output**: A PR to main whose branch has the empty commit 'chore: release 0.2.0' with footer 'Release-As: 0.2.0'.
**Validation**: git log origin/main.. --format=%B | grep -x 'Release-As: 0.2.0' prints the line; git diff --name-only origin/main -- . ':!openspec' prints nothing
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 On the build branch, add one empty commit with
      `git commit --allow-empty -m "chore: release 0.2.0" -m "Release-As: 0.2.0"` (design D1, D2).
      Do not edit `release-please-config.json` or `.release-please-manifest.json`.
- [ ] 1.2 Open the pull request to `main`. Its body states that the PR exists only to carry
      the `Release-As: 0.2.0` footer, and that a squash must keep that line in the body (design D3).

## 2. Verify after merge

<!-- opsx:phase-summary:2:begin -->
**Goal**: Confirm the footer is on main and release-please proposes 0.2.0 (R1, R2, R3).
**Input**: The merged PR from phase 1.
**Output**: Evidence in the PR thread or result notes: the footer line on main and the release PR title.
**Validation**: git log origin/main -5 --format=%B | grep -x 'Release-As: 0.2.0' prints the line; gh pr list --repo shadowsongs-hub/chat-engine-py --search 'release chat-engine-py in:title' --json title shows 0.2.0
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 After merge, confirm the footer is on `main`:
      `git fetch origin && git log origin/main -5 --format=%B | grep -x 'Release-As: 0.2.0'`
      prints the line (design R1).
- [ ] 2.2 After the release-please run on `main` completes, confirm the open release PR is
      titled `chore(main): release chat-engine-py 0.2.0` and sets `.release-please-manifest.json`
      to `0.2.0`: `gh pr list --repo shadowsongs-hub/chat-engine-py --search "release chat-engine-py in:title" --json number,title`
      and `gh pr diff <number> --repo shadowsongs-hub/chat-engine-py` (design R2, R3).
      Do not merge the release PR. HARN-3557 owns that.

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-11
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 0 task(s)
- 0 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
