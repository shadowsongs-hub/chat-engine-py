# Tasks: extract-chat-turn-service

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `feat/extract-chat-turn-service` | Code changes — Layer 3 service, routes, conformance job, README, 0.1.0 footer |
| `agentic-conductor` | `~/canonical/agentic-conductor` | `main` | Not involved — read-only source of the copied code at c3866bf85; its migration is HARN-3467 |
<!-- opsx:repos-table:end -->


Part 3 of 3 of HARN-3470. Source files are read from `agentic-conductor` `origin/main` @
`c3866bf85` (design Context); nothing is written there. Do not merge the release-please PR
(design D12; the ops ticket does it).

## 1. Turn log, turn registry and stored messages

<!-- opsx:phase-summary:1:begin -->
**Goal**: Give the package the turn log, the turn registry and the stored messages (D1, D6).
**Input**: chat-engine-py origin/main 7eeef0d; turns.py and server/chat.py at agentic-conductor c3866bf85.
**Output**: src/chat_engine/service/{turn_log,turns,messages}.py and their tests.
**Validation**: uv run pytest tests/unit/test_service_turns.py tests/unit/test_service_messages.py -q exits 0
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 Add `src/chat_engine/service/turn_log.py` (`TurnLog`) and
      `src/chat_engine/service/turns.py` (`ChatTurns`, `TurnRecord`, `TurnFailure`,
      `ChatConflict`, `TurnStateName`, `TERMINAL_STATES`, `RETAINED_TURNS_PER_CHAT`,
      `FORGET_CHAT_AFTER_S`), copied from `chat/turns.py` without `TurnStream`,
      `reattach_turn`, `harness_keywords` and the hostd constants (design D1). `utcnow`
      becomes `datetime.now(UTC)`.
- [x] 1.2 Add `tests/unit/test_service_turns.py`, porting the behaviours of Conductor's
      `tests/unit/test_chat_turns.py`.
<!-- opsx:tdd:1.2:begin -->
  - **Input**: uv run pytest tests/unit/test_service_turns.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: TurnLog with two followers started before and after three appends, then end() → both read the same three lines in order and stop
    - TC2: ChatTurns.create twice on one lane for two chats with queue=True → first running, second queued at position 1; finish(first, 'done') → returns the second, now running
    - TC3: create on a chat with an open turn → ChatConflict turn_in_progress; create on a held lane with queue=False → ChatConflict turn_in_progress
    - TC4: request_stop before attach_stop → True; a later attach_stop(cb) calls cb at once
    - TC5: retry_source on the latest failed turn → that record; on a done turn or an older turn → ChatConflict turn_not_retryable
    - TC6: set_action then decide with the pending id → state running, pending cleared; a wrong id → ChatConflict action_not_pending
    - TC7: end_queued on a queued turn → state stopped and the registered on_queued_stopped hook receives it; request_stop_lane ends the running and the queued turns
    - TC8: 21 ended turns on one chat → 20 kept; a chat whose last turn ended more than FORGET_CHAT_AFTER_S ago (fixed clock) → forgotten on the next create
<!-- opsx:tdd:1.2:end -->
- [x] 1.3 Add `src/chat_engine/service/messages.py`: `TurnMessages` and
      `turn_usage_from_event`, copied from `server/chat.py` lines 529-735, with the generic
      tool and tool_result key copy and the `clock` keyword (design D6).
- [x] 1.4 Add `tests/unit/test_service_messages.py`.
<!-- opsx:tdd:1.4:begin -->
  - **Input**: uv run pytest tests/unit/test_service_messages.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: events text 'a', text 'b', tool, tool_result, text 'c', done → messages() is a user row and an assistant row with parts [text 'ab', tool, text 'c']; a tool with no result has isError True
    - TC2: a tool_result event with extra keys ideaId and resultFields and resultChars → the tool part carries all three; a tool event with card, input, path and an extra key → the part carries them
    - TC3: an error event, and a done with isError and empty result → a separate text part with the message, and 'The run ended with an error.'
    - TC4: compact events with trigger manual, idle, auto and 'other' → three compact parts; 'other' stores nothing
    - TC5: attachments given → the user row has an attachments list; none given → no attachments key
    - TC6: turn_usage_from_event with a full usage block → TurnUsage with every field; a bool or negative count → 0; no usage → None; contextWindow 0 → None
