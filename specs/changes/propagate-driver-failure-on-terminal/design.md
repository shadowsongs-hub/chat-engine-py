## Context

All facts below are verified on `origin/main` @ `efe7eb7` of `chat-engine-py`, unless a line
names another ref.

- `DriverFailure(kind, message, resets_at, resets_at_is_fallback)` and `FailureKind` are in
  `src/chat_engine/harnesses/base.py`. `driver_failure(driver, value)` calls an optional
  `ChatHarness.failure(value)` member.
- The relay already calls `driver_failure` (`runner/relay.py`, `_Turn.consume`). It keeps the
  **first** failure and only logs it in `_Turn.terminal`. No event carries it. The triage note
  "nothing calls it today" is wrong: one caller exists, and it drops the result.
- `ChatService` reads **wire dicts**, not event objects (`service/chat_service.py`,
  `_relay_event`). So a failure reaches `EndedTurn` only through the terminal event's wire keys.
- A claude-code quota ends with a `result` line with `is_error: true` and `error: "rate_limit"`.
  `ClaudeStreamParser` turns it into `DoneEvent(is_error=True)`, and the relay returns that
  held done as the terminal. No `ErrorEvent` is written for this case.
- An agy failed run ends with a `result` event whose `status` is not `SUCCESS`. `AgyChatParser`
  turns it into `DoneEvent(is_error=True)`. `AgyHarness` has no `failure` member.
  `AgyChatParser.decode` returns None for a non-JSON line, so the relay never sees that line.
- `OpencodeChatHarness.failure` already sets `resets_at` from `Resets at <ISO 8601>` and sets
  `resets_at_is_fallback` (`harnesses/opencode.py`, `failure`).
- `claude_code.result_failure` sets no reset and leaves `resets_at_is_fallback` False on a quota.
- `contract.py` `project` keeps only the keys the contract 1.7.0 schema allows. The contract
  package is `@shadowsongs-hub/chat-contract` 0.18.0, in another repo (`conformance/package.json`).
- `events.py` cannot import `harnesses/base.py`: `base.py` imports `events.py` (line 18).
- Release: `release-please-config.json` sets `bump-minor-pre-major` and
  `bump-patch-for-minor-pre-major`, so a `feat:` commit bumps `0.2.1` to `0.2.2`.

## Goals / Non-Goals

**Goals:**
- A caller reads `failure_kind`, `resets_at` and `resets_at_is_fallback` from the terminal event
  and from `EndedTurn`, with no string parsing.
- claude-code, agy and opencode set `resets_at` on `quota_exhausted` when the harness publishes a
  reset, and set `resets_at_is_fallback` True when it does not.
- The wire of a turn with no typed failure stays byte-identical.

**Non-Goals:**
- No change to the chat contract or to `contract.py` output (D4).
- No quota hold, retry or failover logic. That stays in the caller (AGENTS.md invariant 4).
- No new `FailureKind` member. No change to how a driver classifies an error, except D8's
  fallback flag.
- No agy `auth_failed` mapping. The ticket names quota and rate limit only.

## Decisions

**D1 — `FailureKind` moves to `events.py`.** `ErrorEvent` and `DoneEvent` need the type, and
`events.py` cannot import `base.py` (cycle). Define `FailureKind` in `chat_engine.events`.
`base.py` imports it from there and keeps it in its namespace, so
`chat_engine.harnesses.base.FailureKind` and `chat_engine.harnesses.FailureKind` are the same
object. Source: the import at `harnesses/base.py` line 18. Rejected: type the field as `str`
(loses the enum the ticket names); import inside a function (hides the type from mypy).

**D2 [planner-decided, H3] — wire keys and omission.** The wire keys are `failureKind` (the enum
value, for example `"quota_exhausted"`), `resetsAt` (int epoch seconds) and `resetsAtIsFallback`
(bool). When `failure_kind` is None, `to_dict()` writes none of the three, whatever the other two
hold. When `failure_kind` is set, it writes `failureKind` and `resetsAtIsFallback`, and writes
`resetsAt` only when it is not None. This follows the module's pattern: camelCase keys, and an
optional key omitted when None (`MetaEvent.session_id`, `ErrorEvent.code`, `ToolEvent.path`).
Rejected: a nested `failure` object (a new shape for one carrier, no reader asks for nesting);
`resetsAt: null` when unknown (the module never writes a null optional key on these events).

