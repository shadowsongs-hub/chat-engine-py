# Design: zero-token quota probes

## Context

Read at `origin/main` @ `73f72bb`.

- `HarnessProber` (`harnesses/base.py`) is a structural `Protocol`. The four built-in probers do
  not inherit from it.
- `ProbeRunner` takes an argv and returns a completed process, or None when it did not finish. It
  has no stdin.
- `read_agy_usage(binary, run)` (`harnesses/agy_usage.py`) takes a `subprocess.run`-compatible
  runner and never raises on a failed command.
- `hash_account_id` (`harnesses/probers.py`) is the only form in which a prober reports an account.

Checked live, read-only, on 2026-12-31:

- **codex-cli 0.180.0.** `initialize`, then `initialized`, then `account/rateLimits/read` answers
  in about 1 second. No thread is started, so no model is called.
  - Notifications such as `remoteControl/status/changed` arrive between the responses.
  - When stdin is closed right after the requests, the server exits 0 **without** the rate-limit
    response. Stdin must stay open until the response arrives.
  - With no login, the response is a JSON-RPC `error`.
  - SIGTERM to the process group ends it with exit 0.
  - On this account `primary` is the **weekly** window (`windowDurationMins` 10080) and
    `secondary` is null. The slot name does not tell the window length.
  - `credits.balance` is a decimal string (`"62500.0000000000"`), and `resetsAt` is Unix seconds.
- **agy.** Two groups, `Gemini Models` and `Claude and GPT models`, each with a `weekly` and a `5h`
  bucket. A window that does not apply has `"disabled": true` with `remaining_fraction` 1 and no
  `reset_time`. The current parser drops `disabled`, so such a window reads as full.

## Goals / Non-Goals

**Goals**

- One normalized quota snapshot for agy and codex, with no model call.
- `quota()` never raises, and leaves no codex process behind.

**Non-Goals**

- Quota for claude and opencode. Consumers observe those passively.
- Any warning threshold (D4), and any decision on whether a run may start.
- `rateLimitReachedType`, `ordinaryUsageAllowed`, `individualLimit`, `rateLimitResetCredits`.

## Decisions

### D1 [planner-decided, H3] The snapshot types

In `base.py`, all `@dataclass(frozen=True)`:

```python
@dataclass(frozen=True)
class QuotaWindowSnapshot:
    window: str                              # "5h", "weekly", ...
    remaining_fraction: float | None         # 0..1; None when disabled or unreadable
    resets_at: datetime | None               # aware UTC
    disabled: bool = False
    status: Literal["allowed", "warning", "exhausted"] | None = None

@dataclass(frozen=True)
class QuotaGroupSnapshot:
    name: str
    windows: tuple[QuotaWindowSnapshot, ...]

@dataclass(frozen=True)
class QuotaSnapshot:
    groups: tuple[QuotaGroupSnapshot, ...]
    source: Literal["probed", "observed"] = "probed"
    credits_balance: str | None = None
    plan_type: str | None = None
    account_key: str | None = None
```

- `credits_balance` keeps the decimal string of the CLI. Rejected: `float`, which loses precision
  and would need a unit decision.
- `status` is per window. Rejected: a second group status, which a consumer can derive.
- `plan_type` is the CLI's string, not a `Literal`: codex adds plan names often.

### D2 [planner-decided, H3] `accountId` is reported as `account_key`, hashed

`account_key` is `hash_account_id(accountId)`. This follows the rule `ProbeOutcome` already states:
"a hashed account identity, never a raw account id or email". It is also the key HARN-5428 stores.
Rejected: a raw `account_id` field, which breaks that rule; and an `account_id` field holding a
hash, which misleads. agy exposes no account, so its key is None.

### D3 [planner-decided, H3] Window labels

- **agy:** the bucket's `window` as printed (`5h`, `weekly`); the bucket `id` when it is empty.
- **codex:** from `windowDurationMins`: 300 is `5h` and 10080 is `weekly`, so both harnesses share
  labels. Another positive value is `<n>d` when it divides by 1440, else `<n>h` when it divides by
  60, else `<n>m`. A missing or non-positive value gives the slot name, `primary` or `secondary`.

Rejected: mapping `primary` to `5h` and `secondary` to `weekly`. The live payload disproves it.

### D4 [planner-decided, H3] How status is derived

- disabled, or `remaining_fraction` None: `status` None.
- `remaining_fraction` 0 or less: `exhausted`, the same test as `_is_spent` in `agy_usage.py`.
- otherwise: `allowed`.

A probe never sets `warning`. The value exists for `observed` snapshots, where the harness itself
reports a warning. Rejected: a threshold such as 20%. Neither CLI gives one, and what counts as
low belongs to the consumer, which has the fraction.

### D5 [planner-decided, H3] The optional method

`HarnessProber.quota()` has a body that returns None. A class that inherits the protocol gets that
default. The four built-in probers do not inherit, so each defines `quota()`; claude and opencode
return None without calling `run`. Rejected: a `getattr` helper like `driver_failure`, since the
ticket names a method on the protocol.

### D6 [planner-decided, H3] Codex runs its own child, not the `ProbeRunner`