<!-- opsx:tdd:1.4:end -->

## 2. Chat service, runner protocol and compact

<!-- opsx:phase-summary:2:begin -->
**Goal**: Port the turn lifecycle onto a neutral async runner protocol, with queue and compact (D2-D5, D8, D9).
**Input**: Phase 1; chat/backend.py, chat/queue.py, chat/idle_compact.py and chat/session.py (compact, idle) at c3866bf85.
**Output**: src/chat_engine/service/{chat_service,queue,compact}.py and their tests.
**Validation**: uv run pytest tests/unit/test_chat_service.py tests/unit/test_service_queue.py tests/unit/test_service_compact.py -q exits 0
<!-- opsx:phase-summary:2:end -->


- [x] 2.1 Add `src/chat_engine/service/queue.py`: `QueuedMessage`, `join_queued`,
      `ChatQueue`, `newest_pick`, and `InMemoryChatQueue` (design D8).
- [x] 2.2 Add `src/chat_engine/service/chat_service.py`: `TurnOpenError`,
      `TurnStreamLost`, `TurnSource`, `TurnRunner` (D2), `PreparedTurn` (D3),
      `ChatBackend`, `EndedTurn`, `TurnRefused`, `COMPACT_TEXT`, `STOPPED_MESSAGE`,
      `LOST_MESSAGE`, `OPEN_FAILED_MESSAGE` (D4, D5), `turn_state`, `attachment_refs`, and
      `ChatService` with the D5 constructor, `compact()`, `held()` and the idle `track` call.
      Copy `backend.py`'s `ChatService` logic; remove owner approvals, hostd, roles and
      `with_definition`. Move the idle trigger rewrite into the relay (D9).
- [x] 2.3 Add `src/chat_engine/service/compact.py`: `IdleChat`, `is_due`, `IdleStore`,
      `InMemoryIdleStore`, `harness_profile`, `IdleCompactor` with `track`, `load` and
      `poll_once` (design D9).
- [x] 2.4 Add `tests/unit/test_service_queue.py`.
<!-- opsx:tdd:2.4:begin -->
  - **Input**: uv run pytest tests/unit/test_service_queue.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: InMemoryChatQueue add 'a', 'b' then pending → [a, b] with rising seq; edit(b) → new text; edit of an unknown id → None; remove → True then False
    - TC2: take → both messages and an empty queue; add 'c'; restore([a, b]) → pending is [a, b, c] with a and b keeping their ids
    - TC3: newest_pick over messages with a harness switch in the middle → model and effort only from messages at or after the newest harness pick
<!-- opsx:tdd:2.4:end -->
- [x] 2.5 Add `tests/unit/test_chat_service.py`, porting the behaviours of Conductor's
      `tests/unit/test_chat_backend.py` with a fake async `TurnRunner` and an in-memory
      backend.
