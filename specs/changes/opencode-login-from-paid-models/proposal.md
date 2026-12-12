## Why

`OpencodeProber.login()` reads only `opencode auth list`. A provider set by an environment
variable or by `opencode.json` has no stored credential, so `auth list` shows no connection and
the probe reports `logged_out`. Yet `opencode api GET /api/model` lists that provider's paid
models, and `opencode run -m` can use them. The operator decided (Inbox, 2026-12-12, O1) that
listed paid models count as logged in.

## What Changes

- `OpencodeProber.login()` reports `logged_in` when `auth list` shows no connection but
  `parse_api_models()` on `opencode api GET /api/model` returns at least one model.
  Free built-in `opencode/*` models (`settings.apiKey == "public"`) still do not count;
  `parse_api_models()` already skips them.
- When `auth list` fails (no finish, non-zero exit, output that is not a JSON list), the probe
  also falls back to the model read. Paid models give `logged_in`; otherwise the original
  `probe_failed` outcome stands.
- A connection in `auth list` still gives `logged_in` with no second command.
- Unit tests in `tests/unit/test_probers.py` for the new paths.

## Impact

- Code: `src/chat_engine/harnesses/probers.py` (`OpencodeProber.login()` and its docstring).
- Tests: `tests/unit/test_probers.py`.
- No public API, type or wire-contract change. `ProbeOutcome` and `HarnessProber` are unchanged.
- Consumers (agentic-conductor) see `logged_in` for env-var and `opencode.json` providers with no
  code change.