The exchange needs stdin held open, and `ProbeRunner` cannot do that. `CodexProber.quota()` accepts
`run` for the shared signature and does not use it; its docstring says so. The work is in a new
module `codex_usage.py`, the counterpart of `agy_usage.py`:

- `parse_codex_quota(result: Any) -> QuotaSnapshot | None` is pure.
- `read_codex_quota(binary: str = "codex", timeout_s: float = 15.0) -> QuotaSnapshot | None` runs
  the child.

The child inherits the environment and working directory, as consumers' `ProbeRunner`s do. Tests
use the `binary` argument as the seam: an executable fake script, so real process cleanup is
observed.

Rejected: widening `ProbeRunner` with stdin, which breaks every consumer's runner; a shell pipeline
with `sleep` to hold stdin, which always waits the full sleep; and an injected `Popen`, which would
mock the cleanup that needs proof.

### D7 The exchange and the cleanup

1. `subprocess.Popen([binary, "app-server"])` with binary, unbuffered pipes for stdin and stdout,
   stderr to `DEVNULL`, and `start_new_session=True` (the pattern of `_spawn_probe` in
   `claude_code.py`). The codex launcher can start a native child, so the group is the unit to end.
2. Send `initialize` (id 0, `clientInfo` name `chat-engine-py` and a version string). Wait for its
   response. Send the `initialized` notification, then `account/rateLimits/read` (id 1). Wait.
3. Read with `selectors` and `os.read` against one monotonic deadline, splitting on newlines. A
   blocking `readline()` cannot honour the deadline.
4. A response is a JSON object with the awaited `id` and no `method`. Skip any other object.
   A line that is not a JSON object, an `error` response, EOF or the deadline gives None.
5. In `finally`: SIGTERM to the group, wait up to 2 seconds, SIGKILL to the group in every case,
   reap the child, close the pipes. Tolerate `ProcessLookupError` and `PermissionError`. The total
   is bounded by `timeout_s` plus the 2 seconds.

The child's exit status is ignored after a good response, because the probe itself ends the child.
An early exit of any status is an EOF, so it gives None.

### D8 [planner-decided, H3] Mapping the codex payload

- Groups come from `rateLimitsByLimitId` when it yields any, else from `rateLimits`. The name is
  `limitName`, else `limitId`, else the map key, else `codex`.
- `remaining_fraction` is `1 - usedPercent / 100`, with `usedPercent` clamped to 0..100 first. A
  bool, a non-number or a non-finite value makes it None.
- `resets_at` is `resetsAt` as aware UTC, or None when it is missing or out of range.
- `credits_balance` and `plan_type` come from `rateLimits`.
- A null or non-object window is skipped, and a group with no window is dropped.
- The result is None when `rateLimits` is not an object, or when there is neither a group nor a
  credits balance. A plan billed only by credits still gives a snapshot.

### D9 [planner-decided, H3] Mapping the agy usage

- `AgyUsageBucket` gains `disabled: bool = False`, true when the JSON `disabled` is true or
  `remaining_fraction` is the string `"disabled"` (the older shape in `test_agy_usage.py`).
- For a disabled bucket the snapshot has `remaining_fraction` None, not the CLI's 1. The parser
  keeps the raw fraction, so `agy_quota_state` does not change.
- Other fractions are clamped to 0..1, a non-finite one is None, and resets are converted to UTC.
- A group with no bucket is dropped, and no group at all gives None.
- `quota()` passes `ProbeRunner` to `read_agy_usage` through a small adapter that ignores the
  keyword arguments and raises `subprocess.SubprocessError` when `run` returns None.
  `read_agy_usage` already turns that into None. The runner's own timeout applies.

### D10 Never raise

Both readers return None on `OSError`, `subprocess.SubprocessError`, `ValueError`, `OverflowError`
and `RecursionError`. The last three cover bad JSON, huge numbers and deep nesting. A programming
error of another type still surfaces in tests.

## Reuse

- `read_agy_usage` / `AgyUsageBucket`: **extended** with `disabled`; the reader is reused as is.
- `hash_account_id`: **refactored**, moved to `base.py` with no change in behaviour. `probers.py`
  imports `codex_usage.py`, so `codex_usage.py` cannot import it from `probers.py`. `probers.py`
  keeps the name importable, so existing imports work.
- `QuotaUsage`, `agy_quota_usage`: **left as is**. They answer for one model at failover time.
- `_spawn_probe` / `_kill_probe_group` in `claude_code.py`: **left as is**, pattern copied. They are
  async, and probers are sync.
- `signal_process_group` in `runner/process.py`: **left as is**. `runner` imports `harnesses`, so
  using it here would reverse the layers.

## Risks

- **R1** `codex app-server` is a changing interface. A changed shape gives None, never an error.
- **R2** `quota()` blocks for up to 17 seconds for codex. The docstring says to call it off the
  event loop, as for the other probes.
- **R3** A consumer that swaps in a fake `ProbeRunner` still starts a real codex child. The
  docstring of `quota()` states it.

## Tests

Unit tests only. The codex tests run a small fake script as the binary, so no integration test is
needed.

## Release

No migration, deploy or restart. The change is additive and ships in the next release-please
release; consumers then raise their pin.
