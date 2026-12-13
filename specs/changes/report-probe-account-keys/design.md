# Design — report-probe-account-keys

## Context

Verified on `origin/main` @ `e491780` and on the planning host.

- `ProbeOutcome` (`src/chat_engine/harnesses/base.py:262-271`) is a frozen dataclass with
  `login`, `result` and `reason`. `HarnessProber.login()` returns it. It is exported from
  `chat_engine.harnesses`. It is not part of the chat-turn wire contract.
- `ClaudeProber.login()` (`probers.py`) runs `claude auth status --json` and reads only
  `loggedIn`.
- `claude auth status --json` (Claude Code 2.1.319) prints a JSON object with the keys
  `loggedIn, authMethod, apiProvider, analyticsDisabled, projectsDirectory, configDirectory,
  loginExpiresAt, email, orgId, orgName, subscriptionType, storedClaudeAiLogin, planTier`.
  `orgId` and `email` are strings.
- `OpencodeProber._login_from_auth_list()` runs `opencode auth list --standalone --format json`
  and reads only whether any entry has a non-empty `connections` list. When that finds no
  connection, `login()` falls back to `opencode api GET /api/model`.
- `opencode auth list` (opencode v2.5.1) prints a list of
  `{"id", "name", "connections": [...]}`. Shapes seen on the planning host (values withheld):
  - `opencode-go`: `{"type": "credential", "method": "key", "id": "cred_…", "label": …}`,
    and `label` equals the provider `name`.
  - `google-ai-plan`: `{"type": "credential", "method": "oauth", "id": "cred_…", "label": …}`,
    and `label` is the signed-in account's email (contains `@`, differs from `name`).
  - `typesafe`: `{"type": "env", "name": …}`, with no `label` and no `id`.
- `opencode api GET /api/provider` lists `id, integrationID, name, activation, package,
  settings.baseURL`. No account field. `opencode auth` has only `list`, `login`, `logout`.
- `agy --help` lists no auth, status or account command. `agy models` prints `<id>\t<label>`
  lines only.

## Goals / Non-Goals

**Goals**
- Each prober's `login()` reports a hashed account key when its CLI output names an account.
- No raw `orgId`, email or other account id appears in any returned value, `repr` included.
- Missing account data leaves `login`, `result` and `reason` as they are today.

**Non-Goals**
- How the conductor groups hosts or falls back to `host:<host_id>` (agentic-conductor).
- Reading credential files or calling a provider API to find an account. The probe stays on
  the commands it already runs (design D12 of extract-chat-harness-core: local commands only).
- Account keys from `models()` or from usage probes.

## Decisions

### D1 [planner-decided, H3] Two optional fields on `ProbeOutcome`

Add, after `reason`:

```python
account_key: str | None = None
provider_account_keys: tuple[tuple[str, str], ...] = ()
```

`account_key` is the harness's single account (claude). `provider_account_keys` holds
`(provider_id, key)` pairs, sorted by `provider_id`, one per provider (opencode). The consumer
reads it with `dict(outcome.provider_account_keys)`. Docstring names both and the hash form.

Rejected:
- A `dict[str, str]` field. The dataclass is frozen and gets `__hash__`. A dict field makes
  `hash(outcome)` raise. The repo already uses tuples for collections on frozen carriers
  (`HarnessModel.efforts`).
- One mapping for all harnesses, with claude under a made-up key such as `anthropic`. It
  invents a provider name the claude CLI does not print. The ticket names `account_key` for
  claude and a per-provider key for opencode.
- A tuple of a new `AccountKey` dataclass. More public types for the same data.

### D2 [A] The hash

`hash_account_id(raw: str) -> str` in `probers.py` returns
`hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]`. Source: the ticket text and the
HARN-3860 operator ruling (hash only, first 16 hex characters). Every key in both fields comes
from this helper.

### D3 [A] Claude reads `orgId`

When `loggedIn is True` and `orgId` is a non-empty string, `account_key =
hash_account_id(orgId)`. Otherwise `account_key` is None. `email` is never read. A logged-out
or failed probe sets no key. Source: the ticket text and the verified output shape (Context).

### D4 [planner-decided, H3] Opencode account id is the connection `label` of an OAuth-style login

For each `auth list` entry with a non-empty `connections` list, a connection names an account
when its `label` is a non-empty string that differs from the entry's `name` and `id`. That is
the OAuth case, where `label` is the account email. The provider's key is
`hash_account_id(label)`, keyed by the entry `id`.

A provider gets no key when no connection names an account (an API key connection, whose
`label` is the provider name, or an `env` connection, which has no `label`), or when its
connections name more than one distinct account (it is not clear which one runs).

Keys come only from the `auth list` success path. When `login()` reaches `logged_in` through
the `/api/model` fallback, `provider_account_keys` is empty. When the fallback is not taken
and `auth list` gave `logged_out` or `probe_failed`, the outcome is returned unchanged.

Rejected:
- The connection `id` (`cred_…`). It is the local credential store id. Two hosts on one
  subscription have different ids, so they would never share a group, and the key would
  claim an account it does not name.
- Hashing the stored API key. `auth list` does not print it, and reading the credential file
  breaks the local-commands-only probe rule (Non-Goals).

### D5 [A] Agy reports no key

`AgyProber.login()` leaves both fields empty. Source: `agy --help` and `agy models` expose no
account scope (Context). The ticket says the consumer falls back to `host:<host_id>`.

### D6 [A] Missing data is not a failure

No new `reason` text and no change to `login` or `result` when account data is absent,
malformed or ambiguous. Source: the ticket text.

## Reuse

Searched `git grep -n "hashlib\|sha256\|account" origin/main -- src`: no hash helper and no
account parser exist. `ClaudeProber` already parses the `claude auth status --json` payload and
`_login_from_auth_list` already parses the `auth list` list. Both are extended in place, with
no second parse of the same output. `ProbeOutcome` is extended, not replaced.

## Tests

Unit tests only (no integration test: the behaviour is a parse of fixed command output).
Extend `tests/unit/test_probers.py` with parametrize rows where the existing login table fits;
add one test function per prober only for the key assertions.

## Risks / Trade-offs

- **R1** A Claude Team or Enterprise org shares one `orgId` across seats, so two hosts on
  different seats of one org share a key. -> The ticket and the HARN-3860 ruling chose `orgId`.
  The consumer may over-group such hosts, which is today's behaviour for every host.
- **R2** An opencode API key provider (for example `opencode-go`) reports no key. -> The
  consumer falls back to `host:<host_id>` for it. Same as agy.
- **R3** The `label` meaning of `auth list` is not a documented contract. -> Seen on v2.5.1. If
  a future opencode puts the provider name or another non-account text in `label`, the
  differs-from-`name` and differs-from-`id` checks fail closed to no key in the common case.
- **R4** A 16-hex (64-bit) truncated hash of an email can be matched by someone who already
  holds a candidate email. -> Accepted by the HARN-3860 ruling. The key is not shown to users.

## Migration Plan

No deploy, restart or data migration in this repo.

1. After this PR merges, release-please opens a release PR for the next minor version
   (0.3.0, from the `feat:` commit). Merge it and check the wheel is published. Declared as a
   separate ticket, blocked by HARN-3867, the same pattern as HARN-3557 (merge the 0.2.0
   release PR).
2. agentic-conductor pins the new version and reads the fields. That is conductor work under
   HARN-3860, not a prerequisite of this change.

Rollback: revert the commit. Both fields have empty defaults, so no consumer breaks.

## Open Questions

None.
