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
2. **Harness execution core (`chat_engine.harnesses`, `chat_engine.runner`):**
   Harness-neutral `ChatHarness` protocol, driver registry, built-in drivers
   (`claude-code`, `agy`, `opencode`), login/model probers, process-group supervision,
   detached file-backed turn relay (re-attach support), sandboxed MCP-only mode
   (`--tools "" --strict-mcp-config`), session resume, and token/context metering.
3. **Turn service, queue & FastAPI routes (`chat_engine.service`, `chat_engine.fastapi` — optional `[fastapi]` extra):**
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

## Development

```bash
uv sync --extra fastapi --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest tests/unit
uv build
```
