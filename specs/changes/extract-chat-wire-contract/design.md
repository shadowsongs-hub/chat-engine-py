## Context

HARN-3470 asks for Layers 1 to 3 of the chat backend in `chat-engine-py`, then the 0.1.0
release. The scope is in the accepted intake item HARN-3465 (the original ask, now handed
off to HARN-3470). This change is **part 1 of 3** (see D1).

Facts, verified on `shadowsongs-hub/agentic-conductor` `origin/main` @ `061904b2`:

- `src/conductor/chat/events.py` (301 lines) holds the wire events and `LineSplitter`. It
  imports only the standard library. `ToolEvent` has `card` (set for `ready_to_file`) and
  `input` (set for `note_topics`). `ToolResultEvent` has `idea_id`, `result_fields` and
  `result_chars`. `ChatErrorCode` has 7 values, 2 of them Conductor-only
  (`chat_process_unrecorded`, `harness_guards_missing`).
- `src/conductor/chat/contract.py` (96 lines) holds `project()`, `error_body()` and
  `error_response()`. It imports `fastapi.responses.JSONResponse` at module level. Its
  `_CODE_MAP` maps the Conductor code `hostd_lost` to `interrupted`.
- `src/conductor/chat/attachments.py` (270 lines) holds the limits, the magic-byte check,
  the multipart collector, `read_multipart()` and `read_send_body()`. It imports `fastapi`
  and `python_multipart` at module level.
- The hardcoded tool-card extractors live outside Layer 1: `capture_card`
  (`chatengine/capture_turn.py:240`), `copy_card` and `topics_input`
  (`chatengine/owner_turn.py:106,123`), `RESULT_FIELD_TOOLS` and `file_idea_result_id`
  (`chatengine/chat.py:218,577`). The stream parsers (Layer 2) call them.

Facts on the contract, verified from `shadowsongs-hub/ui` tags `chat-contract-v0.17.0` and
`chat-contract-v0.18.0` (`packages/chat-contract/chat-turn.openapi.json`, byte-identical):

- `info.version` is `1.7.0`. The ticket's "chat-contract 1.7.0" is this schema version; the
  npm package versions that carry it are 0.17.0 and 0.18.0. `agentic-conductor` pins npm
  0.17.0 (`frontend/package.json`).
- `ChatErrorCode` is `timeout | aborted | session_not_found | exit | interrupted`.
- `ToolEvent` allows `type, id, name, path, input (object), card (object of strings)`, with
  `additionalProperties: false`. `ToolResultEvent` allows `type, id, isError` only.
  `DoneEvent` allows `type, sessionId, result, isError, commitSha`. `MetaEvent` allows
  `type, model`. `ErrorResponse` is `{error, code}` with code `^[a-z][a-z0-9_]*$`.

Repo facts, `shadowsongs-hub/chat-engine-py` `origin/main` @ `b22e365`: the package holds
only `__version__`. `pyproject.toml` puts `fastapi` and `python-multipart` in the
`[fastapi]` extra. CI already runs `uv run --no-extra fastapi --no-dev python -c "import
chat_engine"`. `release-please-config.json` sets `bump-minor-pre-major` and
`bump-patch-for-minor-pre-major`, so a `feat:` commit at 0.0.1 bumps to 0.0.2, not 0.1.0.

## Goals / Non-Goals

**Goals:**
- `chat_engine.events`, `chat_engine.contract` and `chat_engine.attachments` import with no
  FastAPI and no `python-multipart` installed.
- The events serialize to the same NDJSON keys as `conductor.chat.events`, so the
  `agentic-conductor` migration (HARN-3467) can re-export them with no wire change.
- A tool-event enricher hook that Layer 2's parsers call, so Conductor can keep its tool
  cards without the package knowing them.
- Zero `conductor` imports, zero DB/ORM dependencies, zero internal hosts in the new code.

**Non-Goals:**
- Layer 2 (harnesses, runner) and Layer 3 (turn service, queue, routes, conformance mode,
  `chat-conformance` CI, the 0.1.0 release). They are parts 2 and 3 (D1).
- Calling the enricher. Only Layer 2's stream parsers produce tool events; part 2 wires the
  hook into them.
- Any edit to `agentic-conductor`.

## Decisions

### D1 Split HARN-3470 into three layer-sized parts (per planner Headless mode step 6)

