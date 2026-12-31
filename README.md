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
   (`claude-code`, `agy`, `opencode`, `codex`), login/model probers, process-group supervision,
   detached file-backed turn relay (re-attach support), sandboxed MCP-only mode
   (`--tools "" --strict-mcp-config`), session resume, and token/context metering.
3. **Turn service, queue & FastAPI routes (`chat_engine.service`, `chat_engine.fastapi` — optional `[fastapi]` extra):**
   `ChatTurns` / `TurnLog` multi-reader replay, per-lane serialization, `ChatService`,
   `mount_chat_turns` serving the 8 `@shadowsongs-hub/chat-contract` routes, `ChatQueue`
   protocol + `mount_queue_routes`, `TurnMessages`, manual/idle `/compact`,
   `LocalTurnRunner`, and built-in conformance mode verified by `chat-conformance`.

## Install

```bash
pip install "chat-engine-py[fastapi]"
# or with uv:
uv add "chat-engine-py[fastapi]"
```

The core layers import with no FastAPI installed; the `[fastapi]` extra adds the optional HTTP
helpers and route mounts.

## Design Principles

- **Storage protocols only:** No concrete Postgres, SQLite, or SQLAlchemy dependency.
  Apps wire their own persistence behind typed `Protocol` interfaces (in-memory defaults
  are provided for tests and conformance runs).
- **Zero app coupling:** App-specific tool cards, prompts, MCP servers, and custom guards
  are supplied via hooks/configuration.
- **Contract-verified:** Verified against `@shadowsongs-hub/chat-contract`'s
  `chat-conformance` suite.

## Layer 1 API

All three layers of the architecture above ship in `0.1.0`.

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

Layer 2 imports with no FastAPI installed.

- **`chat_engine.harnesses`** — the `ChatHarness` protocol, the driver registry
  (`register_chat_harness`, `chat_harness`, `find_chat_harness`, `chat_harness_names`,
  `UnknownChatHarness`), and the neutral types `ChatTurnSpec`, `HarnessCacheProfile`,
  `CallCacheUse`, `cache_miss`, `InitVerdict`, `HarnessRefusal`, `FailureKind`,
  `DriverFailure`, `CallBoundary`, `ChatStreamParser`, `SurfaceCheck`, `StoredImage`,
  `HarnessModel`, `ProbeOutcome`, `HarnessProber`, `QuotaUsage` and `EFFORT_LEVELS`.
  The quota types are `QuotaSnapshot` (`groups`, `source`, `credits_balance`, `plan_type`,
  `account_key`), `QuotaGroupSnapshot` (`name`, `windows`) and `QuotaWindowSnapshot` (`window`,
  `remaining_fraction`, `resets_at`, `disabled`, `status`). `HarnessProber.quota(binary, run)`
  returns one, or None; `AgyProber` and `CodexProber` answer from a zero-token read (`agy usage
  --json`, and a short-lived `codex app-server` that is always ended), while `ClaudeProber` and
  `OpencodeProber` return None and run no command. `quota()` never raises, may block for a few
  seconds, so call it off the event loop, and an account is reported only as a hashed
  `account_key`.
  `ChatTurnSpec` carries no app role or payload: `model`, `session_id`, `workspace`, `effort`,
  `compact`, `images`, `system_prompt`, `mcp_config`, `allowed_tools`, `strict_mcp`,
  `add_dirs`, `extra_args`, `pre_tool_command`, `secrets` and `harness_env`. The sandboxed
  MCP-only mode is `allowed_tools=()`, `strict_mcp=True` and an `mcp_config`.
- **Built-in drivers** — `chat_engine.harnesses.claude_code` (`ClaudeCodeHarness`,
  `ClaudeStreamParser`, the context probe) and `chat_engine.harnesses.agy` (`AgyHarness`,
  `AgyChatParser`, the `.agents/` files and the session marker), and `chat_engine.harnesses.codex`
  (`CodexChatHarness`, `CodexChatParser`). `chat_engine.harnesses.probers`
  has `ClaudeProber`, `AgyProber`, `OpencodeProber` and `CodexProber`; `chat_engine.harnesses.agy_usage`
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

