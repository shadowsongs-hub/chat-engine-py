## Why

Coding Chat shows a tool call's input and result only after a reload. The live contract stream
drops them, because `project()` keeps only the keys that chat contract 1.7.0 allows. The
operator chose to extend the contract first, then pass the fields through here.

## What Changes

- Move the `conformance/` pin to the first `@shadowsongs-hub/chat-contract` release that carries
  schema 1.8.0, and expect schema 1.8.0 in the conformance test.
- `project()` keeps an optional string `inputText` on `tool` events.
- `project()` keeps an optional string `inputText`, string `resultText` and integer `resultChars`
  on `tool_result` events. It drops a value of the wrong type.
- The scripted `conformance:tool` scenario sends the four fields, so CI checks them against the
  published schema.

## Impact

- Code: `src/chat_engine/contract.py`, `src/chat_engine/service/conformance.py`, version text in
  `src/chat_engine/events.py` and `README.md`.
- Tests: `tests/unit/test_contract.py`, `tests/conformance/test_chat_conformance.py`.
- Dependency: a `shadowsongs-hub/ui` ticket adds the fields to the contract, and its release must
  be on npm before this change is built.
- Consumers: every backend that takes this version sends `resultChars` on its contract stream. A
  consumer that validates against schema 1.7.0 must move to 1.8.0 in the same change.