**D3 [planner-decided, H3] — `DoneEvent` carries the same fields.** The ticket names `ErrorEvent`
and `EndedTurn`. But a claude-code quota and every agy failure end with `DoneEvent(isError=true)`,
not an `ErrorEvent` (Context). Without this, the main harness never reaches `EndedTurn` with a
typed failure, and the ticket's goal fails. So `DoneEvent` gets the same three fields and the same
`to_dict()` rule as D2, through one shared helper in `events.py`. Rejected: the relay converts a
failed done into an `ErrorEvent` (loses `sessionId`, so the caller cannot resume; flips
`done_seen` and `state`, which apps already read); leave claude-code and agy uncovered (misses the
goal).

**D4 [planner-decided, H3] — the contract projection drops the new keys.** `contract.py` keeps
its current output. Contract 1.7.0 defines none of the keys, and AGENTS.md invariant 5 requires
contract fidelity. A caller that needs the fields reads the product stream or `EndedTurn`.
Adding them to the contract is a change in the chat-contract repo, out of scope. Rejected:
project the keys (breaks conformance against the 0.18.0 schema).

**D5 — a parser may offer a stateful `failure(value)`.** claude-code needs earlier
`rate_limit_event` lines, and agy needs earlier non-JSON lines, so a per-line stateless driver
member cannot set `resets_at`. The relay asks the parser first: `getattr(parser, "failure", None)`,
else `driver_failure(harness, value)`. This copies the existing `_verdict_of` rule in
`runner/relay.py` (the parser's `verify` wins over the driver's). Document the optional member in
the `ChatStreamParser` comment in `base.py`, beside `call_boundary`. Rejected: change the
`ChatHarness.failure` signature (breaks app drivers that implement it).

**D6 [planner-decided, H3] — the latest failure wins.** `_Turn.consume` keeps the latest non-None
failure, not the first. A claude-code turn can write a bare-429 `assistant` line
(`rate_limited`) and then a `result` line with `rate_limit` (`quota_exhausted`). The terminal line
decides, as in agentic-conductor `src/conductor/runner/rate_limit.py` `parse_stream`
(@ `be7803302`), which classifies from the terminal result. `failure_session` follows the same
line. The end-of-turn warning log stays. Rejected: first wins (reports a rate limit for a spent
quota).

**D7 [planner-decided, H3] — which terminals carry the failure.** `_Turn.terminal` attaches the
failure (kind, resets_at, resets_at_is_fallback; never `message`) only to:
- the `exit` `ErrorEvent`; and
- a held `DoneEvent` with `is_error=True`.

Use `dataclasses.replace` on the held done. The surface-check error, `session_not_found`,
`timeout`, `aborted`, the ceiling done and a successful done carry nothing: each has its own
cause, and a successful turn that retried a 429 did not fail. Rejected: attach to every error
(labels a user stop as a quota).

**D8 [planner-decided, H3] — claude-code reset source.** Add `ClaudeChatParser(ClaudeStreamParser)`
in `harnesses/claude_code.py`; `ClaudeCodeHarness.parse` returns it. Its `decode` records each
`rate_limit_event` line's `rate_limit_info` (`status`, `resetsAt`, `rateLimitType`). Its
`failure(value)` calls `result_failure(value)`. For `quota_exhausted` and `rate_limited` it sets
`resets_at` by this ladder, copied (not imported, AGENTS.md invariant 1) from agentic-conductor
`src/conductor/runner/rate_limit.py` `_choose_resets_at` and `_coerce_resets_at` @ `be7803302`:
1. keep the last event per `rateLimitType`; the latest `resetsAt` among those with
   `status == "rejected"`;
2. else the `resetsAt` of the last event that has one;
3. else None.

A `resetsAt` counts only when it is an int or float, not a bool, finite, and in
`0 <= x < 4_102_444_800` (`MAX_PLAUSIBLE_RESET_EPOCH`). `resets_at_is_fallback` is
`resets_at is None`. The subclass lives in `claude_code.py` because `claude_code.py` imports
`claude_stream.py`, and `result_failure` is in `claude_code.py`. `ClaudeStreamParser` stays as it
is.

Also fix `result_failure` itself: for `quota_exhausted` and `rate_limited` set
`resets_at_is_fallback=True`, since it publishes no reset. `auth_failed` keeps the defaults.
Classification does not change (`rate_limit` code is a quota, a bare 429 is a rate limit).
Rejected: move `result_failure` into `claude_stream.py` (a wider move for no reader).

