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
| `chat-engine-py` | `the run's worktree` | `feat/pass-tool-previews-through-contract` | Code changes — projection, conformance pin and tests |
| `ui` | `not needed` | `main` | Not involved — its own tickets add the contract fields and release them first |
<!-- opsx:repos-table:end -->


## 1. Move to the released contract

<!-- opsx:phase-summary:1:begin -->
**Goal**: Pin the contract release that allows the four fields.
**Input**: Both ui tickets are closed and the release is on npm.
**Output**: The conformance pin, lockfile, expected schema version and version text all name schema 1.8.0.
**Validation**: cd conformance && npm ci --ignore-scripts exits 0, and the installed schema's info.version is 1.8.0.
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 Find the first published `@shadowsongs-hub/chat-contract` version with schema 1.8.0, and check its `ToolEvent` and `ToolResultEvent` allow the D2 fields with the D2 types; stop and report if none does (D1, R3)
<!-- opsx:tdd:1.1:begin -->
  - **Input**: npm view @shadowsongs-hub/chat-contract versions, then npm pack of the candidate into an empty scratch directory.
  - **Expected Output**: One version whose chat-turn.openapi.json has info.version 1.8.0 and the D2 fields.
  - **Validation**: Quote the version and the two event schemas in the pull request.
<!-- opsx:tdd:1.1:end -->
- [ ] 1.2 Pin that exact version in `conformance/package.json` and regenerate `conformance/package-lock.json` from registry.npmjs.org
<!-- opsx:tdd:1.2:begin -->
  - **Input**: The version from 1.1.
  - **Expected Output**: package.json and package-lock.json name the same exact version, resolved from registry.npmjs.org.
  - **Validation**: cd conformance && npm ci --ignore-scripts
<!-- opsx:tdd:1.2:end -->
- [ ] 1.3 Set `SCHEMA_VERSION` to `1.8.0` in `tests/conformance/test_chat_conformance.py`, and change `1.7.0` to `1.8.0` in the `contract.py` and `events.py` module docstrings and in `README.md`

## 2. Pass the fields through

<!-- opsx:phase-summary:2:begin -->
**Goal**: Live contract events carry the four fields when they have the right type.
**Input**: Phase 1 is complete.
**Output**: contract.py, service/conformance.py and test_contract.py changed.
**Validation**: uv run pytest tests/unit/test_contract.py passes.
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 In `project()`, keep `inputText` on `tool`, and `inputText`, `resultText` and `resultChars` on `tool_result`, by the type rules in D2
<!-- opsx:tdd:2.1:begin -->
  - **Input**: project() on tool and tool_result events, with the D2 fields present, absent or of the wrong type.
  - **Expected Output**: A field of the right type is in the result unchanged. A field that is absent or of the wrong type is not in the result.
  - **Validation**: uv run pytest tests/unit/test_contract.py
  - **Note**: TC1, TC2 and TC4 are PROJECTION_CASES rows. The row tool-result-drops-result-chars-and-extra now expects resultChars to be kept: change it and rename its id.
  - **Note**: TC3 extends test_project_drops_a_tool_key_that_does_not_have_the_contract_shape with an event-kind parameter.
  - **Test Cases (behaviours to cover):**
    - TC1: project() on a tool event with a string inputText and an unknown key → the contract event with inputText and without the unknown key
    - TC2: project() on a tool_result event with string inputText, string resultText, integer resultChars and an unknown key → the contract event with those three fields and without the unknown key; one more case with empty strings and resultChars 0 keeps all three
    - TC3: project() on an event with one wrong-typed field → that key is absent; cases: tool inputText as a number, tool_result inputText as an object, resultText as a list, resultChars as a string, a float and true
    - TC4: project() on tool and tool_result events without the new fields → no new key appears; covered by test_project_keeps_a_tool_input_and_a_string_valued_card for tool, and by one PROJECTION_CASES row for tool_result
<!-- opsx:tdd:2.1:end -->
- [ ] 2.2 State in the `project()` docstring that the app must redact and cap `inputText` and `resultText` before it emits them (D3)
- [ ] 2.3 Add the four fields to the `_tool` scenario in `src/chat_engine/service/conformance.py` (D4)
<!-- opsx:tdd:2.3:begin -->
  - **Input**: The conformance:tool message.
  - **Expected Output**: The tool and tool_result events carry the four fields with fixed sample values.
  - **Validation**: uv run pytest tests/unit/test_service_conformance.py, then the CI chat-conformance job.
  - **Note**: No new unit test. The CI job checks these events against the published schema.
<!-- opsx:tdd:2.3:end -->

## 3. Checks

<!-- opsx:phase-summary:3:begin -->
**Goal**: Show that the package passes and conforms to the published contract.
**Input**: Phases 1 and 2 are complete.
**Output**: Clean local checks and a green CI run.
**Validation**: Every command in 3.1 exits 0 and the chat-conformance job is green.
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 Run the repo checks and fix what they report
<!-- opsx:tdd:3.1:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
  - **Expected Output**: Each command exits 0.
  - **Validation**: Quote the last line of each command in the pull request.
<!-- opsx:tdd:3.1:end -->
- [ ] 3.2 Confirm the CI `chat-conformance` job passes on the pull request, and put the R1 consumer note in the pull request body

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-30
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 5 task(s)
- 4 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
