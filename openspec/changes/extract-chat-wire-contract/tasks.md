# Tasks: extract-chat-wire-contract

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
| `chat-engine-py` | `~/canonical/chat-engine-py` | `feat/extract-chat-wire-contract` | Code changes — Layer 1 modules, tests, CI import step, README |
| `agentic-conductor` | `~/canonical/agentic-conductor` | `main` | Not involved — read-only source of the copied code; its migration is HARN-3467 |
| `ui` | `(GitHub shadowsongs-hub/ui)` | `chat-contract-v0.18.0` | Not involved — source of chat-turn.openapi.json (contract 1.7.0), read only |
<!-- opsx:repos-table:end -->


Part 1 of 3 of HARN-3470. Source files are read from `shadowsongs-hub/agentic-conductor`
`origin/main` (design Context); nothing is written there.

## 1. Wire events and the enricher hook

<!-- opsx:phase-summary:1:begin -->
**Goal**: Give the package the canonical wire events and the app hook for tool events (D2, D3, D4).
**Input**: Bootstrap package with only __version__; conductor/chat/events.py at agentic-conductor origin/main.
**Output**: src/chat_engine/events.py and its unit tests.
**Validation**: uv run pytest tests/unit/test_events.py -q exits 0
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 Add `src/chat_engine/events.py`: copy the event types, `TurnUsage`,
      `ContextCategories`, `CeilingStop`, `ChatEvent` and `LineSplitter` from
      `conductor/chat/events.py`, with `ChatErrorCode` and `ErrorEvent.code` per design D3.
- [x] 1.2 Add the enricher hook to `src/chat_engine/events.py` per design D4:
      `ToolEnrichment`, `ToolEventEnricher`, `NO_ENRICHMENT`, the `extra` field on
      `ToolEvent` and `ToolResultEvent`, the removal of `idea_id` and `result_fields`, and
      the core-key collision check.
- [x] 1.3 Add `tests/unit/test_events.py`: port the behaviours of agentic-conductor's
      `tests/unit/test_chat_events.py`, and cover the D3 code check and the D4 `extra`
      merge and collision rules.
<!-- opsx:tdd:1.3:begin -->
  - **Input**: uv run pytest tests/unit/test_events.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures; the module imports only the standard library
  - **Test Cases (behaviours to cover):**
    - TC1: to_dict()/to_json_line() of each of the ten event types, with optional fields set and unset (parametrize) → camelCase keys equal to conductor.chat.events today; None fields omitted; one line ending in \n with ensure_ascii False
    - TC2: ErrorEvent(code=...) for 'timeout', 'hostd_lost' and None → accepted; code 'Bad-Code' or '' → ValueError (D3)
    - TC3: ToolEvent(extra={'ideaHint': 1}) and ToolResultEvent(extra={'ideaId': 'x', 'resultFields': {...}}) → to_dict() holds the core keys then the extra keys
    - TC4: ToolEvent(extra={'name': 'x'}) or ToolResultEvent(extra={'isError': False}) → ValueError at construction (core-key collision, D4)
    - TC5: NO_ENRICHMENT.enrich_tool('Read', {}) and enrich_result(None, None, {}, False) → None
    - TC6: LineSplitter.push() with a chunk that ends mid-line and one that splits a UTF-8 character, then end() → whole lines in order, the character intact, empty lines dropped
<!-- opsx:tdd:1.3:end -->

## 2. Contract projection and attachment rules

<!-- opsx:phase-summary:2:begin -->
**Goal**: Project events to contract 1.7.0 and hold the attachment rules with no FastAPI (D5, D6).
**Input**: Phase 1 events.
**Output**: src/chat_engine/contract.py, src/chat_engine/attachments.py and their unit tests.
**Validation**: uv run pytest tests/unit/test_contract.py tests/unit/test_attachments.py -q exits 0
<!-- opsx:phase-summary:2:end -->


- [x] 2.1 Add `src/chat_engine/contract.py` per design D5 and D6: `project()` with the
      `code_map` argument, `error_body()` and `CONTRACT_ERROR_CODES`. No FastAPI import.
- [x] 2.2 Add `src/chat_engine/attachments.py` per design D6: the limits, `ChatAttachment`,
      `AttachmentRefused`, `attachment_matches_type()` and `check_attachments()`. No
      FastAPI or `python_multipart` import.
- [x] 2.3 Add `tests/unit/test_contract.py` and `tests/unit/test_attachments.py`: port the
      behaviours of agentic-conductor's `test_chat_contract.py` and the non-HTTP parts of
      `test_chat_attachments.py`, adapted to D5 and D6.
<!-- opsx:tdd:2.3:begin -->
  - **Input**: uv run pytest tests/unit/test_contract.py tests/unit/test_attachments.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: project() of each event type's full product dict (parametrize) → only the keys contract 1.7.0 allows: meta drops sessionId; tool_result drops resultChars and extra keys; done drops usage and ceiling
    - TC2: project() of a tool event with input {...} and card {'k': 'v'} → both kept; card with a non-string value or input not a dict → that key dropped (D5)
    - TC3: project() of a done event with commitSha 'abc' → kept; commitSha 5 → dropped
    - TC4: project() of an error with code 'timeout' → kept; code 'hostd_lost' with no map → code dropped; with code_map {'hostd_lost': 'interrupted'} → 'interrupted' (D3)
    - TC5: project() of {'type': 'unknown'} and of a compact event with trigger 'bogus' → None
    - TC6: error_body('m', 'invalid_request') → {'error': 'm', 'code': 'invalid_request'}
    - TC7: attachment_matches_type() for each media type with true magic bytes, and with wrong bytes (webp with RIFF but no WEBP) → True / False
    - TC8: check_attachments() with 4 valid images → passes; with 5, with an unknown type, with a file of MAX_ATTACHMENT_BYTES + 1, with mismatched magic bytes, with an empty name → AttachmentRefused with code 'invalid_request' and a reason naming the rule
