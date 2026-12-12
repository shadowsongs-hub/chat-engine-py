## Context

Verified on `origin/main` @ `850241a` (chat-engine-py):

- `src/chat_engine/harnesses/probers.py:69-94`: `OpencodeProber.login()` runs
  `[binary, "auth", "list", "--standalone", "--format", "json"]`. It returns
  `unknown/probe_failed` when the run returns `None`, exits non-zero, or prints output that is
  not a JSON list. It returns `logged_in/pass` when an entry has a non-empty `connections` list,
  and `logged_out/not_logged_in` ("no OpenCode provider is connected") otherwise.
- `probers.py:96-100`: `OpencodeProber.models()` runs `[binary, "api", "GET", "/api/model"]` and
  returns `parse_api_models(stdout) or None`; `None` on a `None` run or a non-zero exit.
- `probers.py:173`: `parse_api_models()` skips rows with `settings.apiKey == "public"` (the free
  built-in `opencode/*` models) and malformed rows. Malformed JSON gives `()`.
- `base.py:251-284`: `ProbeRunner` returns `CompletedProcess | None`; `HarnessProber.login()`
  never raises. `ProbeOutcome.login` is `logged_in | logged_out | unknown`.
- `tests/unit/test_probers.py`: `test_each_prober_maps_login_output` uses a `_run` fake that
  answers every command with the same stdout, and for `OpencodeProber` asserts that the only
  command run is `auth list`. `test_a_probe_that_did_not_finish_is_a_probe_failure` covers a
  `None` run.
- The prior change `specs/changes/discover-opencode-connected-providers/` (design D1, R2) chose
  `auth list` as the only login signal. The operator's O1 (Inbox, 2026-12-12, quoted in the
  ticket goal) widens it: paid models listed by `/api/model` also mean logged in.

## Goals / Non-Goals

**Goals:**
- `login()` is `logged_in` when `auth list` shows a connection, or when `models()` returns at
  least one (paid) model.
- `login()` is `logged_out` when `auth list` succeeds with no connection and `models()` returns
  `None` (no models, only free models, a failed or unfinished model read).
- An `auth list` failure with no paid models keeps today's `probe_failed` outcome and reason.

**Non-Goals:**
- No change to `parse_api_models()`, `models()`, `ProbeOutcome`, `HarnessProber` or other
  probers.
- No caching between `login()` and `models()`. The prober stays stateless.
- No change in agentic-conductor.

## Decisions

**D1 Order: `auth list` first, the model read only as a fallback** (A1, copies the existing
prober pattern: one command decides when it can, per `probers.py:69-94`). `login()` runs
`auth list` first. A connection returns `logged_in/pass` at once, so the common case runs one
command as today. Only when `auth list` gives no connection, or fails, does `login()` call
`self.models(binary, run)`. Reusing `models()` keeps one place that runs `/api/model` and
applies the free-model rule (per agent-practices DR3).

**D2 [planner-decided, H3] `auth list` fails but paid models are listed → `logged_in/pass`.**
On an `auth list` failure (run returns `None`, non-zero exit, output not JSON, output not a JSON
list), `login()` calls `models()`. A non-empty result returns `logged_in/pass`. A `None` result
returns the original `unknown/probe_failed` outcome with the original reason (for example
`exit status 1`, `login output is not JSON`).
Rejected options:
- *Keep `probe_failed` whatever the models say.* O1 makes listed paid models a sufficient sign
  of login. A positive signal from `/api/model` is more useful than an "unknown" from a broken
  `auth list`, and a consumer would gate a usable harness on a probe glitch.
- *Return `logged_out` when both fail.* That loses the diagnostic: a failed `auth list` is not
  evidence of no login. It would also change an outcome the existing tests pin.

**D3 [planner-decided, H3] `logged_out` reason unchanged.** When `auth list` succeeds with no
connection and `models()` returns `None`, the outcome stays
`logged_out/not_logged_in` with reason `no OpenCode provider is connected`. Rejected: a new
reason text. Nothing reads the text, and the existing message is still true.

**D4 Tests** (per the testing rules in this repo's task header). Add a sequenced fake runner to
`tests/unit/test_probers.py` that answers `auth list` and `api GET /api/model` with separate
results (stdout, exit, or `None`). Move the opencode login cases that now run two commands out
of `test_each_prober_maps_login_output` into one parametrized test, or adjust its
"only `auth list` ran" assertion to hold only for the connected case. Cases:
connected (one command run); no connection + paid models → `pass`; no connection + no models /
only free models / model read fails → `not_logged_in`; `auth list` exit 1, not JSON, not a list,
or `None` + paid models → `pass`; the same failures + no paid models → `probe_failed`.

## Reuse

- `OpencodeProber.models()` and `parse_api_models()` are reused as they are for the fallback
  (D1). Not extended or refactored.
- The `_run` / `_none` fakes in `tests/unit/test_probers.py` are kept; a sequenced fake is added
  beside them because they cannot answer two commands differently.
- Searched `git grep -n "auth list\|api/model\|parse_api_models\|def login" origin/main -- src
  tests`: no other login-from-models logic exists.

## Risks / Trade-offs

- **R1** [A provider listed in `opencode.json` or by env var with a wrong key still lists its
  models, so `login()` reads `logged_in` though a run would fail.] -> Accepted by O1; the
  probe calls no model by design (D12 of the harness core). A run failure surfaces at run time.
- **R2** [The fallback runs a second command, so a probe with no connection takes longer, and a
  timed-out `auth list` can be followed by a timed-out model read.] -> Bounded by the
  `ProbeRunner` timeout the caller sets. The connected case still runs one command.
- **R3** [A consumer that calls both `login()` and `models()` runs `/api/model` twice when
  there is no connection.] -> Accepted; the prober is stateless and the command is local.
