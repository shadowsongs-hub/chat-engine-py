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
| `chat-engine-py` | `.` | `feat/discover-opencode-connected-providers` | Code changes — OpencodeProber login and parse_api_models in src/chat_engine/harnesses/probers.py, with unit tests |
<!-- opsx:repos-table:end -->

## 1. Probe changes

<!-- opsx:phase-summary:1:begin -->
**Goal**: OpencodeProber reports every connected provider and logs in on any authenticated integration
**Input**: probers.py at origin/main, design D1-D3
**Output**: login() reads opencode auth list JSON; parse_api_models() keeps every non-free row as <providerID>/<modelID>
**Validation**: uv run pytest tests/unit/test_probers.py passes
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 Change `OpencodeProber.login()` in `src/chat_engine/harnesses/probers.py` to run
      `[binary, "auth", "list", "--standalone", "--format", "json"]` and map the answer per
      design D1. Update the class docstring.
<!-- opsx:tdd:1.1:begin -->
  - **Input**: The stdout and exit status of `opencode auth list --standalone --format json`
  - **Expected Output**: logged_in/pass when an entry has a non-empty connections list; logged_out/not_logged_in when none has; unknown/probe_failed on None, a non-zero exit, or output that is not a JSON list
  - **Validation**: uv run pytest tests/unit/test_probers.py -k login
  - **Test Cases (behaviours to cover):**
    - TC1: login('opencode', run) with stdout '[{"id":"opencode-go","connections":[{"type":"credential"}]}]', exit 0 → result 'pass'
    - TC2: login with stdout '[]' or '[{"id":"x","connections":[]}]', exit 0 → result 'not_logged_in'
    - TC3: login with stdout 'not json' or '{}' (not a list), exit 0 → result 'probe_failed'
    - TC4: login with exit 1 → result 'probe_failed'; run returning None → covered by test_a_probe_that_did_not_finish_is_a_probe_failure
<!-- opsx:tdd:1.1:end -->
- [x] 1.2 Change `parse_api_models()` to keep every row except the free built-in rows
      (`settings.apiKey == "public"`), with id `<providerID>/<modelID>` and variants as
      efforts, per design D2. Update its docstring and the `GO_PROVIDER` comment (design D3).
      `GO_PROVIDER` stays exported.
<!-- opsx:tdd:1.2:begin -->
  - **Input**: The stdout of `opencode api GET /api/model`
  - **Expected Output**: One HarnessModel per non-free row, id '<providerID>/<modelID>', variants as efforts, in payload order; rows with settings.apiKey == 'public' dropped
  - **Validation**: uv run pytest tests/unit/test_probers.py -k models
  - **Test Cases (behaviours to cover):**
    - TC1: parse_api_models of rows opencode-go/m1 (variants low, high), google-ai-plan/gemini-4-neon, opencode/big-pickle (settings.apiKey 'public') → (HarnessModel('opencode-go/m1', ('low','high')), HarnessModel('google-ai-plan/gemini-4-neon', ()))
    - TC2: parse_api_models of only apiKey 'public' rows → (); OpencodeProber().models(...) → None
    - TC3: parse_api_models of {"data": []} → (); models() → None
    - TC4: OpencodeProber().models with exit 1 → None
    - TC5: malformed JSON → covered by test_a_malformed_model_list_gives_none_or_no_models
<!-- opsx:tdd:1.2:end -->

## 2. Tests

<!-- opsx:phase-summary:2:begin -->
**Goal**: Unit tests cover multi-provider, free-only, empty catalog and non-zero exit
**Input**: tests/unit/test_probers.py, design D4
**Output**: Extended parametrized tests
**Validation**: ruff, mypy and pytest tests/unit pass
<!-- opsx:phase-summary:2:end -->


- [x] 2.1 In `tests/unit/test_probers.py`, replace the `opencode-in` / `opencode-out` params of
      `test_each_prober_maps_login_output` with `auth list` JSON cases: one connected
      integration, an empty list, an integration with no connections, non-JSON output, and a
      non-zero exit (design D1, D4).
- [x] 2.2 Parametrize the opencode model test over a multi-provider payload, a free-only
      payload, an empty `data` list and a non-zero exit of `models()` (design D2, D4).
- [x] 2.3 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`; all pass.
<!-- opsx:tdd:2.3:begin -->
  - **Input**: The working tree after phases 1 and 2
  - **Expected Output**: All four commands exit 0
  - **Validation**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
<!-- opsx:tdd:2.3:end -->

## 3. Verify on opencode

<!-- opsx:phase-summary:3:begin -->
**Goal**: Confirm the parsed shapes on the real opencode CLI of the build host
**Input**: opencode on the build host, design Context and R1
**Output**: Version and probe results recorded in the PR body
**Validation**: login() and models() on the real CLI give logged_in and the connected providers' models
<!-- opsx:phase-summary:3:end -->


- [x] 3.1 On the build host, run `opencode --version`, `opencode auth list --standalone
      --format json` and `opencode api GET /api/model`. Confirm the shapes match design
      Context; adjust the parser if v2.5.1 differs (design R1). Record the version and the
      result of `OpencodeProber().login("opencode", run)` and `.models(...)` in the PR body.
<!-- opsx:tdd:3.1:begin -->
  - **Input**: The opencode CLI on the build host
  - **Expected Output**: auth list prints a JSON list of integrations with connections; /api/model rows carry providerID, modelID and free rows settings.apiKey 'public'; login() gives logged_in and models() lists the connected providers' models
  - **Validation**: Version and probe output recorded in the PR body; parser adjusted if v2.5.1 differs (design R1)
<!-- opsx:tdd:3.1:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-11
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 4 task(s)
- 9 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