<!-- opsx:tdd:2.5:begin -->
  - **Input**: uv run pytest tests/unit/test_chat_service.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: send on a free lane with a runner yielding meta, text, done → the log holds those lines and ends; turn_ended is called once with state done, session id and usage, before the done line is in the log
    - TC2: a first open whose first non-meta event is error session_not_found on a request with session_id and fresh_retry → session_lost called, the fresh request opened, and the turn ends done
    - TC3: the runner's open raising TurnOpenError('x', 'msg') → the turn fails with code x and turn_ended gets opened False; TurnOpenError('turn_in_progress') → no turn_ended call
    - TC4: a source whose next() raises TurnStreamLost mid-turn and attach returning a new source → the turn continues and ends done; attach returning None → error line with lost_code 'interrupted' and state failed; lost_code='hostd_lost' → that code
    - TC5: stop_turn on a running turn → the source is closed and the turn ends stopped; with reattach_on_stop False → an aborted line with stopped_message
    - TC6: an action event then decide(chat, turn, action id, 'apply') → state awaiting_action then running, and the source received ('id', 'apply'); a wrong action id → ChatConflict action_not_pending
    - TC7: retry of a failed latest turn → a new turn with the same message and attachments; prepare_turn raising TurnRefused('not_resolved') → the turn fails with that code and an error line
    - TC8: with InMemoryChatQueue, submit while the chat's turn runs → a QueuedMessage; when the turn ends done → one flush turn whose message is the joined texts; a stopped turn does not flush
    - TC9: compact(scope, chat, trigger='idle') → prepare_turn gets compact='idle'; a compact event from the runner is logged with trigger idle; compact on a chat with an open turn → ChatConflict turn_in_progress
    - TC10: turn_fence returning a TurnRefused → no runner open, the turn fails with that code, and held() is True
<!-- opsx:tdd:2.5:end -->
- [x] 2.6 Add `tests/unit/test_service_compact.py`, porting the behaviours of Conductor's
      `tests/unit/test_chat_idle_compact.py`.
<!-- opsx:tdd:2.6:begin -->
  - **Input**: uv run pytest tests/unit/test_service_compact.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: is_due with context below min_context_tokens → False; ended_at inside the last margin_seconds of the TTL → True; before the margin or after expiry → False
    - TC2: track of an opened turn with usage.context_tokens on claude-code → the chat is recorded in memory and in InMemoryIdleStore; on a harness with no cache profile, or a turn with no usage → nothing recorded; a compact turn → the chat dropped from both
    - TC3: poll_once with one due chat → service.compact called with trigger idle and the chat forgotten; a due chat whose lane runs a turn → skipped; service.held() True → no compact
    - TC4: poll_once where compact raises TurnRefused, ChatConflict or TurnOpenError → logged, returns 0, no exception
    - TC5: load with a stored row still due and one expired → the due row kept, the expired one removed in one drop_many call
<!-- opsx:tdd:2.6:end -->

## 3. Contract and queue routes

<!-- opsx:phase-summary:3:begin -->
**Goal**: Serve the eight contract routes and the three queue routes from the service (D7, D8).
**Input**: Phase 2; backend.py mount_contract_routes / mount_chat_turns and queue.py mount_queue_routes at c3866bf85.
**Output**: src/chat_engine/fastapi/{routes,queue_routes}.py, fastapi/__init__.py re-exports, and their tests.
**Validation**: uv run pytest tests/unit/test_fastapi_routes.py tests/unit/test_fastapi_queue_routes.py -q exits 0
<!-- opsx:phase-summary:3:end -->


- [x] 3.1 Add `src/chat_engine/fastapi/routes.py` (`mount_contract_routes`,
      `mount_chat_turns` with `code_map`), `src/chat_engine/fastapi/queue_routes.py`
      (`mount_queue_routes`, `EditQueuedMessageRequest`, queue required), and re-export the
      three mount functions from `src/chat_engine/fastapi/__init__.py` (design D7, D8).
- [x] 3.2 Add `tests/unit/test_fastapi_routes.py` and `tests/unit/test_fastapi_queue_routes.py`
      with `httpx.AsyncClient` over `ASGITransport` (design D13).
