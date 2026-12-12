## Why

HARN-3470 (extract the 3-layer chat backend into chat-engine-py and publish 0.1.0) was split
into three parts. Part 1 (HARN-3470, merged at `0a7abd8`) added Layer 1: the wire events, the
contract projection, the attachment rules and the `ToolEventEnricher` hook. This change is
part 2 (HARN-3471): Layer 2, the harness core that runs one chat turn and turns a CLI's
stream into Layer 1 events.

Today Layer 2 lives in `agentic-conductor` (`src/conductor/chatengine/harness.py`,
`claude_code.py`, `agy.py`, `agy_chat.py`, `agy_usage.py`, `coding_harnesses.py`,
`chat_pricing.py`, and the turn runner in `chat.py`). It is bound to Conductor: the turn spec
carries a Conductor role and payload, the drivers build Conductor MCP servers and guards, and
the parsers call Conductor's tool-card extractors. Other apps cannot run a chat turn without
that code.

## What Changes

- Add `chat_engine.harnesses`: the `ChatHarness` protocol, the driver registry, and the
  harness-neutral types (`HarnessCacheProfile`, `ChatTurnSpec`, `InitVerdict`,
  `HarnessRefusal`, `FailureKind`, `DriverFailure`, `CallBoundary`, `ChatStreamParser`,
  `SurfaceCheck`, `StoredImage`, `HarnessModel`, `ProbeOutcome`, `HarnessProber`,
  `QuotaUsage`). `ChatTurnSpec` drops Conductor's `role` and `payload` and gets neutral
  fields: system prompt, MCP config, allowed tools, strict MCP, extra directories, extra
  arguments and env.
- Add the built-in `claude-code` driver with `ClaudeStreamParser`, its cost meter, its
  transcript reader and its post-turn context probe.
- Add the built-in `agy` driver with `AgyChatParser`, its `.agents/` files, its session
  marker hook, and the `agy usage` quota reader.
- Wire the part-1 `ToolEventEnricher` into both parsers and the Claude transcript reader.
  The default is `NO_ENRICHMENT`.
- Add the probers `ClaudeProber`, `AgyProber` and `OpencodeProber`.
- Add `chat_engine.runner`: `LocalTurnRunner`, a host-native subprocess runner with a
  file-backed detached turn relay (re-attach), process-group supervision, timeout and abort,
  per-turn ceilings, `session_not_found` detection, the init surface check, and token and
  context metering.
- Extend the no-FastAPI import test and the CI import step to the two new packages.
- Update the README's Layer 2 section.

Not in this change: the opencode chat driver (HARN-3468), `LaunchDriver` and the launch
checks, `CodingHarness` and its quota groups, `HostdTurnRunner` and the long-poll transport,
Layer 3, and any release.

## Impact

- Code: new `src/chat_engine/harnesses/` and `src/chat_engine/runner/`, their tests under
  `tests/unit/`, `.github/workflows/ci.yml`, `README.md`. About 29 files.
- Dependencies: none added. The runner uses `asyncio`, `anyio` and `loguru`, which are
  already runtime dependencies.
- APIs: new public modules only. Layer 1 is unchanged.
- Platforms: the runner is POSIX-only (process groups, `/bin/sh`).
- `agentic-conductor` is not edited. Its migration onto this package is HARN-3467.
- No release: the release-please PR stays unmerged. Part 3 publishes 0.1.0.
