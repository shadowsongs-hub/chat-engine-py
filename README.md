# chat-engine-py

Harness-neutral Python backend SDK for standardized interactive agent chat.

`chat-engine-py` is the Python backend counterpart to `@shadowsongs-hub/chat` and
`@shadowsongs-hub/chat-contract`. It gives every Python application identical agent-chat
behaviour — streaming, reconnect/replay, stop, retry, queue-while-streaming, multimodal
attachments, compaction, and multi-harness execution — without locking into a single
vendor SDK or prescribing a database layer.

## Architecture

`chat-engine-py` is organized into three clean layers:

1. **Wire contract & attachments (`chat_engine.events`, `chat_engine.contract`, `chat_engine.attachments`):**
   Canonical Python `ChatEvent` models matching `@shadowsongs-hub/chat-contract`
   (OpenAPI 3.1), contract projection (`project()`), error bodies, `LineSplitter`, and
   multipart image attachment validation.
2. **Harness execution core (`chat_engine.harnesses`, `chat_engine.runner`)** — *not yet released*:
   Harness-neutral `ChatHarness` protocol, driver registry, built-in drivers
   (`claude-code`, `agy`, `opencode`), login/model probers, process-group supervision,
   detached file-backed turn relay (re-attach support), sandboxed MCP-only mode
   (`--tools "" --strict-mcp-config`), session resume, and token/context metering.
3. **Turn service, queue & FastAPI routes (`chat_engine.service`, `chat_engine.fastapi` — optional `[fastapi]` extra)** — *not yet released*:
   `ChatTurns` / `TurnLog` multi-reader replay, per-lane serialization, `ChatService`,
   `mount_chat_turns` serving the 8 `@shadowsongs-hub/chat-contract` routes, `ChatQueue`
   protocol + `mount_queue_routes`, `TurnMessages`, manual/idle `/compact`,
   `LocalTurnRunner`, and built-in conformance mode verified by `chat-conformance`.

## Design Principles

- **Storage protocols only:** No concrete Postgres, SQLite, or SQLAlchemy dependency.
  Apps wire their own persistence behind typed `Protocol` interfaces (in-memory defaults
  are provided for tests and conformance runs).
- **Zero app coupling:** App-specific tool cards, prompts, MCP servers, and custom guards
  are supplied via hooks/configuration.
- **Contract-verified:** Verified against `@shadowsongs-hub/chat-contract`'s
  `chat-conformance` suite.

## Layer 1 API

Layers 1 and 2 of the architecture above ship in later releases; only Layer 1 exists today.

- **`chat_engine.events`** — the ten wire events (`MetaEvent`, `TextEvent`, `CompactEvent`,
  `ToolEvent`, `ToolResultEvent`, `DoneEvent`, `ErrorEvent`, `QueuedEvent`, `ActionEvent`,
  `ActionResultEvent`), the `ChatEvent` union, `TurnUsage`, `ContextCategories`,
  `CeilingStop`, `LineSplitter` and `ChatErrorCode`. Every event has `to_dict()` and
  `to_json_line()`. `ErrorEvent.code` accepts the contract's five codes and an app's own
  lowercase snake_case codes.
- **`chat_engine.events` enricher hook** — `ToolEventEnricher`, `ToolEnrichment` and
  `NO_ENRICHMENT`. An app implements `enrich_tool()` / `enrich_result()` to put its own keys
  on a tool event through `ToolEnrichment.card`, `ToolEnrichment.input` and
  `ToolEnrichment.extra`. `extra` keys merge after the core keys and may not overwrite one.
- **`chat_engine.contract`** — `project(event, code_map=None)` (contract 1.7.0 projection),
  `error_body(message, code)` and `CONTRACT_ERROR_CODES`.
- **`chat_engine.attachments`** — the limits (`MAX_ATTACHMENTS`, `MAX_ATTACHMENT_BYTES`,
  `ATTACHMENT_MEDIA_TYPES`, `ATTACHMENT_EXTENSIONS`, `ATTACHMENT_FIELD`,
  `MAX_TEXT_FIELD_BYTES`), `ChatAttachment`, `AttachmentRefused`,
  `attachment_matches_type()` and `check_attachments(attachments)`.
- **`chat_engine.fastapi`** (needs the `[fastapi]` extra) — `error_response()`,
  `read_multipart()` and `read_send_body()`. The three core modules import with no FastAPI or
  `python-multipart` installed.

README sections for the harness core and the turn service are aspirational until Layers 2
and 3 are released.

## Development

```bash
uv sync --extra fastapi --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest tests/unit
uv build
```
