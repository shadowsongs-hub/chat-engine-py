# Tasks: propagate-driver-failure-on-terminal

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
| `chat-engine-py` | `.` | `feat/propagate-driver-failure-on-terminal` | Code changes — events, harness parsers, relay, chat service and their unit tests |
<!-- opsx:repos-table:end -->


## 1. Event fields

<!-- opsx:phase-summary:1:begin -->
**Goal**: ErrorEvent and DoneEvent carry optional typed failure fields
**Input**: events.py and base.py at origin/main @ efe7eb7; design D1-D4
**Output**: FailureKind in events.py; three optional fields with omit-when-None wire rule
**Validation**: uv run pytest tests/unit/test_events.py tests/unit/test_contract.py
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 Move `FailureKind` from `src/chat_engine/harnesses/base.py` to
      `src/chat_engine/events.py` unchanged; import it back in `base.py` so
      `chat_engine.harnesses.base.FailureKind` and `chat_engine.harnesses.FailureKind` stay the
      same object (design D1).
- [ ] 1.2 In `src/chat_engine/events.py`, add `failure_kind: FailureKind | None = None`,
      `resets_at: int | None = None` and `resets_at_is_fallback: bool = False` to `ErrorEvent`
      and `DoneEvent`, written by one shared helper with the D2 rule (design D2, D3).
<!-- opsx:tdd:1.2:begin -->
  - **Input**: ErrorEvent and DoneEvent built with and without failure_kind
  - **Expected Output**: to_dict() omits failureKind, resetsAt and resetsAtIsFallback when failure_kind is None; writes failureKind and resetsAtIsFallback, and resetsAt only when not None, when it is set
  - **Validation**: uv run pytest tests/unit/test_events.py
  - **Test Cases (behaviours to cover):**
    - TC1: ErrorEvent(message='m', code='exit').to_dict() and the same with resets_at=5, resets_at_is_fallback=True but failure_kind None → no failureKind, resetsAt or resetsAtIsFallback key
    - TC2: ErrorEvent(message='m', failure_kind=QUOTA_EXHAUSTED, resets_at=1765000000).to_dict() → failureKind 'quota_exhausted', resetsAt 1765000000, resetsAtIsFallback False
    - TC3: DoneEvent(session_id='s', result='r', is_error=True, failure_kind=RATE_LIMITED, resets_at_is_fallback=True).to_dict() → failureKind 'rate_limited', resetsAtIsFallback True, no resetsAt key
<!-- opsx:tdd:1.2:end -->
- [ ] 1.3 In `tests/unit/test_events.py`, cover the D2 rule for both events with one
      parametrized test.
- [ ] 1.4 In `tests/unit/test_contract.py`, add one case: an error and a done carrying the three
      wire keys project with none of them (design D4). Do not change `contract.py`.

## 2. Parser failures

<!-- opsx:phase-summary:2:begin -->
**Goal**: claude-code, agy and opencode report resets_at on quota and rate-limit failures
**Input**: claude_code.py, agy.py, opencode.py; design D5, D8, D9
**Output**: ClaudeChatParser, AgyChatParser.failure, fallback flag fix
**Validation**: uv run pytest tests/unit/test_claude_code.py tests/unit/test_agy.py tests/unit/test_opencode.py
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 In `src/chat_engine/harnesses/claude_code.py`, set `resets_at_is_fallback=True` on the
      `quota_exhausted` and `rate_limited` results of `result_failure` (design D8).
- [ ] 2.2 In `src/chat_engine/harnesses/claude_code.py`, add `ClaudeChatParser(ClaudeStreamParser)`
      that records `rate_limit_event` lines and offers `failure(value)` with the D8 ladder;
      `ClaudeCodeHarness.parse` returns it (design D8).
<!-- opsx:tdd:2.2:begin -->
  - **Input**: A ClaudeCodeHarness().parse(...) parser fed rate_limit_event lines through decode, then a result or assistant line through failure
  - **Expected Output**: DriverFailure with the D8 ladder's resets_at, and resets_at_is_fallback = resets_at is None
  - **Validation**: uv run pytest tests/unit/test_claude_code.py
  - **Test Cases (behaviours to cover):**
    - TC1: rate_limit_event five_hour rejected resetsAt 100 and seven_day rejected resetsAt 200, then result error 'rate_limit' → QUOTA_EXHAUSTED, resets_at 200, fallback False
    - TC2: one rate_limit_event status 'allowed' resetsAt 150, then assistant api_error_status 429 → RATE_LIMITED, resets_at 150
    - TC3: no rate_limit_event, then result error 'rate_limit' → resets_at None, fallback True
    - TC4: rate_limit_event with resetsAt true, NaN, -1 or 5000000000 only → resets_at None, fallback True
    - TC5: result error 'authentication_failed' → AUTH_FAILED, resets_at None, fallback False; a plain result → None
<!-- opsx:tdd:2.2:end -->
- [ ] 2.3 In `tests/unit/test_claude_code.py`, extend `test_failure_maps_the_result_line` to
      assert `resets_at_is_fallback`, and add the parser ladder test.
- [ ] 2.4 In `src/chat_engine/harnesses/agy.py`, add the injectable clock, the kept non-JSON
      lines and `AgyChatParser.failure(value)` with the D9 rules; `AgyHarness` takes an optional
      `clock` and passes it to the parser (design D9).
