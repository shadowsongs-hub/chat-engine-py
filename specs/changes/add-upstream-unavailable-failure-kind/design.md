# Design — add-upstream-unavailable-failure-kind

## Context

Verified on `origin/main` @ `45940a1`.

- `FailureKind(StrEnum)` is at `src/chat_engine/harnesses/base.py:136-144`. Members:
  `START_FAILED`, `QUOTA_EXHAUSTED`, `RATE_LIMITED`, `AUTH_FAILED`. Each has a trailing
  comment that says what the failure means.
- `FailureKind` is exported from `chat_engine.harnesses` (`__init__.py:16,53`).
- `FailureKind` values are not on the chat-turn wire. The only non-driver read is a log line in
  `src/chat_engine/runner/relay.py:387` (`self.failure.kind.value`). The terminal event is built
  from other fields. So the wire contract (AGENTS.md invariant 5) does not change.
- No test file is dedicated to `FailureKind`. `tests/unit/test_harness_base.py` imports it and
  tests `driver_failure`. Other uses are in `test_claude_code.py` and `test_opencode.py`, as
  expected values of driver classification.

## Goals / Non-Goals

**Goals**
- `FailureKind("upstream_unavailable") is FailureKind.UPSTREAM_UNAVAILABLE`.

**Non-Goals**
- Mapping any claude-code, opencode or agy error to the new member.
- Changes to `DriverFailure`, the probers, or any other member.
- Merging the release PR.

## Decisions

### D1 [A] Member name, value and place

`UPSTREAM_UNAVAILABLE = "upstream_unavailable"  # the provider endpoint is down or unreachable`,
added last, after `AUTH_FAILED`. Source: the ticket text gives name and value. The comment and
the lower-snake value copy the existing members (`base.py:139-144`). Last place keeps the
existing member order.

### D2 [A] Test file

Extend `tests/unit/test_harness_base.py` with one test function. Source: the ticket says to
extend an existing `FailureKind` test file. No dedicated file exists. This file already imports
`FailureKind` and covers `base.py`. `test_claude_code.py` and `test_opencode.py` test driver
classification, which this change does not touch.

### D3 [A] No ops work

No Migration Plan. The `feat:` Conventional Commit (AGENTS.md, Code & Testing Conventions) makes
release-please open the release PR on merge with no manual step.

## Reuse

Searched `git grep` on `origin/main` for `FailureKind`, `UPSTREAM`, `upstream_unavailable`.
The change extends the existing `FailureKind` enum (per agent-practices DR3). No other element
overlaps. Nothing new is added beside it.

## Risks / Trade-offs

- A consumer that matches on `FailureKind` exhaustively may see a new value it does not handle.
  No driver produces it in this change, so no running turn returns it.

## Tests

One unit test: the value lookup returns the member. No integration test.
