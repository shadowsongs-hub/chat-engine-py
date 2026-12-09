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

Layers 1 and 2 of the architecture above ship in later releases; only Layer 1 is released
today. Layer 2 exists on `main` but is not yet released.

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

## Layer 2 API

Layer 2 exists on `main` and is not yet released. It imports with no FastAPI installed.

- **`chat_engine.harnesses`** — the `ChatHarness` protocol, the driver registry
  (`register_chat_harness`, `chat_harness`, `find_chat_harness`, `chat_harness_names`,
  `UnknownChatHarness`), and the neutral types `ChatTurnSpec`, `HarnessCacheProfile`,
  `CallCacheUse`, `cache_miss`, `InitVerdict`, `HarnessRefusal`, `FailureKind`,
  `DriverFailure`, `CallBoundary`, `ChatStreamParser`, `SurfaceCheck`, `StoredImage`,
  `HarnessModel`, `ProbeOutcome`, `HarnessProber`, `QuotaUsage` and `EFFORT_LEVELS`.
  `ChatTurnSpec` carries no app role or payload: `model`, `session_id`, `workspace`, `effort`,
  `compact`, `images`, `system_prompt`, `mcp_config`, `allowed_tools`, `strict_mcp`,
  `add_dirs`, `extra_args`, `pre_tool_command`, `secrets` and `harness_env`. The sandboxed
  MCP-only mode is `allowed_tools=()`, `strict_mcp=True` and an `mcp_config`.
- **Built-in drivers** — `chat_engine.harnesses.claude_code` (`ClaudeCodeHarness`,
  `ClaudeStreamParser`, the context probe) and `chat_engine.harnesses.agy` (`AgyHarness`,
  `AgyChatParser`, the `.agents/` files and the session marker). `chat_engine.harnesses.probers`
  has `ClaudeProber`, `AgyProber` and `OpencodeProber`; `chat_engine.harnesses.agy_usage`
  reads `agy usage`.
- **`ToolEventEnricher`** — the same Layer 1 hook. The runner takes it once
  (`LocalTurnRunner(enricher=...)`); both parsers call it for every tool event, and the
  default is `NO_ENRICHMENT`.
- **`chat_engine.runner`** — `LocalTurnRunner`, its `TurnRequest` and `TurnCeilings`, and the
  file-backed `TurnState`/`ChatRelays` relay. `run()` starts one supervised, detached child and
  yields its events; `attach()` re-adopts a running turn from its files after a restart;
  `has_turn()` reports a readable `turn.json`.

The Layer 2 runner is **POSIX only**: it uses `/bin/sh` and process groups (`os.killpg`). Every
current consumer runs on Linux.

README sections for the turn service are aspirational until Layer 3 is released.

## Development

```bash
uv sync --extra fastapi --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest tests/unit
uv build
```
