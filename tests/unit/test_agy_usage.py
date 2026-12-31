"""The agy usage reader, the quota family and the quota state (design D12)."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from chat_engine.harnesses.agy_usage import (
    AgyQuotaState,
    AgyUsageBucket,
    AgyUsageGroup,
    agy_quota_family,
    agy_quota_state,
    parse_agy_usage,
    quota_state_of,
    read_agy_usage,
    split_agy_effort,
)

CLAUDE_RESET = datetime(2026, 12, 8, 19, 27, 13, tzinfo=UTC)
LATER_RESET = datetime(2026, 12, 10, 8, 0, 0, tzinfo=UTC)


def _bucket(id_: str, window: str, remaining: Any, reset: str | None) -> dict[str, Any]:
    return {
        "id": id_,
        "window": window,
        "remaining_fraction": remaining,
        "reset_time": reset,
    }


def _usage_text(*groups: dict[str, Any]) -> str:
    return json.dumps({"command": {"data": {"groups": list(groups)}}})


CLAUDE_GPT_SPENT = _usage_text(
    {
        "name": "Claude and GPT",
        "description": "Claude and GPT models",
        "buckets": [_bucket("weekly", "weekly", 0, "2026-12-08T19:27:13Z")],
    }
)
GEMINI_LEFT = _usage_text(
    {
        "name": "Gemini",
        "description": "Gemini models",
        "buckets": [_bucket("5h", "5h", 0.4, "2026-12-08T12:00:00Z")],
    }
)
BOTH_WINDOWS_SPENT = _usage_text(
    {
        "name": "Claude and GPT",
        "description": "Claude and GPT models",
        "buckets": [
            _bucket("weekly", "weekly", 0, "2026-12-08T19:27:13Z"),
            _bucket("5h", "5h", 0, "2026-12-10T08:00:00Z"),
        ],
    }
)
DISABLED_NO_RESET = _usage_text(
    {
        "name": "Claude and GPT",
        "description": "Claude and GPT models",
        "buckets": [_bucket("weekly", "weekly", "disabled", None)],
    }
)


class _Runner:
    """A fake agy usage runner: returns a fixed reply, or raises when the reply is an OSError."""

    def __init__(self, stdout: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], **_: Any) -> SimpleNamespace:
        self.calls.append(argv)
        return SimpleNamespace(
            returncode=self.returncode, stdout=self.stdout, stderr=""
        )


@pytest.mark.parametrize(
    ("stdout", "returncode", "model", "exhausted", "resets_at"),
    [
        (CLAUDE_GPT_SPENT, 0, "claude-sonnet-5-5", True, CLAUDE_RESET),
        (CLAUDE_GPT_SPENT, 0, "gpt-6", True, CLAUDE_RESET),
        (GEMINI_LEFT, 0, "gemini-4-neon", False, None),
        (BOTH_WINDOWS_SPENT, 0, "claude-sonnet-5-5", True, LATER_RESET),
        (DISABLED_NO_RESET, 0, "claude-sonnet-5-5", False, None),
        (GEMINI_LEFT, 0, "claude-sonnet-5-5", None, None),
        (CLAUDE_GPT_SPENT, 1, "claude-sonnet-5-5", None, None),
        ("not json", 0, "claude-sonnet-5-5", None, None),
    ],
    ids=[
        "claude-spent",
        "gpt-spent-same-group",
        "gemini-not-spent",
        "two-windows-latest-reset",
        "disabled-no-reset",
        "no-matching-group",
        "exit-status-1",
        "non-json",
    ],
)
def test_agy_quota_state_reads_the_family_spent_state_from_agy_usage(
    stdout: str,
    returncode: int,
    model: str,
    exhausted: bool | None,
    resets_at: datetime | None,
) -> None:
    # TC1: the state of a model's family from the agy usage reply; None when usage gives no answer.
    state = agy_quota_state(model, run=_Runner(stdout, returncode))

    if exhausted is None:
        assert state is None
        return
    assert isinstance(state, AgyQuotaState)
    assert state.exhausted is exhausted
    assert state.resets_at == resets_at


def test_read_agy_usage_never_raises_when_agy_is_missing() -> None:
    # TC1 (runner failure): a missing binary answers None instead of raising.
    def missing(argv: list[str], **_: Any) -> SimpleNamespace:
        raise FileNotFoundError(argv[0])

    assert read_agy_usage(run=missing) is None


@pytest.mark.parametrize(
    "text",
    [
        '{"command": null}',
        '{"command": []}',
        '{"command": "x"}',
        '{"command": {"data": null}}',
        '{"command": {"data": []}}',
        "[]",
        '"text"',
    ],
    ids=[
        "null-command",
        "list-command",
        "str-command",
        "null-data",
        "list-data",
        "list-root",
        "str-root",
    ],
)
def test_parse_agy_usage_returns_none_for_a_non_object_command_level(text: str) -> None:
    # TC1: a usage glitch must read as None, never raise.
    assert parse_agy_usage(text) is None


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gemini-4-neon-low", ("gemini-4-neon", "low")),
        ("claude-sonnet-5-5", ("claude-sonnet-5-5", None)),
        ("some-new-model", ("some-new-model", None)),
    ],
    ids=["effort", "no-effort", "unknown"],
)
def test_split_agy_effort_separates_a_trailing_level(
    model: str, expected: tuple[str, str | None]
) -> None:
    # TC2.
    assert split_agy_effort(model) == expected


@pytest.mark.parametrize(
    ("model", "family"),
    [
        ("gemini-4-neon-low", "gemini"),
        ("gemini-pro-orchestrator", "gemini"),
        ("claude-sonnet-5-5", "claude-gpt"),
        ("gpt-6-high", "claude-gpt"),
        ("some-new-model", "some-new-model"),
    ],
    ids=["gemini-effort", "gemini-pro", "claude", "gpt-effort", "unknown-keeps-own"],
)
def test_agy_quota_family_groups_models_by_their_quota(model: str, family: str) -> None:
    # TC2: Gemini models share one family, Claude and GPT models another, an unknown model its own.
    assert agy_quota_family(model) == family


def _group(*buckets: AgyUsageBucket) -> AgyUsageGroup:
    return AgyUsageGroup(name="g", description="", buckets=buckets)


def test_quota_state_of_a_group_with_no_spent_bucket_is_not_exhausted() -> None:
    # TC3.
    state = quota_state_of(_group(AgyUsageBucket("5h", "5h", 0.4, CLAUDE_RESET)))

    assert state == AgyQuotaState("g", None, None, None, exhausted=False)


def test_quota_state_of_several_spent_buckets_is_the_latest_reset() -> None:
    # TC3.
    state = quota_state_of(
        _group(
            AgyUsageBucket("weekly", "weekly", 0, CLAUDE_RESET),
            AgyUsageBucket("5h", "5h", 0, LATER_RESET),
        )
    )

    assert state.exhausted is True
    assert state.bucket == "5h"
    assert state.resets_at == LATER_RESET


@pytest.mark.parametrize(
    ("raw", "disabled"),
    [
        ({"disabled": True, "remaining_fraction": 1}, True),
        ({"remaining_fraction": "disabled"}, True),
        ({"remaining_fraction": 0.5}, False),
    ],
)
def test_parse_agy_usage_marks_a_disabled_bucket(
    raw: dict[str, Any], disabled: bool
) -> None:
    bucket = {"id": "weekly", "window": "weekly", "reset_time": None, **raw}
    (group,) = parse_agy_usage(
        _usage_text({"name": "Gemini Models", "buckets": [bucket]})
    )
    assert group.buckets[0].disabled is disabled
