# Tasks: extract-chat-harness-core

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `feat/extract-chat-harness-core` | Code changes — Layer 2 harnesses and runner, tests, CI import step, README |
| `agentic-conductor` | `~/canonical/agentic-conductor` | `main` | Not involved — read-only source of the copied code at d12cd063; its migration is HARN-3467 |
<!-- opsx:repos-table:end -->


Part 2 of 3 of HARN-3470. Source files are read from `shadowsongs-hub/agentic-conductor`
`origin/main` @ `d12cd063` (design Context); nothing is written there. Do not merge the
release-please PR (design R5).

## 1. Harness protocol, types and registry

<!-- opsx:phase-summary:1:begin -->
**Goal**: Give the package the neutral ChatHarness protocol, types and registry (D2, D3, D4).
**Input**: Layer 1 at chat-engine-py origin/main 0a7abd8; chatengine/harness.py at agentic-conductor d12cd063.
**Output**: src/chat_engine/harnesses/{__init__,base,registry}.py and their tests.
**Validation**: uv run pytest tests/unit/test_harness_base.py -q exits 0
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 Add `src/chat_engine/harnesses/base.py`: the `ChatHarness` protocol and the
      neutral types per design D2 and D3 (`ChatTurnSpec`, `HarnessCacheProfile`,
      `CallCacheUse`, `cache_miss`, `InitVerdict`, `HarnessRefusal`, `FailureKind`,
      `DriverFailure`, `CallBoundary`, `ChatStreamParser`, `SurfaceCheck`, `StoredImage`,
      `HarnessModel`, `ProbeOutcome`, `HarnessProber`, `ProbeRunner`, `QuotaUsage`,
      `EFFORT_LEVELS`, `driver_failure`), copied from `chatengine/harness.py` with no
      launch, guard or coding-harness code.
- [ ] 1.2 Add `src/chat_engine/harnesses/registry.py` and `harnesses/__init__.py` per design
      D4: `register_chat_harness`, `chat_harness`, `find_chat_harness`,
      `chat_harness_names`, `UnknownChatHarness`, and the lazy built-in load.
- [ ] 1.3 Add `tests/unit/test_harness_base.py`: the cache profile and `cache_miss` rules,
      the registry rules, and the lazy built-in load.
<!-- opsx:tdd:1.3:begin -->
  - **Input**: uv run pytest tests/unit/test_harness_base.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: HarnessCacheProfile(margin_seconds=0 | margin_seconds>=cache_ttl_seconds | min_context_tokens=-1) → ValueError naming the harness; a valid profile constructs
    - TC2: cache_miss(None | all-zero counts) → None; cache_read below half of input+cache_read+cache_write → True; at or above half → False
    - TC3: register_chat_harness(the same object twice) → no error and one entry; another object under a taken name → ValueError
    - TC4: chat_harness('nope') → UnknownChatHarness; find_chat_harness('nope') → None
    - TC5: in a fresh interpreter, import chat_engine.harnesses → sys.modules holds neither driver module; then chat_harness_names() → contains 'claude-code' and 'agy'
    - TC6: driver_failure(driver without a failure member, line) → None; with one → its DriverFailure
<!-- opsx:tdd:1.3:end -->

## 2. The claude-code driver

<!-- opsx:phase-summary:2:begin -->
**Goal**: Run and parse Claude Code chat turns with the enricher in place of Conductor's extractors (D5, D6, D11).
**Input**: Phase 1 types; chatengine/claude_code.py, chat.py and chat_pricing.py at d12cd063.
**Output**: harnesses/{pricing,claude_stream,claude_code}.py and two test files.
**Validation**: uv run pytest tests/unit/test_claude_stream.py tests/unit/test_claude_code.py -q exits 0
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 Add `src/chat_engine/harnesses/pricing.py`: copy `TurnCostMeter`, `call_cost` and
      `PRICES` from `chatengine/chat_pricing.py` (design D11).
- [ ] 2.2 Add `src/chat_engine/harnesses/claude_stream.py`: `ClaudeStreamParser`,
      `parse_stream_value`, `context_window`, `tool_path`, `init_surface` and the transcript
      reader (`read_transcript`, `parse_transcript`, `project_slug`), copied from
      `chatengine/chat.py` and `claude_code.py` and changed per design D5 (enricher in place
      of the Conductor extractors).