<!-- opsx:tdd:2.3:end -->

## 3. Optional FastAPI layer

<!-- opsx:phase-summary:3:begin -->
**Goal**: Keep the HTTP helpers behind the [fastapi] extra (D6).
**Input**: Phase 2 rules.
**Output**: src/chat_engine/fastapi/ with error_response, read_multipart, read_send_body, and tests.
**Validation**: uv run pytest tests/unit/test_fastapi_attachments.py -q exits 0
<!-- opsx:phase-summary:3:end -->


- [x] 3.1 Add `src/chat_engine/fastapi/__init__.py` and
      `src/chat_engine/fastapi/attachments.py` per design D6: `error_response()`,
      `read_multipart()` and `read_send_body()`. The multipart collector applies the core
      rules from `chat_engine.attachments`.
- [x] 3.2 Add `tests/unit/test_fastapi_attachments.py`: port the HTTP parts of
      agentic-conductor's `test_chat_attachments.py`, driven through a FastAPI test app.
<!-- opsx:tdd:3.2:begin -->
  - **Input**: uv run pytest tests/unit/test_fastapi_attachments.py -q
  - **Expected Output**: All tests pass, exit 0
  - **Validation**: Zero failures
  - **Test Cases (behaviours to cover):**
    - TC1: POST JSON body to a test route using read_send_body(request, Model) → model parsed, no attachments; malformed JSON → 422 json_invalid
    - TC2: POST multipart with a message field and 2 PNG attachments → model parsed, 2 ChatAttachment in send order with base file names
    - TC3: multipart with no boundary, a part with no name, a file part not named 'attachments', an 'attachments' part with no filename, a 5th file, a file over the size limit, a text field over MAX_TEXT_FIELD_BYTES, a bad magic number → AttachmentRefused with the source's reason
    - TC4: multipart with a non-text model field sent as JSON text, and with allowed_fields set → the field parsed as JSON; fields outside allowed_fields dropped
    - TC5: error_response(400, 'invalid_request', 'm') → JSONResponse status 400, body {'error': 'm', 'code': 'invalid_request'}
<!-- opsx:tdd:3.2:end -->

## 4. Import boundary, CI and docs

<!-- opsx:phase-summary:4:begin -->
**Goal**: Prove the core imports without FastAPI and document the Layer 1 API (D7).
**Input**: Phases 1 to 3.
**Output**: Import-boundary test, extended CI import step, README section.
**Validation**: Full ruff, mypy and pytest run exits 0; the no-FastAPI import command exits 0
<!-- opsx:phase-summary:4:end -->


- [x] 4.1 Add `tests/unit/test_import_boundary.py` per design D7: a subprocess that blocks
      `fastapi` and `python_multipart` imports, then imports `chat_engine.events`,
      `chat_engine.contract` and `chat_engine.attachments`.
<!-- opsx:tdd:4.1:begin -->
  - **Input**: uv run pytest tests/unit/test_import_boundary.py -q
  - **Expected Output**: Test passes, exit 0
  - **Validation**: The subprocess exits 0 with fastapi and python_multipart blocked
  - **Test Cases (behaviours to cover):**
    - TC1: subprocess with a meta-path finder that raises ImportError for fastapi, starlette and python_multipart, importing chat_engine, chat_engine.events, chat_engine.contract, chat_engine.attachments → exit 0
    - TC2: the same subprocess importing chat_engine.fastapi → non-zero exit with ImportError (proves the blocker works)
<!-- opsx:tdd:4.1:end -->
- [x] 4.2 Extend the "Verify core imports without FastAPI" step in `.github/workflows/ci.yml`
      to import `chat_engine.events`, `chat_engine.contract` and `chat_engine.attachments`.
<!-- opsx:tdd:4.2:begin -->
  - **Input**: uv run --no-extra fastapi --no-dev python -c "import chat_engine, chat_engine.events, chat_engine.contract, chat_engine.attachments"
  - **Expected Output**: Exit 0, no ImportError
  - **Validation**: The CI check job passes on the PR
<!-- opsx:tdd:4.2:end -->
- [x] 4.3 Add a "Layer 1 API" section to `README.md` naming the public names of the four
      modules and the enricher hook. Mark Layers 2 and 3 as not yet released.
- [x] 4.4 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`,
      `uv run pytest tests/unit`, and the no-FastAPI import command from `ci.yml`. Run
      `git grep -nE "conductor|sqlalchemy|192\.168\.|\.local\b" -- src tests` and confirm no
      hit names a Conductor import, an ORM or an internal host.
<!-- opsx:tdd:4.4:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
  - **Expected Output**: Every command exits 0
  - **Validation**: Zero lint, format, type or test failures; the git grep shows no conductor import, ORM or internal host
<!-- opsx:tdd:4.4:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-09
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 6 task(s)
- 21 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