<!-- opsx:tdd:2.4:begin -->
  - **Input**: An AgyChatParser with a fixed clock, fed non-JSON lines through decode, then a result event through failure
  - **Expected Output**: QUOTA_EXHAUSTED or RATE_LIMITED with the D9 resets fields, or None
  - **Validation**: uv run pytest tests/unit/test_agy.py
  - **Test Cases (behaviours to cover):**
    - TC1: non-JSON line 'Individual quota reached. Resets in 1h2m3s', then result status ERROR, clock 1000 → QUOTA_EXHAUSTED, resets_at 4723, fallback False, message is that line
    - TC2: result status ERROR with error 'Baseline model quota reached, refresh on December 20, 2026' → QUOTA_EXHAUSTED, resets_at = local midnight of that date
    - TC3: result error 'Baseline model quota reached' with no reset text → resets_at None, fallback True
    - TC4: non-JSON line 'RESOURCE_EXHAUSTED' or result error '429 Too Many Requests', status ERROR → RATE_LIMITED, resets_at None, fallback True
    - TC5: the same quota line with result status SUCCESS, or a step_update event → None
<!-- opsx:tdd:2.4:end -->
- [ ] 2.5 In `tests/unit/test_agy.py`, add one parametrized test of `AgyChatParser.failure`.
- [ ] 2.6 In `tests/unit/test_opencode.py`, extend `test_failure_classifies_error_lines` to assert
      `resets_at_is_fallback` for the quota and rate cases. Do not change `opencode.py`.
- [ ] 2.7 In `src/chat_engine/harnesses/base.py`, document the optional parser member
      `failure(value) -> DriverFailure | None` in the `ChatStreamParser` comment (design D5).

## 3. Relay and service

<!-- opsx:phase-summary:3:begin -->
**Goal**: The typed failure reaches the terminal event and EndedTurn
**Input**: relay.py, chat_service.py, messages.py; design D5-D7, D10
**Output**: Relay attaches the latest failure to failed terminals; EndedTurn carries the three fields
**Validation**: uv run pytest tests/unit/test_runner_relay.py tests/unit/test_runner_local.py tests/unit/test_chat_service.py
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 In `src/chat_engine/runner/relay.py`, ask the parser's `failure` first, else
      `driver_failure` (design D5), keep the latest non-None failure (design D6), and attach it in
      `_Turn.terminal` to the `exit` error and to a held `DoneEvent` with `is_error=True` only
      (design D7).
<!-- opsx:tdd:3.1:begin -->
  - **Input**: A relay over a turn whose fake harness parser reports failures and ends with a given terminal
  - **Expected Output**: The terminal carries the latest failure only on the exit error and a failed done
  - **Validation**: uv run pytest tests/unit/test_runner_relay.py tests/unit/test_runner_local.py
  - **Test Cases (behaviours to cover):**
    - TC1: parser failure RATE_LIMITED on line 1 and QUOTA_EXHAUSTED resets 200 on line 2, child exits 1 with no done → terminal ErrorEvent code 'exit', failure_kind QUOTA_EXHAUSTED, resets_at 200
    - TC2: the same failures with a held DoneEvent is_error True → terminal DoneEvent keeps session_id and carries QUOTA_EXHAUSTED
    - TC3: a failure line then a successful DoneEvent, or a turn stopped by timeout or abort → terminal has failure_kind None
    - TC4: a parser with no failure member and a harness with failure → the harness failure reaches the exit error
<!-- opsx:tdd:3.1:end -->
- [ ] 3.2 Add relay tests in `tests/unit/test_runner_relay.py` (or the module that already drives
      a relay end to end, such as `tests/unit/test_runner_local.py`) for the D6 and D7 rules.
- [ ] 3.3 In `src/chat_engine/service/messages.py`, add `turn_failure_from_event(event)`; in
      `src/chat_engine/service/chat_service.py`, add the three fields to `EndedTurn` and fill them
      in `_end` from `relay.terminal` (design D10).
<!-- opsx:tdd:3.3:begin -->
  - **Input**: A ChatService turn whose runner source yields a terminal error or done dict
  - **Expected Output**: ChatBackend.turn_ended gets EndedTurn with failure_kind, resets_at and resets_at_is_fallback from the terminal
  - **Validation**: uv run pytest tests/unit/test_chat_service.py
  - **Test Cases (behaviours to cover):**
    - TC1: terminal {type:error, code:exit, failureKind:quota_exhausted, resetsAt:200, resetsAtIsFallback:false} → EndedTurn failure_kind QUOTA_EXHAUSTED, resets_at 200, error_code 'exit'
    - TC2: terminal {type:done, isError:true, failureKind:rate_limited, resetsAtIsFallback:true} → failure_kind RATE_LIMITED, resets_at None, fallback True
    - TC3: terminal with no failure keys, or failureKind 'unknown', or resetsAt true → the defaults (None, None, False)
<!-- opsx:tdd:3.3:end -->
- [ ] 3.4 In `tests/unit/test_chat_service.py`, add one test that `EndedTurn` carries the failure
      of an error terminal and of a failed done terminal, and the defaults for a plain error.

## 4. Checks

<!-- opsx:phase-summary:4:begin -->
**Goal**: The repo's lint, type and unit gates pass
**Input**: Phases 1-3
**Output**: A green feat: commit
**Validation**: ruff check, ruff format --check, mypy src, pytest tests/unit all exit 0
<!-- opsx:phase-summary:4:end -->


- [ ] 4.1 Run `uv sync --extra fastapi --group dev`, `uv run ruff check .`,
      `uv run ruff format --check .`, `uv run mypy src` and `uv run pytest tests/unit`; all pass.
      Use a `feat:` Conventional Commit, so release-please bumps the patch (`0.2.x`).

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-15
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 5 task(s)
- 20 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