- [ ] 2.3 Add `src/chat_engine/harnesses/claude_code.py`: `ClaudeCodeHarness` with the argv
      of design D6, `stdin`, `env`, `verify`, `session_missing`, `failure`, `transcript`,
      `context_categories` and the context probe, registered under `claude-code`.
- [ ] 2.4 Add `tests/unit/test_claude_stream.py`: the parser's events on fixture lines, the
      enricher wiring, the cost meter and the transcript reader.
<!-- opsx:tdd:2.4:begin -->
  - **Input**: uv run pytest tests/unit/test_claude_stream.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: ClaudeStreamParser.events on fixture lines (system/init, stream_event text_delta, compact_boundary auto|manual|other, assistant tool_use, user tool_result, result with usage, unknown type) (parametrize) → MetaEvent with session id, TextEvent, CompactEvent or none, ToolEvent with path relative to the workspace, ToolResultEvent with result_chars, DoneEvent, none
    - TC2: a tool_use with NO_ENRICHMENT → ToolEvent with card, input and extra None; with a fake enricher returning ToolEnrichment(card, input, extra) → the event carries all three
    - TC3: a tool_result for a known tool_use id with a fake enricher → enrich_result receives the tool's name, its input, the raw result block and is_error, and its dict becomes the event's extra; an unknown id → name and input None
    - TC4: an enricher that raises in enrich_tool → the exception propagates out of events()
    - TC5: a result line after two finished calls → DoneEvent.usage.cost_usd equals the meter's priced sum and context_window comes from modelUsage (exact key, then key without a trailing [..] suffix); a call on an unpriced model → cost_usd None
    - TC6: call_boundary on message_start with no parent_tool_use_id → CallBoundary(finished_calls, context_tokens from input+cache_read+cache_creation); with a parent id or another line → None
    - TC7: read_transcript(workspace, non-UUID id) → status invalid; a missing file → missing; a fixture JSONL under CLAUDE_CONFIG_DIR/projects/<slug>/ → found, with sidechain and meta lines skipped, a tool part without a result marked failed, and card and input from the enricher
    - TC8: project_slug of a path with non-ASCII and astral characters, and of a path over 200 characters → the source's slug, and the cut slug with its base36 Java hash suffix
<!-- opsx:tdd:2.4:end -->
- [ ] 2.5 Add `tests/unit/test_claude_code.py`: the argv table, stdin, env rules, failure
      mapping and the context probe answer parse.
<!-- opsx:tdd:2.5:begin -->
  - **Input**: uv run pytest tests/unit/test_claude_code.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: ClaudeCodeHarness().argv(spec) for a table of specs (parametrize: plain; images; effort; resume; system_prompt; allowed_tools=() → --tools ''; allowed_tools=('Read','Grep') → --tools Read,Grep; add_dirs; extra_args; mcp_config with strict_mcp True and False) → the exact flag list of design D6, with --mcp-config <json> last
    - TC2: stdin(spec compact) → b'/compact'; a message starting with '/' → one leading space; an image turn → one stream-json user line with base64 image blocks then the attached-files list
    - TC3: env(spec, env with the compact kill switches, CLAUDE_TMPDIR and CLAUDE_CODE_ARTIFACT) → none of them remain; other keys are kept
    - TC4: session_missing(stderr with 'No conversation found with session ID') → True; other stderr → False
    - TC5: failure(result line with an auth error code | error 'rate_limit' | api_error_status 429 | a plain result | a non-result line) → AUTH_FAILED, QUOTA_EXHAUSTED, RATE_LIMITED, None, None
    - TC6: context_categories_from_response(categories with used rows, a free row, an unknown used id, a malformed token count, no categories list) → the four totals, the free row skipped, the unknown id skipped, None, None
    - TC7: context_categories with a fake CLI that answers the control_request → the ContextCategories; one that never answers or exits non-zero → None, with no exception
<!-- opsx:tdd:2.5:end -->

## 3. The agy driver

<!-- opsx:phase-summary:3:begin -->
**Goal**: Run and parse agy chat turns with a neutral hooks document and session marker (D7, D12).
**Input**: Phase 1 types; chatengine/agy.py, agy_chat.py, agy_usage.py, agy_launch.py helpers and hostd/session_marker.py at d12cd063.
**Output**: harnesses/{agy,agy_marker,agy_usage}.py and two test files.
**Validation**: uv run pytest tests/unit/test_agy.py tests/unit/test_agy_usage.py -q exits 0
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 Add `src/chat_engine/harnesses/agy_marker.py`: copy
      `conductor/hostd/session_marker.py` (stdlib only, runs as `python -I -m`).
