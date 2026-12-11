## Why

`chat-engine-py` has two chat drivers, `claude-code` and `agy`. It has an `OpencodeProber`
for the login and model checks, but no driver that runs a chat turn on opencode. An app that
picks opencode on OpenCode Go therefore cannot chat. HARN-3556 is the task of feature HARN-3468
(chat-engine-py harness work, epic HARN-3466) that adds the driver.

## What Changes

- Add `src/chat_engine/harnesses/opencode.py`: `OpencodeChatHarness`, which conforms to
  `chat_engine.harnesses.ChatHarness`, and its stream parser `OpencodeChatParser`.
  - One turn is one `opencode --standalone run --format json` process. The message goes on
    stdin. The next turn resumes with `--session <id>`.
  - The per-turn opencode config goes in the env (`OPENCODE_CONFIG_CONTENT`), not in a file
    and not in argv: the system prompt as the agent prompt, the app's MCP servers, and a
    deny-all permission rule that turns off every built-in tool and allows only the app's MCP
    servers.
  - The parser maps opencode's JSON lines to canonical chat events (meta, text, tool,
    tool result, done), sums token usage per model step, and marks each step as a call
    boundary for the per-turn ceilings.
  - Typed failures (auth, quota, rate limit) from opencode's error lines.
  - A compact turn, an image turn and a turn with a `pre_tool_command` are refused before
    anything is spawned.
- Register the driver: `OPENCODE_HARNESS = "opencode"` in `chat_engine.harnesses.registry`,
  exported from `chat_engine.harnesses`, and loaded in `_load_builtin_drivers`.
- Unit tests with fake opencode streams; no process is started.
- A live smoke check on the dev host against the real `opencode` binary and the OpenCode Go
  account: a fresh turn, an MCP tool call, a session resume and an abort. The evidence goes in
  the pull request body.

## Impact

- New module `chat_engine.harnesses.opencode`; `registry.py` and `harnesses/__init__.py` gain
  the `opencode` id. No change to the runner, the service, the wire contract or any public type.
- `chat_harness_names()` lists `opencode` after the change. An app that already uses
  `claude-code` or `agy` sees no change.
- No new runtime dependency. The driver needs the `opencode` binary (2.4.x) on the host only at
  run time.
- Out of scope: the release (HARN-3557, merge the 0.2.0 release PR) and Conductor's
  `OpencodeLaunchDriver` in agentic-conductor.
