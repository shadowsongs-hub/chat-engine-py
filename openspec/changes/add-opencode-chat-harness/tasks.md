# Tasks: add-opencode-chat-harness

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `feat/add-opencode-chat-harness` | Code changes — the opencode driver, its registry id and its tests; PR base `consolidation/HARN-3468-1` |
| `agentic-conductor` | `~/canonical/agentic-conductor` | `main` | Not involved — read-only source of the opencode facts at 7a34a195b |
<!-- opsx:repos-table:end -->

Open the pull request against `consolidation/HARN-3468-1`. Use a `feat` commit. The release is
HARN-3557; do not merge the release-please PR. Never name a host or IP in source, tests or docs
(`AGENTS.md` invariant 3, design D16).

## 1. Register the opencode id

<!-- opsx:phase-summary:1:begin -->
**Goal**: Make `opencode` a built-in chat driver id (D15).
**Input**: registry.py and harnesses/__init__.py at a9228c8.
**Output**: the `OPENCODE_HARNESS` id, exported and lazily loaded; the extended lazy-load test.
**Validation**: uv run pytest tests/unit/test_harness_base.py -q exits 0
<!-- opsx:phase-summary:1:end -->

- [ ] 1.1 In `src/chat_engine/harnesses/registry.py` add `OPENCODE_HARNESS = "opencode"` beside
      `AGY_HARNESS`, and import `chat_engine.harnesses.opencode` in `_load_builtin_drivers`
      (design D15). Export `OPENCODE_HARNESS` from `src/chat_engine/harnesses/__init__.py`.
- [ ] 1.2 Extend the lazy-load test in `tests/unit/test_harness_base.py` (its TC5): importing
      `chat_engine.harnesses` loads no driver module, and `chat_harness_names()` then holds
      `opencode` beside `claude-code` and `agy`.
<!-- opsx:tdd:1.2:begin -->
  - **Input**: uv run pytest tests/unit/test_harness_base.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: in a fresh interpreter, import chat_engine.harnesses → sys.modules holds no driver module (opencode included); then chat_harness_names() → contains 'claude-code', 'agy' and 'opencode' (extend the existing TC5 test)
    - TC2: chat_harness('opencode') → an object whose name is OPENCODE_HARNESS and which has argv (find_chat_harness keeps it)
<!-- opsx:tdd:1.2:end -->

## 2. The opencode driver

<!-- opsx:phase-summary:2:begin -->
**Goal**: Run and parse chat turns on opencode with only the app's MCP tools (D1-D14).
**Input**: Phase 1; agy.py and claude_stream.py at a9228c8; the facts F1-F11 of the design.
**Output**: src/chat_engine/harnesses/opencode.py and tests/unit/test_opencode.py.
**Validation**: uv run pytest tests/unit/test_opencode.py -q exits 0
<!-- opsx:phase-summary:2:end -->

- [ ] 2.1 Add `src/chat_engine/harnesses/opencode.py` with `OpencodeChatHarness`: `name`,
      `label = "opencode"`, `cache_profile = None`; `argv` per D1, D7, D8 and D10 (refusals
      first, then the argv, then the per-workspace record of model and server names); `stdin`
      returns the message as UTF-8 (D1); `env` adds `OPENCODE_CONFIG_CONTENT`,
      `OPENCODE_DISABLE_PROJECT_CONFIG=1` and `OPENCODE_DISABLE_AUTOUPDATE=1` (D2) with the
      config document of D3, D4 and D5; `session_missing` returns False (D6); `transcript`,
      `context_categories` per D13; `surface_for` per D11; `failure` per D12. Register the driver
      at import. The module docstring states R2.
- [ ] 2.2 In the same module add `OpencodeChatParser` per D9, D10 and D11: `decode`, `verify`,
      `events`, `call_boundary`, `turn_usage`. Reuse `tool_path` and the agy helpers named in
      the design's Reuse section.
- [ ] 2.3 Add `tests/unit/test_opencode.py` with fake opencode JSON lines and no process:
      the argv, the env config document, the refusals, the parser events, usage, boundaries,
      name mapping and failures. Use parametrize rows over new test functions.