- [ ] 3.2 Add `src/chat_engine/harnesses/agy_usage.py`: copy `chatengine/agy_usage.py`, with
      `EFFORT_LEVELS` from `harnesses/base.py` (design D12).
- [ ] 3.3 Add `src/chat_engine/harnesses/agy.py`: `AgyHarness` and `AgyChatParser` per
      design D7 (argv, `.agents/` files with an injectable git reader, hooks document with
      `AGY_HOOK_NAME`, stdin with `system_prompt` on a fresh conversation, `surface_for`,
      `session_missing`), registered under `agy`, with the enricher per design D5.
- [ ] 3.4 Add `tests/unit/test_agy.py`: argv, the `.agents/` refusals and files, stdin,
      the parser's events and surface verdicts, and the marker module.
<!-- opsx:tdd:3.4:begin -->
  - **Input**: uv run pytest tests/unit/test_agy.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: AgyHarness().argv(spec) (parametrize: fresh; resume; effort on a base model; effort on a model id that already ends in an effort; add_dirs) → the agy_chat_argv flag list, with -p '' last
    - TC2: argv(compact spec) → HarnessRefusal harness_compact_unsupported; a workspace whose .agents is a symlink, a file, holds a foreign entry, or is tracked by git (fake git reader) → HarnessRefusal harness_workspace_refused, and no file is written
    - TC3: argv(spec with mcp_config and pre_tool_command) → .agents/mcp_config.json equals the config, hooks.json holds AGY_HOOK_NAME with SessionStart, PreInvocation and a PreToolUse entry running the command; without pre_tool_command → no PreToolUse; without mcp_config → {'mcpServers': {}}
    - TC4: stdin(fresh spec with system_prompt, images) → one line whose content is the system prompt, the message, then one 'Attached image' line per image; a resumed spec → no system prompt
    - TC5: AgyChatParser.events on fixture lines (init, agent_response deltas and DONE usage, tool step RUNNING then DONE, a call_mcp_tool step, result SUCCESS and error) → MetaEvent, TextEvent, one ToolEvent then one ToolResultEvent with the enricher's extra, the Claude-shaped mcp__<server>__<tool> name, DoneEvent with summed usage and the error text
    - TC6: verify on a model step with and without a marker line for the conversation → surface (['agy-hooks'], []) or ([], []); a result before init → ended True; surface_for(SurfaceCheck(code, f)) → a check with the same code that fails without the marker
    - TC7: python -I -m chat_engine.harnesses.agy_marker <file> with valid hook JSON on stdin → prints {} and appends one line; with bad JSON or no argument → prints {}, exits 0, writes nothing
    - TC8: session_missing(stderr 'conversation "x" not found') → True; transcript → status missing
<!-- opsx:tdd:3.4:end -->
- [ ] 3.5 Add `tests/unit/test_agy_usage.py`: the `agy usage` parse and the quota state.
<!-- opsx:tdd:3.5:begin -->
  - **Input**: uv run pytest tests/unit/test_agy_usage.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: covered by the ported Conductor cases of tests/unit/chatengine/test_agy_usage.py: parse_agy_usage on fixture text (valid, malformed, missing fields) → groups or None
    - TC2: split_agy_effort and agy_quota_family for model ids with and without an effort suffix and for gemini and claude/gpt ids → (base, effort) and the family
    - TC3: quota_state_of a group with a spent bucket, several spent buckets, none spent → exhausted with the latest reset, or not exhausted
<!-- opsx:tdd:3.5:end -->

## 4. Probers

<!-- opsx:phase-summary:4:begin -->
**Goal**: Provide the host-side login and model probes (D12).
**Input**: Phase 1 types and phase 3 agy_usage; chatengine/coding_harnesses.py at d12cd063.
**Output**: harnesses/probers.py and its test file.
**Validation**: uv run pytest tests/unit/test_probers.py -q exits 0
<!-- opsx:phase-summary:4:end -->


- [ ] 4.1 Add `src/chat_engine/harnesses/probers.py`: copy `ClaudeProber`, `OpencodeProber`,
      `AgyProber`, `agy_model_ids`, `parse_api_models` and `agy_quota_usage` from
      `chatengine/coding_harnesses.py` (design D12).
- [ ] 4.2 Add `tests/unit/test_probers.py`: login and model results for each prober with a
      fake `ProbeRunner`.
