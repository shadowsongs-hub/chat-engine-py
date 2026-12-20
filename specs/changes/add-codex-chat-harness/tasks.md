# Tasks: add-codex-chat-harness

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `feat/add-codex-chat-harness` | Code changes — the codex driver, prober, pricing, registry id, README and unit tests; PR base main |
| `agentic-conductor` | `~/canonical/agentic-conductor` | `main` | Not involved — the consuming-app wiring is a later part of epic HARN-4330 |
<!-- opsx:repos-table:end -->


Branch `feat/add-codex-chat-harness` off `main`. One `feat:` Conventional Commit (release-please
opens the minor release). Do not merge the release PR. Never write a host, IP, private registry
URL or ticket id outside `specs/` (design D17). No task runs a live `codex` binary: every test
mocks the process or feeds recorded JSONL lines.

## 1. Codex pricing

<!-- opsx:phase-summary:1:begin -->
**Goal**: Give a Codex turn a list price, or None for an unpriced model (D14).
**Input**: pricing.py at origin/main 7046ade; OpenAI's official API pricing page.
**Output**: CODEX_PRICES and codex_turn_cost in pricing.py.
**Validation**: uv run pytest tests/unit/test_codex.py -q -k cost exits 0
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 In `src/chat_engine/harnesses/pricing.py`, add `CODEX_PRICES: dict[str, ModelPrice]`
      and `codex_turn_cost(model: str, usage: Mapping[str, Any]) -> float | None` (design D14).
      Reuse `Rates`/`ModelPrice`. Leave `PRICES`, `call_cost` and `TurnCostMeter` unchanged.
      Fill the rates from OpenAI's official API pricing page, standard tier, for the
      `visibility == "list"` slugs in design C9. Put the page URL and the date read in a
      comment. Leave out any slug the page does not list. If the page cannot be read, ship the
      table empty with that comment and say so in the PR. Create `tests/unit/test_codex.py`
      with the pricing tests of this task; task 2.4 extends it.
<!-- opsx:tdd:1.1:begin -->
  - **Input**: uv run pytest tests/unit/test_codex.py -q -k cost
  - **Expected Output**: All selected tests pass, exit 0
  - **Validation**: Zero failures; tests read the rates from CODEX_PRICES, so they hold with any filled values
  - **Note**: When CODEX_PRICES ships empty (official page unreadable), TC1 runs against a slug added through monkeypatch of CODEX_PRICES.
  - **Test Cases (behaviours to cover):**
    - TC1: codex_turn_cost(<slug in CODEX_PRICES>, {input_tokens: 1000, cached_input_tokens: 400, cache_write_input_tokens: 100, output_tokens: 200}) → (600*input + 400*cache_read + 100*input + 200*output) / 1e6, computed from that slug's Rates (D14)
    - TC2: codex_turn_cost(<slug not in CODEX_PRICES>, any usage) → None; codex_turn_cost(<priced slug>, {}) → None, as a usage with no counts is unpriced
<!-- opsx:tdd:1.1:end -->

## 2. The codex driver

<!-- opsx:phase-summary:2:begin -->
**Goal**: Run, resume, parse and classify Codex chat turns (D1-D12).
**Input**: Phase 1; opencode.py and agy.py as patterns; the Codex facts C1-C10 in design.md.
**Output**: src/chat_engine/harnesses/codex.py and tests/unit/test_codex.py.
**Validation**: uv run pytest tests/unit/test_codex.py -q exits 0; uv run mypy src exits 0
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 Create `src/chat_engine/harnesses/codex.py` with `CodexChatHarness` (name
      `CODEX_HARNESS`, label `codex`, `cache_profile = None`, injectable `clock`) and its
      module-level registration (design D1). Implement `argv` (D2, D3, D5, D6, R2): the
      `exec`/`exec resume <id>` form, the bypass flags, `--ignore-user-config`,
      `--skip-git-repo-check`, `-m`, the `-c` overrides through a `_toml_value` helper,
      `--add-dir`, `extra_args`, then `-`. Refusals: `harness_compact_unsupported`,
      `harness_config_invalid` (a server with no command, conflicting env values, or an
      argument over 120 000 bytes) and `harness_guard_required`. `argv` writes the
      `_WorkspaceRecord` (model, servers, allowed MCP names, requested session).
