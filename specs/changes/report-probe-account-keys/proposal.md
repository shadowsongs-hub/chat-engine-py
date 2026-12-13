# Report a hashed account key from the harness probers

## Why

The conductor holds one quota group for every host at once. One spent Claude subscription
therefore blocks hosts that run on a different subscription. The conductor needs each host's
harness probe to say which account the harness runs on, so it can group hosts by account
(HARN-3860, the parent ticket on per-account quota groups). Operator rulings on HARN-3860
(2026-12-13): the probers stay in chat-engine-py, and the account identity is kept only as a hash.

## What Changes

- `ProbeOutcome` (`src/chat_engine/harnesses/base.py`) gets two optional fields with empty
  defaults: `account_key: str | None` and `provider_account_keys: tuple[tuple[str, str], ...]`.
- A new helper `hash_account_id(raw)` returns the first 16 hex characters of
  `sha256(raw)`. No raw account id or email is stored or returned.
- `ClaudeProber.login()` sets `account_key` from the `orgId` of `claude auth status --json`.
- `OpencodeProber.login()` sets one hashed key per connected provider that shows an account in
  `opencode auth list`, keyed by provider id (for example `google-ai-plan`).
- `AgyProber.login()` reports no key. The consumer falls back to `host:<host_id>`.
- Missing account data is not a probe failure. `login` and `result` do not change.

Not breaking: both fields default to empty, so existing callers and tests keep working.

## Impact

- Code: `src/chat_engine/harnesses/base.py`, `src/chat_engine/harnesses/probers.py`.
- Tests: `tests/unit/test_probers.py`.
- Consumer: agentic-conductor reads the new fields after it pins the release. That work is in
  the conductor repo, not in this change.
- Release: the `feat:` commit makes release-please open a minor release PR (0.3.0). Merging it
  is declared as a separate ticket (design, Migration Plan).