<!-- opsx:tdd:4.2:begin -->
  - **Input**: uv run pytest tests/unit/test_probers.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: each prober's login with a fake ProbeRunner returning logged-in output, logged-out output, a non-zero exit, or None (timeout) → ProbeOutcome pass, not_logged_in, probe_failed with a reason
    - TC2: models with fake output (agy model list, opencode API model JSON, malformed text) → HarnessModel tuples with their efforts, or None
<!-- opsx:tdd:4.2:end -->

## 5. The local turn runner

<!-- opsx:phase-summary:5:begin -->
**Goal**: Run one turn as a supervised detached child with a file-backed relay and re-attach (D8, D9, D10, D11).
**Input**: Phases 1-3; the turn runner in chatengine/chat.py lines 1009-2062 at d12cd063.
**Output**: src/chat_engine/runner/{__init__,local,relay,process,metering}.py, conftest.py with the fake CLI, three test files.
**Validation**: uv run pytest tests/unit/test_runner_relay.py tests/unit/test_runner_local.py tests/unit/test_runner_metering.py -q exits 0
<!-- opsx:phase-summary:5:end -->


- [ ] 5.1 Add `src/chat_engine/runner/process.py`: the child env order of design D10, the
      `sh -c` wrapper, the spawn and the process-group signals.
- [ ] 5.2 Add `src/chat_engine/runner/relay.py`: `TurnState`, the turn directory files of
      design D8, `turn_ended`, `ChatRelays`, the per-turn consumer and the relay loop with
      the terminal precedence of design D9.
- [ ] 5.3 Add `src/chat_engine/runner/metering.py`: `TurnCeilings`, the ceiling check and
      the context-categories fill (design D11).
- [ ] 5.4 Add `src/chat_engine/runner/local.py` and `runner/__init__.py`: `TurnRequest`,
      `TurnStartRefused` and `LocalTurnRunner` with `run`, `attach` and `has_turn` per
      design D9.
- [ ] 5.5 Add `tests/unit/conftest.py` with the fake CLI and its test-only driver (design
      D13).
- [ ] 5.6 Add `tests/unit/test_runner_relay.py`: the turn files, `turn.json` read and write,
      and `turn_ended`.
<!-- opsx:tdd:5.6:begin -->
  - **Input**: uv run pytest tests/unit/test_runner_relay.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: reset_turn_dir(workspace, b'msg') with an old turn dir present → a fresh dir holding .gitignore '*', message.txt b'msg' and tmp/, with the old files gone
    - TC2: write_turn_state then read_turn_state → an equal TurnState; a missing file, bad JSON, no pgid, an unknown key, or an unknown stopping value → None
    - TC3: turn_ended with an exit file → True; no exit file and a dead pgid → True; no exit file and a live group → False
<!-- opsx:tdd:5.6:end -->
- [ ] 5.7 Add `tests/unit/test_runner_local.py`: a full turn, refusals, timeout, abort,
      SIGKILL after grace, `session_not_found`, the surface check, shutdown and re-attach,
      attachments and the child env.
<!-- opsx:tdd:5.7:begin -->
  - **Input**: uv run pytest tests/unit/test_runner_local.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: run() with the fake CLI printing meta, text, tool, tool_result and result lines then exit 0 → those events in order, ending with exactly one DoneEvent; on_ended gets (0, 'succeeded')
    - TC2: a driver whose argv raises HarnessRefusal('x_code', 'msg') → one ErrorEvent(code 'x_code') and no turn dir; spawn raising OSError → one ErrorEvent exit
    - TC3: on_started raising TurnStartRefused('not_recorded', 'msg') → the group is killed and one ErrorEvent(code 'not_recorded'); on_started raising another error → ErrorEvent exit
    - TC4: a fake CLI that sleeps past timeout_s → ErrorEvent timeout, and the group is gone; one that ignores SIGTERM → SIGKILL after kill_grace_s and ErrorEvent timeout
    - TC5: setting abort during the turn → ErrorEvent aborted; closing the generator early → the group is stopped and waited for
    - TC6: a fake CLI exiting 1 with stderr text and no result → ErrorEvent exit naming the driver label, the code and the stderr tail; stderr with the driver's session-missing text → ErrorEvent session_not_found
    - TC7: a request with surface=SurfaceCheck(code, error) and an init line the check refuses → no events after it and ErrorEvent(code); model output before the init line → the same error code with 'model output came before the init event'
    - TC8: relays.request_shutdown() mid-turn → the generator ends with no terminal and the child keeps running; then attach(workspace, after=n) → the events past n and one terminal
    - TC9: run() with two valid attachments → files at <attachment_dir>/<set>/<1|2>.<ext> and the driver's stdin names them; an attachment that fails check_attachments → AttachmentRefused before any spawn
    - TC10: child env with strip_env_prefixes=('APP__',), secrets and harness_env → no APP__ key, the secret present, a harness_env value overriding the driver's rule, TMPDIR and CLAUDE_CODE_TMPDIR equal to the turn's tmp dir
