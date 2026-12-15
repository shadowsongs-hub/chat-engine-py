## Why

A caller of `chat-engine-py` (for example Conductor) cannot tell a spent quota or a rate limit
from any other failed chat turn. The drivers already map harness errors to a typed
`DriverFailure`, but the relay only logs it. The terminal event and `EndedTurn` carry a plain
error code and text, so a caller must parse strings to decide a quota hold or a retry.

HARN-4014 (structured DriverFailure on ErrorEvent and EndedTurn), under epic HARN-4013 (CP-01,
unified model pool and quota failover).

## What Changes

- `ErrorEvent` and `DoneEvent` get three optional fields: `failure_kind: FailureKind | None`,
  `resets_at: int | None`, `resets_at_is_fallback: bool`. The wire keys are `failureKind`,
  `resetsAt`, `resetsAtIsFallback`. When `failure_kind` is None, `to_dict()` writes none of them,
  so the wire stays byte-identical for every turn with no typed failure.
- `FailureKind` moves to `chat_engine.events`. `chat_engine.harnesses.base` and
  `chat_engine.harnesses` still export the same object.
- The relay attaches the turn's typed failure to its terminal when the turn failed: the `exit`
  error and a `done` with `isError: true`. A stream parser may now offer its own stateful
  `failure(value)` member, which the relay prefers over the driver's.
- claude-code: a new chat parser reads `rate_limit_event` lines and sets `resets_at` on a quota
  or rate-limit failure.
- agy: a new parser `failure` member maps a failed `result` to `quota_exhausted` or
  `rate_limited`, with `resets_at` from the quota text.
- opencode: no logic change. It already sets `resets_at`.
- `EndedTurn` gets the same three fields, read from the turn's terminal event.
- The contract projection (`contract.py`) keeps dropping the new keys. The chat contract 1.7.0
  does not define them.

No breaking change. The release is a patch bump (`0.2.x`): `bump-patch-for-minor-pre-major` is
on, so a `feat:` commit bumps the patch.

## Impact

- Code: `src/chat_engine/events.py`, `harnesses/base.py`, `harnesses/claude_code.py`,
  `harnesses/agy.py`, `runner/relay.py`, `service/chat_service.py`, `service/messages.py`.
- Tests: `tests/unit/` only.
- Wire: the product stream gains three optional keys on failed terminals. The contract stream
  does not change.
- No new dependency. No import of Conductor or of any store (AGENTS.md invariants 1 and 2).
