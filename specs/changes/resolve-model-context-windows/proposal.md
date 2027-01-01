# Proposal: report the model context window for agy, opencode and codex chat turns

## Why

A chat turn's `done` event carries `usage.contextWindow`, and the consuming app shows the
context meter as `contextTokens / contextWindow`. Only the Claude Code harness fills the window,
from the result line's `modelUsage` (`claude_stream.context_window`). The other three harnesses
always send `contextWindow: null`, so their chats show no context meter:

- `AgyChatParser._turn_usage` (`src/chat_engine/harnesses/agy.py:597` @ `02b9ba3`) sets
  `context_tokens` and no window.
- `OpencodeChatParser.turn_usage` (`src/chat_engine/harnesses/opencode.py:288`) sets
  `context_tokens` and no window.
- `CodexChatParser.turn_usage` (`src/chat_engine/harnesses/codex.py:374`) sets neither.

None of these CLIs reports a window in its stream, so the package needs a catalog of the windows
the vendors publish.

## What Changes

- Add `src/chat_engine/harnesses/context_windows.py`, next to `pricing.py`, with
  `context_window_for_model(model, *, harness)`. It normalizes the model id (opencode
  `provider/` prefix and `#variant` suffix, agy effort suffix through `split_agy_effort`,
  `-YYYYMMDD` date suffix) and looks it up in a per-harness catalog of documented windows.
  A model or harness not in the catalog gives None.
- Fill `TurnUsage.context_window` in `AgyChatParser._turn_usage`,
  `OpencodeChatParser.turn_usage` and `CodexChatParser.turn_usage` from the helper.
- Keep agy `context_tokens = input + cache_read` and Claude Code's `modelUsage` window as they
  are.
- Export `context_window_for_model` from `chat_engine.harnesses`.
- Add unit tests for the resolver and extend the three parser usage tests.

## Impact

- Code: one new module, three parsers, the package `__init__`. No wire change: `contextWindow`
  is already in `TurnUsage.to_dict()` and the contract.
- Behaviour: agy, opencode and codex `done` events carry a window for the catalogued models.
  Codex turns still send `contextTokens: null` (its stream gives no per-call context), so the
  app's meter for codex stays empty until a later change fills it.
- Seeds, docs, ops: none.
- Left out: a window for the Claude Code harness from the catalog (`modelUsage` stays the only
  source); reading opencode's runtime catalog (`limit.context`); codex `context_tokens`.
