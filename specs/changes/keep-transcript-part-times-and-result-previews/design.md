## Context

Checked on `origin/main` @ `1dc3d9f`, in `src/chat_engine/harnesses/claude_stream.py`:

- `parse_transcript` (`:523-570`) appends a user message only when the line has user text. A line
  with only `tool_result` blocks appends nothing, so `_current_assistant_parts` keeps returning the
  same assistant message for the whole headless run.
- `_set_line_time(messages[-1], line)` then overwrites that message's `createdAt` on every
  assistant line (`:573-584`).
- `_apply_tool_results` sets `resultChars` when a result line matches the call (`:626`). A call
  with no recorded result has no `resultChars`.
- `result` is kept only when `results` is on and the call failed (`:627-628`). It is cut to
  `RESULT_TEXT_MAX = 2000` (`:35`). `results` also adds `rawInput` to each tool part.
- `ClaudeCodeHarness.transcript` (`claude_code.py:477-480`) calls `read_transcript` with defaults.
- No existing test gives a transcript line a `timestamp`, or reads a transcript tool result.

The chat contract (`chat-turn.openapi.json`, `@shadowsongs-hub/chat-contract` 0.18.0) has no schema
for transcript messages or parts, so new part keys do not break wire fidelity.

## Goals / Non-Goals

**Goals:**
- A reader can order and time each step of a headless run.
- `resultChars` is on every tool part.
- A caller can opt in to a capped preview of successful tool results.

**Non-Goals:**
- No change to message grouping or to the message-level `createdAt`.
- No separate completion time on a tool part. The ticket does not ask for one.
- No change to the `ChatHarness.transcript` protocol, the other harnesses or the live event stream.
- No agentic-conductor change. HARN-4632 covers it.

## Decisions

**D1 [planner-decided, H3] Each part carries `createdAt`; messages stay grouped.**
A text or tool part gets `createdAt` when it is created, from the `timestamp` of the line that
created it. The format is the one the message uses: ISO 8601 in UTC. A line with a missing or
invalid `timestamp` leaves the key out, as the message does today. When later text merges into the
previous text part, the part keeps its first time. For a tool part it is the time of the call, and
a result line does not change it.

Split `_set_line_time` so one helper returns the line's time or `None`. Use it for both messages
and parts.

- Name: `createdAt` is already the part-level key for a `compact` part (`service/messages.py:175`).
- Rejected: `at`. It is a second name for the same fact.
- Rejected: one message per turn. It changes the shape that chat readers get after a reload, and
  differs from the grouped message that `service/messages.py` stores.
- Message-level `createdAt` stays the last line's time. It matches the stored assistant message,
  whose `createdAt` is the finish time (`service/messages.py:232-238`).

**D2 [planner-decided, H3] `resultChars` starts at `0` on every tool part.**
Set it when the tool part is created. A matching result line overwrites it, as today. The ticket
asks for it on every tool part, so readers need no missing-key case.

- Rejected: leave it out for an interrupted call. That is the gap the ticket names.
- Rejected: `None`. It would make the field nullable for every reader.

**D3 [planner-decided, H3] The opt-in keyword is `include_non_error_results: bool = False`.**
Add it, keyword-only, to `read_transcript` and `parse_transcript`, and pass it to
`_apply_tool_results`. When on, a non-error result sets `result` on its tool part. The two keywords
are independent:

| `results` | `include_non_error_results` | `result` is on | `rawInput` |
|---|---|---|---|
| off | off | no part | no |
| on | off | failed calls | yes |
| off | on | successful calls | no |
| on | on | every call with a result | yes |

- The name is the one the source idea suggested (HARN-4616).
- Rejected: make `results` cover successful calls. It would change output for its current callers.
- Rejected: an integer preview length. A caller could then lift the cap the ticket asks for.

**D4 [A2] Reuse the `result` key and `RESULT_TEXT_MAX`.**
Per `claude_stream.py:35,627-628`, failed results already use this key and cap. `resultChars` stays
the full length, so a reader knows a preview was cut when `resultChars` is above `len(result)`.

## Reuse

Searched `src` and `tests` for `parse_transcript`, `read_transcript`, `resultChars`,
`RESULT_TEXT_MAX`, `createdAt` and `results=`.

- `RESULT_TEXT_MAX`, `_result_text`: reused as they are.
- `_set_line_time`: refactored so messages and parts share the time parsing.
- `_apply_tool_results`, `_apply_assistant_blocks`: extended.
- `service/messages.py` turn recorder: left as is. It builds parts from live events, not from the
  transcript file.
- Codex, opencode and agy `transcript`: left as is. They return `missing`.

## Risks / Trade-offs

- **R1** A preview can hold sensitive tool output -> it is off by default, and only a direct caller
  of the two functions can turn it on.
- **R2** Default replies grow by one short key per part -> accepted. The ticket needs the times
  without an opt-in.
- **R3** `resultChars: 0` does not tell an empty result from a missing one -> accepted. The
  docstring says so.
