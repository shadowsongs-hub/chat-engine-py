# Tasks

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
| `chat-engine-py` | `the run's worktree` | `feat/harn-4626-transcript-part-times` | Code changes — transcript reader and its unit tests |
| `agentic-conductor` | `not needed` | `main` | Not involved — HARN-4632 bumps the pin after the release |
<!-- opsx:repos-table:end -->


## 1. Transcript reader

<!-- opsx:phase-summary:1:begin -->
**Goal**: Keep the time of each step and let a caller read successful tool results.
**Input**: origin/main, with design.md D1 to D4 read.
**Output**: claude_stream.py and test_claude_stream.py changed. No other source file changes.
**Validation**: uv run pytest tests/unit/test_claude_stream.py passes.
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 Give each assistant text part and tool part its own `createdAt` in `parse_transcript` (D1)
<!-- opsx:tdd:1.1:begin -->
  - **Input**: parse_transcript on JSONL with one user prompt, then text and tool_use lines at different times, with tool_result-only user lines between them.
  - **Expected Output**: One assistant message. Each part has the time of the line that created it. The message keeps the last assistant line's time.
  - **Validation**: uv run pytest tests/unit/test_claude_stream.py
  - **Test Cases (behaviours to cover):**
    - TC1: parse_transcript on one prompt and three assistant lines at different times, with a tool_result line between them → one assistant message whose parts each carry their own line's `createdAt` in UTC, and whose own `createdAt` is the last assistant line's
    - TC2: parse_transcript on two consecutive text lines at different times → one text part with the first line's `createdAt`
    - TC3: parse_transcript on an assistant line with a missing or invalid `timestamp` → the part has no `createdAt` key
<!-- opsx:tdd:1.1:end -->
- [x] 1.2 Set `resultChars` to `0` when a tool part is created (D2)
<!-- opsx:tdd:1.2:begin -->
  - **Input**: A transcript with a tool_use line and no tool_result line for it.
  - **Expected Output**: The tool part has isError True and resultChars 0.
  - **Validation**: uv run pytest tests/unit/test_claude_stream.py
  - **Note**: For TC4, extend `test_a_transcript_reads_the_session_file`. It already reads such a call.
  - **Test Cases (behaviours to cover):**
    - TC4: read_transcript on a tool call with no recorded result → the tool part has `isError` true and `resultChars` 0
<!-- opsx:tdd:1.2:end -->
- [x] 1.3 Add the keyword `include_non_error_results` to `read_transcript` and `parse_transcript` (D3, D4)
<!-- opsx:tdd:1.3:begin -->
  - **Input**: A session file with one successful and one failed tool result, each longer than 2000 characters, read with each pair of keyword values in the D3 table.
  - **Expected Output**: `result` is on the parts the D3 table names, with 2000 characters. `resultChars` is the full length in every case.
  - **Validation**: uv run pytest tests/unit/test_claude_stream.py
  - **Note**: Write TC5 as one parametrized test. Call `read_transcript`, so the test also shows that the keyword is passed on.
  - **Test Cases (behaviours to cover):**
    - TC5: read_transcript on one successful and one failed result over 2000 characters, one case for each row of the D3 table → `result` and `rawInput` are on the parts the row names, `result` has 2000 characters, and `resultChars` is the full length
<!-- opsx:tdd:1.3:end -->
- [x] 1.4 Update the docstrings of both functions: part times, `resultChars` of `0`, the new keyword and its cap

## 2. Checks

<!-- opsx:phase-summary:2:begin -->
**Goal**: Show that the whole package still passes.
**Input**: Phase 1 is complete.
**Output**: Lint, format, types and unit tests are clean.
**Validation**: Every command in 2.1 exits 0.
<!-- opsx:phase-summary:2:end -->


- [x] 2.1 Run the repo checks and fix what they report
<!-- opsx:tdd:2.1:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
  - **Expected Output**: Each command exits 0.
  - **Validation**: Quote the last line of each command in the pull request.
<!-- opsx:tdd:2.1:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-25
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 4 task(s)
- 5 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