<!-- opsx:tdd:3.2:begin -->
  - **Input**: uv run pytest tests/unit/test_fastapi_routes.py tests/unit/test_fastapi_queue_routes.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: POST {base}/chats with no body → 201 {chatId, turn: null}; with {message: 'conformance:reply'} → 201 with a TurnState; GET the chat → latestTurn set
    - TC2: POST turns with a non-JSON body, an unknown field, an empty message, or messageId not a string → 400 invalid_request in the contract error body; an unknown chat → 404 not_found
    - TC3: GET .../stream of a reply turn → NDJSON lines projected per contract (meta has no sessionId), ending with done
    - TC4: a turn ended with ErrorEvent code 'hostd_lost' and mount_chat_turns(code_map={'hostd_lost': 'interrupted'}) → the stream's error line has code interrupted; without code_map → no code key
    - TC5: POST .../actions/{id} with decision 'maybe' → 400; with 'apply' on a turn with no such pending action → 409 action_not_pending
    - TC6: mount_chat_turns with a base_path holding zero or two path parameters → ValueError
    - TC7: queue routes over InMemoryChatQueue: GET → queued_messages list; PATCH with a blank text → 422; PATCH or DELETE of an unknown id → 404 queued_message_not_found; DELETE of a queued id → 204
<!-- opsx:tdd:3.2:end -->

## 4. Conformance mode and the chat-conformance job

<!-- opsx:phase-summary:4:begin -->
**Goal**: Ship the scripted conformance runner and run the published chat-conformance bin in CI (D10, D11).
**Input**: Phase 3; tests/integration/chat_conformance and ci.yml job chat-conformance at c3866bf85; NPM_TOKEN secret on this repo.
**Output**: service/conformance.py, tests/conformance/, conformance/ npm manifest and lockfile, the CI job, uvicorn in the dev group.
**Validation**: uv run pytest tests/unit/test_service_conformance.py -q exits 0; the CI job chat-conformance is green on the PR
<!-- opsx:phase-summary:4:end -->


- [x] 4.1 Add `src/chat_engine/service/conformance.py`: `ConformanceRunner(fallback=None)`,
      `ConformanceSource`, `ConformanceBackend` and the five scenarios on the async protocol
      (design D10). No env var, flag or setting enables it.
- [x] 4.2 Add `tests/unit/test_service_conformance.py`.
<!-- opsx:tdd:4.2:begin -->
  - **Input**: uv run pytest tests/unit/test_service_conformance.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: ConformanceRunner.open with message conformance:reply, tool and fail → the scenario's events in order (reply ends done, tool has tool and tool_result id conf-tool-1, fail ends error exit)
    - TC2: conformance:action → an action event, then next() waits; decide('conf-action-1', 'apply') → text and done 'Conformance edit applied.'; 'deny' → done 'Conformance edit denied.'; close() while waiting → next() returns None
    - TC3: conformance:slow then close() after the first tick → next() returns None within one tick
    - TC4: an unknown message with no fallback → the reply scenario; with a fallback runner → the fallback's open is called with the request
<!-- opsx:tdd:4.2:end -->
- [x] 4.3 Add `conformance/package.json` (private, `@shadowsongs-hub/chat-contract`
      `0.18.0`), `conformance/.npmrc` (scope to GitHub Packages, `${NPM_TOKEN}`), and
      `conformance/package-lock.json` from `npm install` in `conformance/`. Add
      `conformance/node_modules/` to `.gitignore` (design D11).
<!-- opsx:tdd:4.3:begin -->
  - **Input**: cd conformance && NPM_TOKEN=<token> npm ci && ./node_modules/.bin/chat-conformance --help
  - **Expected Output**: npm ci exits 0 and the bin prints its usage
  - **Validation**: The lockfile resolves @shadowsongs-hub/chat-contract 0.18.0 from npm.pkg.github.com; node_modules is not tracked
<!-- opsx:tdd:4.3:end -->
- [x] 4.4 Add `tests/conformance/__init__.py`, `tests/conformance/app.py` (`create_app()`)
      and `tests/conformance/test_chat_conformance.py` (serve with uvicorn on a free
      loopback port, run the bin with `--url` and `--attachments`, assert the schema line,
      the check names, `restart` SKIP and every other check PASS; skip without the bin, fail
      when `CHAT_ENGINE_CI` is set). Add `uvicorn>=0.30` to the `dev` group in
      `pyproject.toml` (design D11). If the bin's check list differs from the 15 copied
      names, copy the bin's list (design R2).