The three layers come to about 42 files with tests (Layer 1: 13, Layer 2: about 25 with the
claude-code and agy drivers and the turn relay, Layer 3: about 22 with the conformance
bin). That is over the 40-file limit for one pull request. Triage named the split as
allowed ("may cut the extraction into layer-sized pull requests"). Layers depend in order
(Layer 2 emits Layer 1 events; Layer 3 runs Layer 2 runners), so the parts merge in order:

1. this change: Layer 1;
2. a declared task: Layer 2, blocked by HARN-3470;
3. a declared task: Layer 3, `chat-conformance` in CI, and the 0.1.0 release, blocked by
   part 2.

HARN-3467 (Conductor migration) and HARN-3468 (opencode driver) wait on HARN-3470 today.
Part 1 finishing must not release them, because 0.1.0 only exists after part 3. The part 3
ticket asks triage to make both wait on part 3 (only triage may add a `blocks` link).

### D2 Events stay frozen dataclasses with `to_dict()` (copies `conductor/chat/events.py`)

Copy the existing shape: `@dataclass(frozen=True)` classes with `to_dict()` and
`to_json_line()`, camelCase wire keys, optional keys omitted when `None`. AGENTS.md says
frozen dataclasses for internal carriers; these are built in the hot stream path and
serialized by hand to keep key order and omission rules. Rejected: pydantic models. They
would change key omission and order and add a validation cost per stream line.

`ChatEvent` is the union of the ten event types, as in the source.

### D3 [planner-decided, H3] Error codes: a contract literal, and an open `str` on the event

- `ChatErrorCode` is the contract's five codes only.
- `ErrorEvent.code` is `str | None`. An app may put its own code on the product stream (as
  Conductor does with `hostd_lost`, `chat_process_unrecorded`, `harness_guards_missing`).
  `ErrorEvent` raises `ValueError` when `code` does not match `^[a-z][a-z0-9_]*$`.
- `project()` keeps a code only when it is a contract code, after an optional
  `code_map: Mapping[str, str]` argument maps it. The default map is empty. Conductor passes
  `{"hostd_lost": "interrupted"}` when it migrates.

Rejected: keep Conductor's 7-value literal (puts app codes in a shared package). Rejected:
a hardcoded `hostd_lost` map (a Conductor transport name).

### D4 [planner-decided, H3] The tool-event enricher hook

The contract defines `card` and `input` on `ToolEvent`, so both stay as typed fields.
Every other app key goes through one open field. In `chat_engine.events`:

```python
@dataclass(frozen=True)
class ToolEnrichment:
    card: dict[str, str] | None = None  # ToolEvent.card
    input: dict[str, object] | None = None  # ToolEvent.input
    extra: dict[str, object] | None = None  # merged into the event's wire dict


class ToolEventEnricher(Protocol):
    def enrich_tool(
        self, name: str, tool_input: Mapping[str, object]
    ) -> ToolEnrichment | None: ...
    def enrich_result(
        self,
        name: str | None,
        tool_input: Mapping[str, object] | None,
        result: Mapping[str, object],
        is_error: bool,
    ) -> dict[str, object] | None: ...


NO_ENRICHMENT: ToolEventEnricher  # returns None from both methods
```

- `ToolEvent` keeps `card` and `input` and gets `extra: dict[str, object] | None = None`. `ToolResultEvent` drops `idea_id` and `result_fields`, keeps
  `result_chars` (`resultChars`, harness-neutral), and gets `extra`.
- `to_dict()` writes the core keys, then the `extra` keys. An `extra` key that equals a core
  key of that event raises `ValueError` in `__post_init__`, so an app cannot overwrite
  `type`, `id` or `isError`.
- `result` in `enrich_result` is the raw tool-result block the harness reported, so
  Conductor can rebuild `ideaId` and `resultFields` from it exactly as `chat.py` does now.
- Conductor's migration writes one enricher that returns `extra={"ideaId": ...}` and
  `extra={"resultFields": ...}`. The product wire keys stay the same.

Rejected: a callback per field (`card_for`, `idea_id_for`, ...). It bakes Conductor's
fields into the package. Rejected: a free post-processing hook over the whole event dict.
It lets an app change core keys and breaks the contract. Rejected: subclassing the event
types. Layer 3 replays NDJSON lines, so subclass identity is lost anyway.