## Layer 3 API

`chat_engine.service` is the turn service; it imports with no FastAPI, and no part of the package
starts a background task. An app supplies a `ChatBackend` and a `TurnRunner`:

- **`ChatService`** — the turn lifecycle of every chat of one backend: the lane queue, the open
  and its one fresh retry on `session_not_found`, the relay into the turn log, stop, retry,
  re-attach after a lost stream, action decisions, the queue flush, `compact()` and `held()`.
  The contract handlers do in-memory work only; `prepare_turn` and the runner's open run in the
  turn's background task (the 1 s rule).
- **`ChatBackend`** — what an app implements: `lane(scope)`, `find_chat()`, `prepare_turn()` (with
  a `compact` trigger keyword), `turn_ended()` and `session_lost()`. `TurnRefused` refuses a turn
  with an app code. `EndedTurn` carries the stored facts, and `turn_state()` renders a turn as the
  contract's `TurnState`.
- **`PreparedTurn`** — the neutral request a runner opens: `workspace`, `model`, `effort`, `text`,
  `message`, `session_id`, `fresh_retry`, `harness`, `compact`, `compact_trigger`, `attachments`,
  `context` (handed back in `EndedTurn`) and an opaque `runner_options`.
- **`TurnRunner` / `TurnSource`** — the async protocol: `open(request)` returns a source with
  `next()`, `close()` and `decide()`; `attach(request, after)` picks a lost turn up again.
  `TurnOpenError` is a refusal and `TurnStreamLost` a dropped stream. A blocking runner (a
  subprocess or an HTTP client) wraps its own read in `asyncio.to_thread` inside `next()`.
- **`mount_chat_turns(app, base_path, backend, runner, ...)`** — serves the eight contract routes
  and returns the `ChatService`. `mount_contract_routes` serves them over an app-built service.
  A `code_map` translates app error codes in every projected event.
- **`ChatQueue`** (`InMemoryChatQueue` reference) and **`mount_queue_routes`** — the three queued
  message routes. `newest_pick` and `join_queued` build a flush turn.
- **`IdleCompactor`** — compact an idle chat before its prompt cache expires, driven by the
  harness `HarnessCacheProfile`. The app calls `poll_once()` on its own timer; the package starts
  no task. `IdleStore` (`InMemoryIdleStore` reference) persists the idle records.
- **`ConformanceRunner`** — the five scripted scenarios (`conformance:reply`, `tool`, `slow`,
  `action`, `fail`) for `chat-conformance`. It is **off unless an app passes it** to
  `mount_chat_turns`: no environment variable, setting or route can enable it.

`LocalTurnRunner` is not adapted here. An app writes the short adapter (R4) itself:

```python
import asyncio

from chat_engine.runner import LocalTurnRunner
from chat_engine.service import PreparedTurn, TurnSource


class LocalSource:
    def __init__(self, local: LocalTurnRunner, request: PreparedTurn) -> None:
        self._local = local
        self._request = request
        self._queue: asyncio.Queue = asyncio.Queue()

    async def next(self):
        # Run LocalTurnRunner.run as a task feeding an asyncio.Queue; return its events.
        ...

    def close(self) -> None: ...
    def decide(self, action_id: str, decision: str) -> None: ...


class LocalRunnerAdapter:
    def __init__(self, local: LocalTurnRunner) -> None:
        self._local = local

    async def open(self, request: PreparedTurn) -> TurnSource:
        return LocalSource(self._local, request)

    async def attach(self, request: PreparedTurn, after: int):
        # LocalTurnRunner.attach re-adopts the running turn from its files.
        ...
```

## Development

```bash
uv sync --extra fastapi --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest tests/unit
uv build
```
