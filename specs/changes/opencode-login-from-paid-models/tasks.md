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
| `chat-engine-py` | `.` | `feat/opencode-login-from-paid-models` | Code changes — OpencodeProber.login() in src/chat_engine/harnesses/probers.py, with unit tests |
<!-- opsx:repos-table:end -->

## 1. Login fallback

<!-- opsx:phase-summary:1:begin -->
**Goal**: login() reads logged_in when paid provider models are listed, even with no auth list connection
**Input**: probers.py at origin/main @ 850241a, design D1-D3
**Output**: login() falls back to models() on no connection or an auth list failure
**Validation**: uv run pytest tests/unit/test_probers.py -k login passes
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 In `src/chat_engine/harnesses/probers.py`, change `OpencodeProber.login()` per design
      D1-D3: keep `auth list` first; on no connection or on any `auth list` failure, call
      `self.models(binary, run)`; a non-empty result returns `logged_in/pass`; otherwise return
      the outcome `auth list` alone gave (`logged_out` or `probe_failed` with its reason).
      Update the class docstring to name both signals.
<!-- opsx:tdd:1.1:begin -->
  - **Input**: The results of `opencode auth list --standalone --format json` and `opencode api GET /api/model` from the ProbeRunner
  - **Expected Output**: logged_in/pass on a connection (one command run) or on at least one paid model; logged_out/not_logged_in when auth list has no connection and no paid model is listed; unknown/probe_failed with the auth list reason when auth list fails and no paid model is listed
  - **Validation**: uv run pytest tests/unit/test_probers.py -k login
  - **Test Cases (behaviours to cover):**
    - TC1: login('opencode', run) with auth list '[{"id":"opencode-go","connections":[{"type":"credential"}]}]' → result 'pass', and the runner saw only the auth list command
    - TC2: auth list '[]' and /api/model with one row providerID 'anthropic', modelID 'claude-x' (no apiKey 'public') → result 'pass', login 'logged_in'
    - TC3: auth list '[]' and /api/model '{"data": []}', or only rows with settings.apiKey 'public', or exit 1, or None → result 'not_logged_in', login 'logged_out'
    - TC4: auth list exit 1, 'not json', '{}' or None, and /api/model with one paid row → result 'pass'
    - TC5: auth list exit 1, 'not json', '{}' or None, and /api/model with no paid row → result 'probe_failed' with a non-empty reason
<!-- opsx:tdd:1.1:end -->

## 2. Tests

<!-- opsx:phase-summary:2:begin -->
**Goal**: Unit tests cover each login path with separate answers for the two commands
**Input**: tests/unit/test_probers.py, design D4
**Output**: A sequenced fake runner and parametrized login cases
**Validation**: ruff, mypy and pytest tests/unit pass
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 In `tests/unit/test_probers.py`, add a sequenced fake runner that answers `auth list`
      and `api GET /api/model` separately, and cover the cases in design D4. Adjust the
      "only `auth list` ran" assertion in `test_each_prober_maps_login_output` so it holds for
      the opencode cases that still run one command.
<!-- opsx:tdd:2.1:begin -->
  - **Input**: tests/unit/test_probers.py at origin/main
  - **Expected Output**: The TCs of task 1.1 are covered by parametrize rows; existing claude and agy login cases unchanged
  - **Validation**: uv run pytest tests/unit/test_probers.py
<!-- opsx:tdd:2.1:end -->
- [ ] 2.2 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`; all pass.
<!-- opsx:tdd:2.2:begin -->
  - **Input**: The working tree after phases 1 and 2
  - **Expected Output**: All four commands exit 0
  - **Validation**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
<!-- opsx:tdd:2.2:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-12
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 3 task(s)
- 5 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
