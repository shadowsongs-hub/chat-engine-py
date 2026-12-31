# Tasks: zero-token quota probes

Write the listed test cases before the code of each task.

## 1. Types and protocol

- [ ] 1.1 In `src/chat_engine/harnesses/base.py`, add `QuotaWindowSnapshot`, `QuotaGroupSnapshot`
      and `QuotaSnapshot` as design D1 gives them, with docstrings for `disabled`, `status`,
      `source` and `account_key`.
      Validation: `uv run mypy src`.
- [ ] 1.2 In `base.py`, add `HarnessProber.quota(self, binary: str, run: ProbeRunner) ->
      QuotaSnapshot | None` with a body that returns None (design D5). The docstring says it calls
      no model, never raises, may block, and that a prober may start its own child (R2, R3).
      Validation: `uv run mypy src`.
- [ ] 1.3 Move `hash_account_id` to `base.py` and keep it importable from `probers.py` (design
      Reuse). Export the three snapshot types from `harnesses/__init__.py`.
      Validation: `uv run pytest tests/unit/test_probers.py tests/unit/test_harness_base.py`.

## 2. agy, claude and opencode

- [ ] 2.1 In `src/chat_engine/harnesses/agy_usage.py`, add `disabled: bool = False` as the last
      field of `AgyUsageBucket` and read it (design D9). Correct the class docstring, which says
      the fraction is None when disabled.
      - TC1: `parse_agy_usage` on a bucket with `"disabled": true, "remaining_fraction": 1`, and on
        one with `"remaining_fraction": "disabled"` → `disabled` is True for both.
      - Unchanged spent state: covered by
        `test_agy_quota_state_reads_the_family_spent_state_from_agy_usage`.
- [ ] 2.2 Implement `AgyProber.quota()` in `src/chat_engine/harnesses/probers.py` (design D3, D4,
      D9, D10).
      - TC1: `AgyProber().quota("agy", run)` with two groups shaped like the live output (Gemini
        weekly 0.68 and 5h 0.82; Claude and GPT weekly 0 and 5h disabled with fraction 1) → both
        groups in order, labels `weekly` and `5h`, statuses `allowed`, `allowed`, `exhausted` and
        None, the disabled fraction None, resets aware UTC, `source` `probed`, `account_key` None;
        the command run is `agy usage --json`.
      - TC2 (parametrized): `run` returns None; exit status 1; non-JSON text; `groups` empty;
        a fraction that is a 400-digit integer → None, no exception.
- [ ] 2.3 Add `quota()` to `ClaudeProber` and `OpencodeProber`, returning None (design D5).
      - TC1 (parametrized over both): `quota(binary, run)` with a `run` that records its calls →
        None, and no command was run.

## 3. codex

- [ ] 3.1 Create `src/chat_engine/harnesses/codex_usage.py` with `parse_codex_quota` (design D3,
      D4, D8, D10). Test in new `tests/unit/test_codex_usage.py`.
      - TC1: the live shape (`primary` 12% used, 10080 minutes, `secondary` null, credits balance
        `"62500.0000000000"`, plan `pro`, an `accountId`) → one group `codex` with one `weekly`
        window, fraction about 0.88, `allowed`, UTC reset, the balance and plan as given,
        `account_key == hash_account_id(accountId)`, and no raw id in `repr(snapshot)`.
      - TC2: two entries in `rateLimitsByLimitId`, one with a `limitName`, with 300 and 10080
        minute windows and one at 100% → two named groups, labels `5h` and `weekly`, the spent
        window `exhausted` with fraction 0.
      - TC3 (parametrized): duration 1440, 120, 45 and null in `primary` → `1d`, `2h`, `45m`,
        `primary`.
      - TC4 (parametrized): `usedPercent` 130, true, `"12"` and NaN → fraction 0, None, None, None.
        An out-of-range `resetsAt` → `resets_at` None.
      - TC5 (parametrized): None, a list, no `rateLimits`, `rateLimits` a list, no window and no
        credits → None. No window but a credits balance → a snapshot with no groups.
- [ ] 3.2 Add `read_codex_quota(binary, timeout_s)` to `codex_usage.py` (design D6, D7, D10). The
      tests write an executable fake script to `tmp_path` that starts with a `sys.executable`
      shebang, records its pid, and takes its behaviour from the script text.
      - TC1: the fake answers `initialize`, sends a notification, then answers the rate-limit read
        only after it has received `initialized`, and exits early if stdin closes → the parsed
        snapshot is returned, and the recorded pid no longer exists.
      - TC2: the fake ignores SIGTERM and never answers, `timeout_s=0.5` → None within a few
        seconds, and the recorded pid no longer exists.
      - TC3 (parametrized): exits 1 at once; prints a non-JSON line; answers with a JSON-RPC
        `error` → None, and the recorded pid no longer exists.
      - TC4: a binary path that does not exist → None.
- [ ] 3.3 Implement `CodexProber.quota()` in `probers.py` over `read_codex_quota`. The docstring
      says `run` is not used, and why (design D6).
      - TC1: `CodexProber().quota(<fake binary>, run)` with the answering fake of 3.2 → the
        snapshot, and `run` was not called.

## 4. Docs and checks

- [ ] 4.1 In the Layer 2 API section of `README.md`, add the three types to the neutral types, and
      say that `AgyProber` and `CodexProber` have a zero-token `quota()` while claude and opencode
      return None. Use no ticket id, host name or account value outside `specs/`.
      Validation: read the rendered section.
- [ ] 4.2 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`; all pass.
- [ ] 4.3 On a host with codex and agy signed in, call `AgyProber().quota` and
      `CodexProber().quota` once and check that both return a snapshot and that no
      `codex app-server` process started by the probe remains. Put the result in the PR body with
      no account value. When no signed-in CLI is available, say so in the PR body instead.
