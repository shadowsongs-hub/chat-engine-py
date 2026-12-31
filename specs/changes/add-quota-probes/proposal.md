# Add zero-token quota probes for agy and codex

## Why

A consumer that schedules agent runs needs the remaining quota of each account before it launches
one. The probers in `chat_engine.harnesses.probers` report login and models only.
`agy_quota_usage` answers for one agy model and drops the windows that still have quota. Nothing
reads the codex quota. Both CLIs can report quota without a model call:

- `agy usage --json` lists every group with its `5h` and `weekly` windows.
- `codex app-server` answers `account/rateLimits/read` over JSON-RPC on stdin and stdout.

HARN-5428 (periodic quota probing in agentic-conductor) waits for this.

## What Changes

- Add the frozen types `QuotaWindowSnapshot`, `QuotaGroupSnapshot` and `QuotaSnapshot`.
- Add `HarnessProber.quota(binary, run) -> QuotaSnapshot | None`, with a default body that returns
  None.
- Implement `AgyProber.quota()` over `read_agy_usage`, and read the `disabled` flag of a bucket.
- Implement `CodexProber.quota()` over a new module `codex_usage.py`, which runs one short-lived
  `codex app-server` child and always ends it.
- `ClaudeProber.quota()` and `OpencodeProber.quota()` return None and run no command.

## Impact

- **Code:** `src/chat_engine/harnesses/` (`base.py`, `__init__.py`, `agy_usage.py`, `probers.py`,
  new `codex_usage.py`).
- **Tests:** `tests/unit/test_probers.py`, `tests/unit/test_agy_usage.py`, new
  `tests/unit/test_codex_usage.py`.
- **Docs:** the Layer 2 API section of `README.md`.
- **Behaviour:** additive. `login()`, `models()` and `agy_quota_usage()` answer as before.
- **Left out:** scheduling, storage, the passive claude capture and account deduplication (all
  HARN-5428), and codex reset credits, spend controls and upsell banners.
