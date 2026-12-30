## Context

Checked on `chat-engine-py` `origin/main` @ `cdd37ab` and `shadowsongs-hub/ui` `origin/main` @ `9b7e191`.

- `project()` (`src/chat_engine/contract.py:28`) builds each contract event from named keys.
  For `tool` it keeps `path`, `input` and `card`. For `tool_result` it keeps `type`, `id` and `isError`.
- `project()` runs on every line of the contract stream (`src/chat_engine/fastapi/routes.py:214`).
- `resultChars` is a core key of `ToolResultEvent` (`events.py:163`). The claude, agy, codex and
  opencode harnesses all set it. `inputText` and `resultText` arrive only through an app's
  enricher `extra`. No code in this package builds them.
- `agentic-conductor` already sends them that way, redacted and capped
  (`src/conductor/chatengine/tool_enricher.py:201-246`, `tool_preview.py`).
- Contract schema 1.7.0 sets `additionalProperties: false` on `ToolEvent` and `ToolResultEvent`,
  and has none of the four fields (`packages/chat-contract/chat-turn.openapi.json:463-489`).
- npm has chat-contract 0.18.0 (pinned in `conformance/package.json`) and 0.19.0. Both are 1.7.0.
- The conformance suite validates every stream line against the schema in the installed package.
  CI runs it in the `chat-conformance` job.

**Operator decision (2026-12-30):** contract first. A `ui` ticket adds the optional fields and
they are released. This change then moves the pin and passes the fields through. This follows
`AGENTS.md` invariant 5 and replaces D5 of `extract-chat-wire-contract` for these four fields.

## Goals / Non-Goals

**Goals:**
- Live contract events carry the four fields when the event has them with the right type.
- The shapes conform to the published contract, and CI proves it.

**Non-Goals:**
- No contract edit here. The `ui` ticket owns the schema.
- No redaction or length cap in this package (D3).
- No new field on `ToolEvent` or `ToolResultEvent`. The enricher `extra` already carries them.
- No consumer upgrade. `agentic-conductor` and other apps take the release in their own change.

## Decisions

### D1 [A2] Start only when the contract release is on npm

Per the operator decision. The `ui` tickets block this one, so the build starts after both close.
The npm version is not fixed yet: release-please has an open release PR for 0.20.0, and the
contract change lands in that version or a later one. Task 1.1 therefore finds the version by
its schema, not by a number written here. If no published version has schema 1.8.0, the builder
stops and reports it. It does not go on to the later tasks.

The schema version is 1.8.0 because the contract's rule makes an added optional field a minor
change (`packages/chat-contract/README.md`, "Version rule").

### D2 [planner-decided, H3] Keep each field by exact type, drop it otherwise

| Event | Key | Kept when |
|---|---|---|
| `tool` | `inputText` | `str` |
| `tool_result` | `inputText` | `str` |
| `tool_result` | `resultText` | `str` |
| `tool_result` | `resultChars` | `int`, and not `bool` |

- This copies how `path` and `commitSha` are handled in the same function.
- `bool` is a subclass of `int` in Python. JSON `true` is not an integer in the schema, so it must
  be dropped.
- An empty string and `0` are valid values and are kept.
- Rejected: convert a wrong value to `""` or `0`. That reports a preview or a size that was never sent.
- Rejected: pass every `extra` key through. The schema refuses unknown keys.

### D3 [planner-decided, H3] The app redacts; `project()` does not

`project()` passes the text as it is. The app that puts `inputText` or `resultText` in `extra`
must redact and cap it first, as `agentic-conductor` does. The `project()` docstring says so.

- Rejected: redact or cap here. The package does not know an app's secrets or limits, and a second
  cap would make the live text differ from the text after a reload.

### D4 [planner-decided, H3] The scripted tool scenario sends the four fields

`_tool` in `service/conformance.py` adds `inputText` to its `tool` event, and `inputText`,
`resultText` and `resultChars` to its `tool_result` event. The existing CI job then checks the
projected fields against the real schema. Without this, the suite passes whether or not the
contract allows them. Values are fixed sample text, and `resultChars` is the length of `resultText`.

- Rejected: a schema check in the unit tests. It needs the npm package in the unit job.

### D5 Tests: extend the two existing tables

- `PROJECTION_CASES` gets the pass-through cases.
- `test_project_drops_a_tool_key_that_does_not_have_the_contract_shape` gets an event-kind
  parameter and the wrong-type cases.
- No new test function and no new integration test. The existing `tests/conformance` suite runs in
  the CI `chat-conformance` job; only its expected schema version changes.

## Reuse

Searched `inputText`, `resultText`, `resultChars`, `project(` and `1.7.0` in `src`, `tests` and `README.md`.

- `project()`: extended in place.
- `ToolEvent.extra`, `ToolResultEvent.extra` and `result_chars`: left as they are.
- `_result_text` and `RESULT_TEXT_MAX` in `claude_stream.py`: left as they are. They serve transcripts.
- `ConformanceSource` `_tool` scenario: extended in place.

## Risks / Trade-offs

- **R1** A consumer whose own conformance run uses schema 1.7.0 fails once it takes this release,
  because harness events carry `resultChars` -> say so in the PR body; the consumer moves its
  chat-contract version in the same change. `agentic-conductor` pins 0.19.0 today.
- **R2** An app that puts unredacted text in `extra` now sends it to contract clients -> the D3
  docstring states the duty. The one known producer already redacts.
- **R3** The `ui` ticket ships different names or types -> task 1.1 compares the published schema
  with the D2 table and stops on a difference.