<!-- opsx:tdd:2.3:begin -->
  - **Input**: uv run pytest tests/unit/test_opencode.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: argv(turn with model m, effort None | effort 'high' | model 'm#low' with effort 'high', session None | 's1', extra_args ('--x',)) → starts `opencode --standalone run --format json --agent chat-engine`, `-m m` | `-m m#high` | `-m m#low`, `--session s1` only when resumed, extra args last, and the message never in argv
    - TC2: argv(turn with compact | images | pre_tool_command set | an MCP server with no command) → HarnessRefusal with code harness_compact_unsupported | harness_images_unsupported | harness_guard_unsupported | harness_config_invalid
    - TC3: stdin(turn, 'hi', []) → b'hi'
    - TC4: env(turn with system_prompt P and mcp_config {mcpServers: {s_1: {command, args, env}}}, allowed_tools None) → OPENCODE_DISABLE_PROJECT_CONFIG='1', OPENCODE_DISABLE_AUTOUPDATE='1', and OPENCODE_CONFIG_CONTENT parses to agent chat-engine with prompt P, mcp s_1 as a local server with codemode false, permission `*` deny then `s_1_*` allow; with system_prompt None → no prompt key
    - TC5: env(turn with allowed_tools ('Read', 'mcp__s_1__get')) → permission `*` deny then only `s_1_get` allow
    - TC6: parser over [step_start, text 'a', tool_use completed of `s_1_get` with input and output, step_finish tool-calls with tokens, step_start, text 'b', step_finish stop with tokens] after argv recorded server `s_1` → MetaEvent(model, session_id), TextEvent('a'), ToolEvent(id=part.id, name='mcp__s_1__get'), ToolResultEvent(is_error False, result_chars=len(output)), TextEvent('b'), DoneEvent(result 'b', is_error False, usage summing both steps with output = output + reasoning, cache read/write, context = last step's input + cache, cost None)
    - TC7: tool_use with state.status 'error' → ToolResultEvent(is_error True) sized from state.error
    - TC8: tool name `a_b_c` with no recorded servers → `mcp__a__b_c`; with recorded server `a_b` → `mcp__a_b__c`; name `plain` → `plain`
    - TC9: call_boundary on the first and second step_start → CallBoundary(finished 0, context None), then (finished 1, context of step 1); a non-step line → None
    - TC10: verify(first step_start) → surface (['chat-engine'], [...]); surface_for(check) error over that surface → None, over ([], []) → an error text
    - TC11: an `error` line with error.message | a `provider.no-route` line → DoneEvent(is_error True, result = the message)
    - TC12: failure(an error line with 'AuthenticationError' | 'Quota exhausted ... Resets at 2026-12-11T00:00:00Z' | 'Too Many Requests' | a text line) → AUTH_FAILED | QUOTA_EXHAUSTED with that epoch | RATE_LIMITED | None
    - TC13: session_missing(any stderr) → False; transcript(...) → status 'missing'
<!-- opsx:tdd:2.3:end -->

## 3. Live smoke check

<!-- opsx:phase-summary:3:begin -->
**Goal**: Prove the driver on the real opencode binary and the OpenCode Go account (ticket scope 4).
**Input**: Phase 2; opencode 2.4.x and a connected OpenCode Go account on the dev host.
**Output**: the evidence in the PR body; parser fixes with their unit cases.
**Validation**: the PR body has a `## Live smoke check` section with the four runs; uv run pytest tests/unit exits 0
<!-- opsx:phase-summary:3:end -->

- [ ] 3.1 On the dev host, with the real `opencode` binary and the OpenCode Go account, run
      turns through `LocalTurnRunner` and `OpencodeChatHarness` with a small stdio MCP server
      written for the check (kept out of the repo): (a) a fresh turn with a system prompt;
      (b) a turn that calls the MCP tool, and is asked to use a built-in file tool, which must
      not run (R1); (c) a resumed turn that answers from (a)'s history; (d) a turn aborted
      mid-run, after which no `opencode` process of the turn is left (D14). Fix each parser or
      config assumption the real output disproves, and add a unit case for it. Put the event
      lists and the process check in the PR body under `## Live smoke check`, with the host
      named only as "the dev host".
- [ ] 3.2 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`; all exit 0.
