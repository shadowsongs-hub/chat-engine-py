## Why

Apps on `chat-engine-py` can run chat turns on claude-code, agy and opencode, but not on the
OpenAI Codex CLI. Epic HARN-4330 adds native Codex support. This change is its first part: the
package-side driver, prober and pricing. The consuming app wires them in a later part.

## What Changes

- New `codex` chat driver: `CodexChatHarness` and `CodexChatParser` in
  `src/chat_engine/harnesses/codex.py`.
  - A turn is one `codex exec --json` process. A resumed turn is `codex exec resume <id> --json`.
  - Every turn passes `--dangerously-bypass-approvals-and-sandbox` and
    `--dangerously-bypass-hook-trust`. The app's guard runs as a Codex `PreToolUse` hook.
  - The turn's config (instructions, MCP servers, hooks, effort) goes in `-c` overrides, with
    `--ignore-user-config`. The user's `~/.codex/config.toml` is never read or written, and
    auth still comes from `CODEX_HOME`.
  - The parser maps the Codex JSONL events to the package's `ChatEvent`s, a `CallBoundary`,
    the turn's `TurnUsage` and the thread id.
  - Quota, rate-limit, auth and capacity errors become a typed `DriverFailure`.
- New `CodexProber` in `src/chat_engine/harnesses/probers.py`:
  - the login check runs `codex login status`;
  - the model list parses `codex debug models`, keeping `visibility == "list"` models and
    filtering their efforts to `EFFORT_LEVELS`.
- Codex list prices in `src/chat_engine/harnesses/pricing.py`. A model with no price costs
  `None`.
- New registry id `CODEX_HARNESS = "codex"`, exported and loaded lazily like the other drivers.
- Unit tests with mocked processes and recorded JSONL lines. No live Codex call.

## Impact

- Code: `src/chat_engine/harnesses/{codex,probers,pricing,registry,__init__}.py`, `README.md`.
- Tests: new `tests/unit/test_codex.py`; extended `tests/unit/test_probers.py` and
  `tests/unit/test_harness_base.py`.
- Public API: new names only (`CODEX_HARNESS`, `CodexChatHarness`, `CodexChatParser`,
  `CodexProber`, `CODEX_PRICES`, `codex_turn_cost`). Nothing existing changes.
- Wire contract: unchanged. The driver emits the existing event types only.
- Dependencies: none added. The `codex` binary is a host tool, like `opencode` and `agy`.
- Release: a `feat:` commit. release-please opens the minor release PR.
