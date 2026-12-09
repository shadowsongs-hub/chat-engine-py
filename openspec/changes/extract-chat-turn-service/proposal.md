## Why

HARN-3470 (extract the 3-layer chat backend into chat-engine-py and publish 0.1.0) was split
into three parts. Part 1 (HARN-3470, merged) added Layer 1: wire events, the contract
projection, attachment rules and the `ToolEventEnricher` hook. Part 2 (HARN-3471, merged at
`7eeef0d`) added Layer 2: the harness drivers and `LocalTurnRunner`. This change is part 3
(HARN-3472): Layer 3, the turn service that serves the eight routes of
`@shadowsongs-hub/chat-contract`, a `chat-conformance` CI job, and the 0.1.0 release.

Today Layer 3 lives in `agentic-conductor` (`src/conductor/chat/turns.py`, `backend.py`,
`queue.py`, `idle_compact.py`, and `TurnMessages` in `server/chat.py`). It is bound to
Conductor: hostd errors, chat roles, owner approvals, SQLAlchemy stores and FastAPI imports
in the core. HARN-3467 (Conductor migration to chat-engine-py>=0.1.0) and HARN-3468 (opencode
driver, 0.2.0) wait on this part, because 0.1.0 exists only after it.

## What Changes

- Add `chat_engine.service` (no FastAPI import):
  - `TurnLog`: multi-reader NDJSON replay of one turn.
  - `ChatTurns`: turn records, per-lane FIFO queueing, held lanes, stop-before-attach, retry
    source and action decisions.
  - `TurnMessages` and `turn_usage_from_event`: the stored messages of a turn.
  - `ChatService`, `ChatBackend`, `PreparedTurn`, `EndedTurn`, `TurnRefused`, and an async
    `TurnRunner` / `TurnSource` protocol with neutral open and lost errors. It keeps the
    1 s handler rule, the automatic fresh retry on `session_not_found`, re-attach after a
    lost stream, stop, retry, action decisions and the queue flush.
  - `ChatQueue` protocol, `QueuedMessage`, `InMemoryChatQueue`.
  - Manual and idle `/compact`: `ChatService.compact()`, `IdleChat`, `is_due`, `IdleStore`,
    `InMemoryIdleStore`, `IdleCompactor`, driven by the harness `HarnessCacheProfile`.
  - Conformance mode: `ConformanceRunner` (scenarios `conformance:reply`, `tool`, `slow`,
    `action`, `fail`) and an in-memory `ConformanceBackend`. Off by default: nothing uses
    them unless an app passes them.
- Add `chat_engine.fastapi.routes` (`mount_contract_routes`, `mount_chat_turns`) and
  `chat_engine.fastapi.queue_routes` (`mount_queue_routes`).
- Add a `chat-conformance` CI job that installs `@shadowsongs-hub/chat-contract` 0.18.0
  from GitHub Packages and runs its bin against a FastAPI conformance app.
- Extend the no-FastAPI import test and CI step to `chat_engine.service`.
- Update the README and release 0.1.0 (`Release-As: 0.1.0` footer).

Not in this change: `HostdTurnRunner`, `TurnStream`, `reattach_turn` over hostd, owner
approvals, chat roles, `ChatSessions` (`chat/session.py`), the SQLAlchemy queue and idle
stores, the attachment file route, an adapter from `LocalTurnRunner` to the service
`TurnRunner`, and any edit to `agentic-conductor`.

## Impact

- Code: new `src/chat_engine/service/` (8 files), 2 new files under `src/chat_engine/fastapi/`,
  unit tests, a conformance app and test, a `conformance/` npm manifest, `ci.yml`,
  `pyproject.toml`, `README.md`. About 33 files.
- Dependencies: `uvicorn` added to the `dev` group only. No runtime dependency added.
- APIs: new public modules. Layers 1 and 2 are unchanged.
- CI: a new job that needs the `NPM_TOKEN` repository secret (present, checked 2026-12-09).
- Release: the merge produces 0.1.0 through release-please. An ops ticket merges the release
  PR and checks the published wheel.