- [ ] 2.2 In the same module, implement `stdin` (D7: the message, then one
      `Attached image: <path>. Open it with your file tool.` line per image, UTF-8), `env` (D4:
      the MCP servers' env values merged into the child env), `parse` (pops the record),
      `verify`, `surface_for`, `session_missing` (D11), `transcript`, `context_categories`
      (D8), and `failure` (D10, with the reset-time parse against `clock`).
- [ ] 2.3 In the same module, implement `CodexChatParser`: `decode`, `verify` (D11), `events`
      (the D9 table), `call_boundary` and `turn_usage` (D12, with `cost_usd` from
      `codex_turn_cost`). Expose `session_id`, as the relay reads it on a ceiling stop.
- [ ] 2.4 Extend `tests/unit/test_codex.py` (created in 1.1), modelled on `tests/unit/test_opencode.py`: pure calls
      and recorded JSONL lines, no subprocess. Cover the TCs of this phase. Use `parametrize`
      rows for the argv variants and the failure texts instead of one function each.
<!-- opsx:tdd:2.4:begin -->
  - **Input**: uv run pytest tests/unit/test_codex.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures; each test fails when its D-numbered rule is removed
  - **Test Cases (behaviours to cover):**
    - TC1: CodexChatHarness().argv(ChatTurnSpec(model='gpt-5.5', session_id=None, workspace=tmp, effort='high', system_prompt='S', mcp_config={'mcpServers': {'app': {'command': 'srv', 'args': ['a'], 'env': {'TOKEN': 'x'}}}})) → list starts ['codex','exec'], holds '--json', '--skip-git-repo-check', '--ignore-user-config', both bypass flags, '-m','gpt-5.5', '-c','model_reasoning_effort="high"', a developer_instructions override and an mcp_servers override with env_vars ['TOKEN'], ends with '-'; no argument contains 'x' (D2-D4)
    - TC2: argv with session_id='<uuid>' → starts ['codex','exec','resume','<uuid>']; argv with effort=None and system_prompt=None → no model_reasoning_effort or developer_instructions override (D2, D3)
    - TC3: argv with allowed_tools=('mcp__app__read','Bash') and pre_tool_command='guard' → mcp_servers override gives app enabled_tools ['read'] and a hooks override with PreToolUse matcher '*', command 'guard', timeout 30, onFailure 'block' (D5, D6)
    - TC4: argv refusals → HarnessRefusal code per case: compact=True → harness_compact_unsupported; a server with no command → harness_config_invalid; two servers setting TOKEN to different values → harness_config_invalid; system_prompt of 130 000 chars → harness_config_invalid; allowed_tools=() with pre_tool_command=None → harness_guard_required (D4, D5, D8, R2)
    - TC5: env(turn with server env {'TOKEN': 'x'}, {'PATH': '/bin'}) → {'PATH': '/bin', 'TOKEN': 'x'}; stdin(turn, 'hi', [StoredImage(path=/w/a.png …)]) → b'hi\n\nAttached image: /w/a.png. Open it with your file tool.' (D4, D7)
    - TC6: parser fed recorded lines thread.started, turn.started, item.started mcp_tool_call, item.completed mcp_tool_call (status completed, text content), item.completed agent_message, turn.completed{usage} → MetaEvent(model, thread_id), ToolEvent('mcp__app__read'), ToolResultEvent(is_error=False, result_chars=len(text)), TextEvent, DoneEvent(is_error=False, result=<text>, usage with input = input-cached, cache_read = cached, cache_write, output) (D9, D12)
    - TC7: parser item variants → command_execution completed with exit_code 1 gives ToolEvent 'Bash' + ToolResultEvent(is_error=True); file_change completed alone gives ToolEvent 'Edit' with the first path + its result; reasoning, todo_list and a top-level error line give no events (D9)
    - TC8: parser turn.failed{error.message='boom'} → DoneEvent(is_error=True, result='boom'); a second terminal line after it → no event (D9)
    - TC9: parser resumed with requested session 'A' fed thread.started thread_id 'B' → verify gives the session mismatch surface, surface_for check returns a session_not_found error, events end with DoneEvent(is_error=True) (D11)
    - TC10: call_boundary over turn.started, item.started tool, item.completed tool, item.completed agent_message → CallBoundary(0, None) on turn.started, CallBoundary(1, None) on the agent_message line, None on the others (D12)
    - TC11: harness.failure on turn.failed/error messages → kind per case: 'Not logged in' → AUTH_FAILED; 'To use Codex with your ChatGPT plan, upgrade to Plus' → AUTH_FAILED; 'You’ve hit your usage limit. Try again at 3:15 PM.' with clock pinned → QUOTA_EXHAUSTED with resets_at = that local time; 'Quota exceeded. Check your plan and billing details.' → QUOTA_EXHAUSTED, resets_at None, fallback True; 'rate limit exceeded: slow down' → RATE_LIMITED; 'Selected model is at capacity. Please try a different model.' → UPSTREAM_UNAVAILABLE; 'boom' or an item.completed line → None (D10)
    - TC12: session_missing('Error: no rollout found for thread id 1234') → True; session_missing('other') → False (D11)
<!-- opsx:tdd:2.4:end -->

## 3. Register the codex id

<!-- opsx:phase-summary:3:begin -->
**Goal**: Make codex a built-in driver id, loaded lazily (D15).
**Input**: Phase 2; registry.py and harnesses/__init__.py.
**Output**: CODEX_HARNESS exported and loaded on first lookup; extended registry tests.
**Validation**: uv run pytest tests/unit/test_harness_base.py -q exits 0
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 In `src/chat_engine/harnesses/registry.py`, add `CODEX_HARNESS = "codex"` beside
      `OPENCODE_HARNESS` and import `chat_engine.harnesses.codex` in `_load_builtin_drivers`.
      Export `CODEX_HARNESS` from `src/chat_engine/harnesses/__init__.py` and add it to
      `__all__` (design D15).
- [ ] 3.2 Extend `tests/unit/test_harness_base.py` (design D16): the lazy-load test at line 126
      and `test_the_built_in_drivers_are_registered` gain `codex`. Turn the opencode lookup test
      into a `parametrize` over `opencode` and `codex`.
<!-- opsx:tdd:3.2:begin -->
  - **Input**: uv run pytest tests/unit/test_harness_base.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: fresh interpreter imports chat_engine.harnesses → no driver module loaded (codex included); chat_harness_names() → holds 'claude-code', 'agy', 'opencode', 'codex' (extend test_the_package_import_loads_no_driver_and_a_lookup_loads_both)
    - TC2: chat_harness(name) for name in ('opencode', 'codex') → driver whose name equals the registry id and which has callable argv (parametrize the opencode lookup test)
<!-- opsx:tdd:3.2:end -->

## 4. CodexProber

<!-- opsx:phase-summary:4:begin -->
**Goal**: Report Codex login and models from local commands only (D13).
**Input**: probers.py and test_probers.py at origin/main 7046ade.
**Output**: CodexProber and its rows in test_probers.py.
**Validation**: uv run pytest tests/unit/test_probers.py -q exits 0
<!-- opsx:phase-summary:4:end -->


- [ ] 4.1 In `src/chat_engine/harnesses/probers.py`, add `CodexProber` with `login` (`codex
      login status`) and `models` (`codex debug models`), per design D13. No account key.
- [ ] 4.2 Extend `tests/unit/test_probers.py` with `CodexProber` cases. Reuse its fake
      `ProbeRunner` helper, and use `parametrize` rows for the login outcomes.
<!-- opsx:tdd:4.2:begin -->
  - **Input**: uv run pytest tests/unit/test_probers.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: CodexProber().login('codex', fake run) → per case: exit 0 stderr 'Logged in using ChatGPT' → logged_in/pass; exit 0 stderr 'API key configured - sk-…' → logged_in/pass; exit 1 stderr 'Not logged in' → logged_out/not_logged_in; exit 1 stderr 'Error checking login status: x' → unknown/probe_failed (add rows to test_each_prober_maps_login_output); the argv seen is ['codex','login','status']
    - TC2: CodexProber().login and .models with a run that returns None → unknown/probe_failed and None (add CodexProber to test_a_probe_that_did_not_finish_is_a_probe_failure)
    - TC3: CodexProber().models('codex', run with stdout {'models': [{slug:'gpt-6-sol', visibility:'list', supported_reasoning_levels:[max, low, ultra, persistent, high]}, {slug:'hidden', visibility:'hide', …}]}) → (HarnessModel('gpt-6-sol', ('low','high','max')),); argv seen ['codex','debug','models'] (D13)
    - TC4: CodexProber().models with non-zero exit, non-JSON stdout, or no list models → None (add to test_a_malformed_model_list_gives_none_or_no_models)
<!-- opsx:tdd:4.2:end -->

## 5. Docs and verification

<!-- opsx:phase-summary:5:begin -->
**Goal**: Document the new driver and prober, and run the full repo checks.
**Input**: Phases 1-4.
**Output**: README.md updated; every AGENTS.md check green.
**Validation**: All AGENTS.md commands exit 0
<!-- opsx:phase-summary:5:end -->


- [ ] 5.1 In `README.md`, list `codex` among the built-in drivers (`chat_engine.harnesses.codex`:
      `CodexChatHarness`, `CodexChatParser`) and `CodexProber` among the probers (design D15).
- [ ] 5.2 Run the repo checks from `AGENTS.md`: `uv sync --extra fastapi --group dev`,
      `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`,
      `uv run pytest tests/unit`. All exit 0. Quote the results and the two counts (new test
      functions, added source lines) in the PR body.
<!-- opsx:tdd:5.2:begin -->
  - **Input**: uv sync --extra fastapi --group dev && uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
  - **Expected Output**: Every command exits 0
  - **Validation**: Zero lint, format, type or test failures; results quoted in the PR body
<!-- opsx:tdd:5.2:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-20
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