- [x] 4.5 Add the `chat-conformance` job to `.github/workflows/ci.yml` per design D11.
<!-- opsx:tdd:4.5:begin -->
  - **Input**: push the PR branch
  - **Expected Output**: job chat-conformance runs npm ci with NPM_TOKEN and uv run pytest tests/conformance; the pytest output shows the bin's PASS lines
  - **Validation**: The job is green on the PR; quote its PASS/SKIP lines in the PR body
<!-- opsx:tdd:4.5:end -->

## 5. Import boundary, docs and release

<!-- opsx:phase-summary:5:begin -->
**Goal**: Prove the service imports without FastAPI or Conductor, document the API, and mark the 0.1.0 release (D12, D14, D15).
**Input**: Phases 1-4.
**Output**: Extended import-boundary test and CI step, README Layer 3 section, the Release-As footer.
**Validation**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit exit 0, and at most 40 changed files
<!-- opsx:phase-summary:5:end -->


- [x] 5.1 Extend `tests/unit/test_import_boundary.py` and the CI step "Verify core imports
      without FastAPI" with `chat_engine.service` and its seven submodules (design D14).
<!-- opsx:tdd:5.1:begin -->
  - **Input**: uv run pytest tests/unit/test_import_boundary.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures; the CI step passes on the PR
  - **Test Cases (behaviours to cover):**
    - TC1: chat_engine.service and service.turn_log, turns, messages, chat_service, queue, compact, conformance import in a subprocess with fastapi, starlette and python_multipart blocked → exit 0
    - TC2: an AST walk of every .py file under src/chat_engine/service/ → no Import or ImportFrom whose top-level module is fastapi or starlette
<!-- opsx:tdd:5.1:end -->
- [x] 5.2 Update `README.md`: a "Layer 3 API" section naming `ChatService`, `ChatBackend`,
      `PreparedTurn`, the `TurnRunner` protocol, `mount_chat_turns`, `mount_queue_routes`,
      `IdleCompactor`, the conformance runner (off unless passed), and the `LocalTurnRunner`
      adapter shape (design R4). Replace "not yet released" with the 0.1.0 install line and
      an index URL placeholder, no host (design D12).
<!-- opsx:tdd:5.2:begin -->
  - **Input**: grep -n 'Layer 3 API' README.md && ! grep -n 'not yet released' README.md
  - **Expected Output**: One heading line printed; no 'not yet released' line
  - **Validation**: The section names ChatService, mount_chat_turns and ConformanceRunner; no IP address or hostname in README.md
<!-- opsx:tdd:5.2:end -->
- [x] 5.3 Run the AGENTS.md checks and the CI import step; state in the PR the count of
      changed files (at most 40, design D15). The PR's `feat(service,fastapi): ...` commit
      body ends with the footer `Release-As: 0.1.0`, and the merge commit message repeats it
      (design D12). Do not merge the release-please PR.
<!-- opsx:tdd:5.3:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit && git diff --name-only origin/main -- . ':!openspec' | wc -l && git log origin/main.. --format=%B | grep -c '^Release-As: 0.1.0$'
  - **Expected Output**: Each check exits 0; the file count is at most 40; the footer count is at least 1
  - **Validation**: All checks green; file count and footer quoted in the PR body
<!-- opsx:tdd:5.3:end -->

## 6. Ops hand-back

- [ ] 6.1 [OPS] Verify the declared release ops ticket's steps (design Migration Plan: release
      PR #2 shows 0.1.0, merge it, `release.yml` publishes `chat_engine_py-0.1.0` to the
      `PYPI_SERVER_URL` index) still match what was built and merged, then take exactly one
      of: leave it as filed; correct the steps in place; or close it with a reason if
      implementation made it unnecessary.

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-09
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 12 task(s)
- 45 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 1 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
