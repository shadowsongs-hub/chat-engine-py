## Why

A headless run has one user prompt, so `parse_transcript` puts every assistant turn in one message.
That message has one `createdAt`, and each later line overwrites it. A reader cannot tell when a
step ran. A reader also cannot see what a successful tool call returned, only its length.

## What Changes

- Each assistant text part and tool part carries its own `createdAt`.
- Every tool part carries `resultChars`. It is `0` when the transcript has no result for the call.
- `parse_transcript` and `read_transcript` take a new keyword, `include_non_error_results`, off by
  default. When on, a successful tool part carries `result`, cut to 2000 characters.
- Message grouping, the message-level `createdAt` and the `results` keyword do not change.

## Impact

- Code: `src/chat_engine/harnesses/claude_stream.py`.
- Tests: `tests/unit/test_claude_stream.py`.
- API: additive keys on transcript parts, and one additive keyword. Not breaking.
- Consumer: agentic-conductor picks this up with a pin bump after the release (HARN-4632, which
  this item already blocks).