<!-- opsx:tdd:5.7:end -->
- [ ] 5.8 Add `tests/unit/test_runner_metering.py`: the ceiling stop and the context fill.
<!-- opsx:tdd:5.8:begin -->
  - **Input**: uv run pytest tests/unit/test_runner_metering.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: the ceiling check with ceilings model_calls=2 and a boundary at finished_calls 1 then 2 → None, then CeilingStop('model_calls', 2, ctx); context_tokens=1000 and a boundary with 1000 → CeilingStop('context_tokens'); a parser without call_boundary → None
    - TC2: a run() whose fake CLI reaches the model_calls ceiling → the group is stopped and one DoneEvent with ceiling set and the parser's turn_usage
    - TC3: the context fill with request.context_categories True and a DoneEvent with usage → usage.context_categories equals the driver's answer; with False, no usage, or a driver answering None → the event unchanged or categories None
<!-- opsx:tdd:5.8:end -->

## 6. Import boundary, CI and docs

<!-- opsx:phase-summary:6:begin -->
**Goal**: Prove the new packages import without FastAPI or Conductor, and document the API (D14, D15).
**Input**: Phases 1-5.
**Output**: Extended import-boundary test, CI step and README section; all checks green.
**Validation**: uv run ruff check . && uv run mypy src && uv run pytest tests/unit exit 0, and at most 40 changed files
<!-- opsx:phase-summary:6:end -->


- [ ] 6.1 Extend `tests/unit/test_import_boundary.py` per design D14: the new modules import
      with the HTTP packages blocked, and no module under `src/chat_engine/` imports
      `conductor`.
<!-- opsx:tdd:6.1:begin -->
  - **Input**: uv run pytest tests/unit/test_import_boundary.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: chat_engine.harnesses, chat_engine.runner and the claude_code, claude_stream, agy and probers modules import in a subprocess with fastapi, starlette and python_multipart blocked → exit 0
    - TC2: an AST walk of every .py file under src/chat_engine/ → no Import or ImportFrom whose top-level module is conductor
<!-- opsx:tdd:6.1:end -->
- [ ] 6.2 Extend the CI step "Verify core imports without FastAPI" in
      `.github/workflows/ci.yml` with `chat_engine.harnesses`, `chat_engine.runner` and the
      four driver modules (design D14).
<!-- opsx:tdd:6.2:begin -->
  - **Input**: uv run --no-extra fastapi --no-dev python -c "import chat_engine.harnesses, chat_engine.runner, chat_engine.harnesses.claude_code, chat_engine.harnesses.claude_stream, chat_engine.harnesses.agy, chat_engine.harnesses.probers"
  - **Expected Output**: Exit 0 with no ImportError
  - **Validation**: The CI job's step passes on the PR
<!-- opsx:tdd:6.2:end -->
- [ ] 6.3 Update `README.md`: a "Layer 2 API" section naming the public types, the neutral
      `ChatTurnSpec` fields, the enricher, `LocalTurnRunner`, and the POSIX-only note
      (design R4). Keep "not yet released".
<!-- opsx:tdd:6.3:begin -->
  - **Input**: grep -n 'Layer 2 API' README.md
  - **Expected Output**: One heading line printed
  - **Validation**: The section names ChatTurnSpec, ToolEventEnricher, LocalTurnRunner and the POSIX-only note
<!-- opsx:tdd:6.3:end -->
- [ ] 6.4 Run the AGENTS.md checks (`ruff check`, `ruff format --check`, `mypy src`,
      `pytest tests/unit`) and the CI import step, and state in the PR the count of changed
      files (at most 40, design D15).
<!-- opsx:tdd:6.4:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit && git diff --name-only origin/main -- . ':!openspec' | wc -l
  - **Expected Output**: Each command exits 0; the file count is at most 40
  - **Validation**: All four checks green; count quoted in the PR body
  - **Note**: Do not merge the release-please PR (design R5).
<!-- opsx:tdd:6.4:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-09
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 13 task(s)
- 52 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