**D9 [planner-decided, H3] — agy failure source.** `AgyChatParser` gets a `failure(value)` member
and an injectable `clock: Callable[[], float]` (default `time.time`). `AgyHarness.__init__` takes
an optional `clock` beside `git` and passes it to the parser, as `git` is injected today.
- `decode` keeps each line that is not JSON (stripped, non-empty), at most the last 50.
- `failure(value)` returns None unless `value["event"] == "result"` and its `status` is not
  `SUCCESS` (a successful run that retried a 429 did not fail). The lines it reads are the kept
  non-JSON lines, then the result's `error` text.
- `quota_exhausted` when a line matches `individual quota reached|baseline model quota reached`
  (case-insensitive). `resets_at` comes from the first line with `Resets in <h/m/s>` (now plus the
  countdown), or `refresh on <M/D/YYYY, H:MM:SS AM>` or `refresh on <Month D, YYYY>` (host local
  time, agy prints no zone). `resets_at_is_fallback` is `resets_at is None`.
- else `rate_limited` when a line matches `RESOURCE_EXHAUSTED` (case-sensitive) or
  `resource has been exhausted|429 too many requests` (case-insensitive), with
  `resets_at=None, resets_at_is_fallback=True`.
- `message` is the matched line.

The patterns copy agentic-conductor `src/conductor/chatengine/agy_launch.py` (`_QUOTA_REACHED`,
`_RATE_LIMITED`, `_RESETS_IN`, `_REFRESH_NUMERIC`, `_REFRESH_NAMED`, `_reset_epoch`) @
`be7803302`. Its source notes the texts come from public Antigravity reports. Rejected: an
`AgyHarness.failure` member (stateless, cannot see non-JSON lines or keep a clock); the
`agy usage` probe (a separate process call, not part of the turn stream).

**D10 — `EndedTurn` reads the fields from the terminal.** `EndedTurn` gets
`failure_kind: FailureKind | None = None`, `resets_at: int | None = None`,
`resets_at_is_fallback: bool = False`. Add `turn_failure_from_event(event)` to
`service/messages.py`, beside `turn_usage_from_event` (the existing pattern that reads a wire dict
back). It returns the three values: an unknown `failureKind` gives the defaults; `resetsAt` counts
only as a non-bool int; `resetsAtIsFallback` only as a bool. `ChatService._end` reads them from
`relay.terminal` (a done or an error). `_end_unopened` keeps the defaults (no harness ran).
Keep `error_code` as it is. Rejected: carry a `DriverFailure` object on `EndedTurn` (the service
layer would import the harness layer for one carrier; the ticket names the three fields).

## Reuse

Searched `origin/main` with `git grep` for `DriverFailure`, `driver_failure`, `failure(`,
`result_failure`, `FailureKind`, `reset`, `_verdict_of`, `turn_usage_from_event`.

- `DriverFailure`, `FailureKind`: extended in place (D1 moves the enum only).
- `driver_failure`: left as it is; the relay still calls it when the parser has no `failure` (D5).
- `claude_code.result_failure`: extended (fallback flag, D8) and reused by the new parser.
- `ClaudeStreamParser`: subclassed, not changed (D8).
- `opencode` `_reset_epoch` and `failure`: left as they are; they already meet the goal.
- `relay._verdict_of`: its parser-first rule is copied for failures (D5).
- `messages.turn_usage_from_event`: its pattern is copied for `turn_failure_from_event` (D10).
- `agy_usage.py` quota reader: not reused; it reads `agy usage --json`, not the turn stream.

All are minor reuses inside one repo, per agent-practices DR3. No UI is touched, so the shared
UI primitive check does not apply.

## Risks / Trade-offs

- **R1** The agy quota and rate texts come from public reports, not a recorded agy chat run ->
  the patterns copy Conductor's launch path, so both paths fail or match together; a wrong text
  gives `failure_kind` None, which is today's behaviour.
- **R2** An agy run that exits with no `result` event gets no typed failure, because D9 checks
  only on the `result` event -> the terminal is the `exit` error with no failure keys, which is
  today's behaviour. A later change can add an end-of-stream check if a real run shows this.
- **R3** A claude-code chat stream may carry no `rate_limit_event` line -> `resets_at` is None and
  `resets_at_is_fallback` is True, and the caller uses its own back-off.
- **R4** A caller that compares product-stream lines byte for byte sees new keys on failed
  terminals -> the keys appear only when a driver typed the failure; the contract stream is
  unchanged (D4).
- **R5** D6 changes which failure the end-of-turn warning logs -> it now logs the terminal-line
  failure, which is the more accurate one.

## Migration Plan

None. A library release only. release-please opens the release PR after merge; HARN-3914
(chat-engine-py release PR merge and wheel check) is separate release ops and has no dependency
on this change.