### D5 [planner-decided, H3] `project()` keeps the contract's optional keys

`project()` copies the source rules, with these changes to follow contract 1.7.0:

- `tool`: keep `input` when it is a JSON object, and `card` when it is an object whose
  values are all strings. Conductor's `project()` drops both; the contract allows both.
- `done`: keep `commitSha` when it is a string. No engine event sets it today; an app may.
- `meta`: `type, model` only (drops `sessionId`). `tool_result`: `type, id, isError` only
  (drops `resultChars` and every `extra` key). These match `additionalProperties: false`.

Rejected: copy Conductor's projection byte for byte. It would drop fields the contract
defines, so a conformance client never sees a card.

### D6 FastAPI code moves to `chat_engine.fastapi` (per AGENTS.md "Keep `[fastapi]` optional"; README names `chat_engine.fastapi`)

- `chat_engine.contract`: `project()`, `error_body()`, `CONTRACT_ERROR_CODES`. No FastAPI.
- `chat_engine.attachments`: the constants (`AttachmentMediaType`, `ATTACHMENT_MEDIA_TYPES`,
  `ATTACHMENT_EXTENSIONS`, `MAX_ATTACHMENTS`, `MAX_ATTACHMENT_BYTES`, `ATTACHMENT_FIELD`,
  `MAX_TEXT_FIELD_BYTES`), `ChatAttachment`, `AttachmentRefused`,
  `attachment_matches_type()`, and a new `check_attachments(attachments)` that applies the
  count, type, size and magic-byte rules to attachments that did not come from HTTP (a
  runner or a test). No FastAPI, no `python_multipart`.
- `chat_engine.fastapi.__init__`: `error_response()`, and re-exports of `read_multipart`
  and `read_send_body`.
- `chat_engine.fastapi.attachments`: the multipart collector, `read_multipart()` and
  `read_send_body()`, copied from the source. The collector calls the core rules for each
  part, so the messages and limits have one source.

`chat_engine/__init__.py` imports none of these, as today. Rejected: keep `error_response`
in `contract.py` behind a lazy import. A module whose public function fails without an
extra is a trap, and mypy cannot see it.

### D7 Tests: unit tests ported, one subprocess import check (per planner *Tests in the plan*)

Port the behaviours of `tests/unit/test_chat_events.py`, `test_chat_contract.py` and
`test_chat_attachments.py` from `agentic-conductor`, adapted to D3 to D6. Use
`parametrize` for the per-event serialization and projection tables. The import-boundary
test runs a subprocess with a meta-path finder that refuses `fastapi` and
`python_multipart`, then imports the three core modules; it needs no second environment.
No integration test.

## Reuse

Searched `chat-engine-py` `origin/main` @ `b22e365` with `git grep -n -i
"event\|attach\|project\|enrich\|multipart"` under `src/`: nothing found beyond
`__version__`. Every element is copied from `agentic-conductor` (Context), not added beside
an existing one in this repo.

- `conductor.chat.events`: copied, then changed per D3 and D4 (A2, per agent-practices DR3).
- `conductor.chat.contract`: copied, then changed per D5 and D6.
- `conductor.chat.attachments`: copied and split per D6.
- The Conductor extractors stay in `agentic-conductor`; the D4 hook replaces them here.

## Risks / Trade-offs

- **R1** Part 1 merging closes HARN-3470 and releases HARN-3467 and HARN-3468 before 0.1.0
  exists -> the part 3 ticket asks triage to make both wait on part 3 (D1). If triage misses
  it, HARN-3467's planner finds no 0.1.0 on the index and stops with a release wait.
- **R2** `ToolResultEvent` drops `idea_id` and `result_fields`, so the Conductor shim cannot
  be a pure re-export -> HARN-3467 sets them through `extra`; the wire keys `ideaId` and
  `resultFields` are unchanged (D4).
- **R3** release-please opens a 0.0.2 release PR after this merge -> do not merge it. Part 3
  carries `Release-As: 0.1.0`, which replaces that PR's version.
- **R4** The `chat_engine.fastapi` package name equals the `fastapi` distribution -> Python 3
  imports are absolute, so `import fastapi` inside it resolves to the real package. A unit
  test imports `chat_engine.fastapi` and calls `error_response()`.
