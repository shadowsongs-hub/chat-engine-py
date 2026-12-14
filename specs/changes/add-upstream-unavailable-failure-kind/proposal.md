# Add FailureKind.UPSTREAM_UNAVAILABLE

## Why

`FailureKind` names the typed failures a chat harness driver maps its errors to. It has no
member for a provider endpoint that is down. A consumer that must tell "provider down" apart
from quota, rate limit or auth failures has no value to use. HARN-3909 asks for the member
only. Mapping any harness error to it is not part of this change.

## What Changes

- `FailureKind` (`src/chat_engine/harnesses/base.py`) gets one new member:
  `UPSTREAM_UNAVAILABLE = "upstream_unavailable"`, with a trailing comment in the style of the
  other members.
- No other member, `DriverFailure`, prober or chat harness classification changes.

Not breaking: the change is additive. No driver returns the new member yet.

## Impact

- Code: `src/chat_engine/harnesses/base.py`.
- Tests: `tests/unit/test_harness_base.py` (one new test).
- Release: the `feat:` commit makes release-please open a minor release PR. The ticket is done
  when that release PR is open. Merging the release PR is not part of this change.
