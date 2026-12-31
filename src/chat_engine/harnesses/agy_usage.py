"""agy quota: the quota family of an agy model and the reading of ``agy usage --json``.

agy meters quota per model group, not per model: every Claude and GPT model shares one quota and
every Gemini model another. ``agy_quota_family`` maps a model id to its family by prefix, and
``agy_quota_state`` reads ``agy usage --json`` to tell whether that family is spent and when it
resets.

The reader never raises. When ``agy`` is missing, fails, times out or prints a shape it does not
know, it answers None and the callers fall back to their own rules.
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from chat_engine.harnesses.base import EFFORT_LEVELS

AGY_BINARY = "agy"
#: The seconds ``agy usage --json`` may run before the read gives up.
USAGE_TIMEOUT_S = 30
#: The family of every Gemini model.
GEMINI_FAMILY = "gemini"
#: The family of every Claude and GPT model.
CLAUDE_GPT_FAMILY = "claude-gpt"
#: The model-id prefixes of each family, and the words a usage group names it by.
_FAMILY_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (GEMINI_FAMILY, ("gemini-",)),
    (CLAUDE_GPT_FAMILY, ("claude-", "gpt-")),
)
_FAMILY_KEYWORDS: dict[str, tuple[str, ...]] = {
    GEMINI_FAMILY: ("gemini",),
    CLAUDE_GPT_FAMILY: ("claude", "gpt"),
}


def split_agy_effort(model_id: str) -> tuple[str, str | None]:
    """The base model and the effort an agy model id ends with, or ``(model_id, None)``.

    ``agy models`` lists one id per level, such as ``gemini-4-neon-low``, and agy also takes the
    base with ``--effort`` (``--model gemini-4-neon --effort low``).
    """
    base, _, suffix = model_id.rpartition("-")
    if base and suffix in EFFORT_LEVELS:
        return base, suffix
    return model_id, None


def agy_quota_family(model_id: str) -> str:
    """The quota family of an agy model id: ``gemini``, ``claude-gpt`` or its own base id.

    An unknown base keeps its own family, so a new agy model never joins a family by mistake.
    """
    base, _ = split_agy_effort(model_id)
    for family, prefixes in _FAMILY_PREFIXES:
        if base.startswith(prefixes):
            return family
    return base


@dataclass(frozen=True)
class AgyUsageBucket:
    """One quota window of a group.

    ``remaining_fraction`` is the CLI's own value, or None when unreadable. A disabled bucket keeps
    the CLI's fraction (1 in the live output), so ``disabled`` is the field that tells it apart.
    """

    id: str
    window: str
    remaining_fraction: float | None
    reset_time: datetime | None
    disabled: bool = False


@dataclass(frozen=True)
class AgyUsageGroup:
    """One agy quota group: its name, its description (the models it lists) and its buckets."""

    name: str
    description: str
    buckets: tuple[AgyUsageBucket, ...]


@dataclass(frozen=True)
class AgyQuotaState:
    """What ``agy usage`` says about one family.

    ``bucket`` is the latest-resetting spent bucket when ``exhausted``, else None. ``resets_at`` is
    the latest reset among the spent buckets, None when none reports one.
    """

    group: str
    bucket: str | None
    window: str | None
    resets_at: datetime | None
    exhausted: bool


#: The runner signature: ``subprocess.run``-compatible, so a test passes a fake.
UsageRunner = Callable[..., subprocess.CompletedProcess[str]]


def _as_fraction(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _as_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _parse_bucket(raw: Any) -> AgyUsageBucket | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    window = raw.get("window")
    fraction = raw.get("remaining_fraction")
    return AgyUsageBucket(
        id=raw["id"],
        window=window if isinstance(window, str) else "",
        remaining_fraction=_as_fraction(fraction),
        reset_time=_as_time(raw.get("reset_time")),
        disabled=raw.get("disabled") is True or fraction == "disabled",
    )


def _parse_group(raw: Any) -> AgyUsageGroup | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        return None
    raw_buckets = raw.get("buckets")
    if not isinstance(raw_buckets, list):
        return None
    buckets = tuple(b for b in map(_parse_bucket, raw_buckets) if b is not None)
    description = raw.get("description")
    return AgyUsageGroup(
        name=raw["name"],
        description=description if isinstance(description, str) else "",
        buckets=buckets,
    )


def parse_agy_usage(text: str) -> tuple[AgyUsageGroup, ...] | None:
    """The groups of ``agy usage --json`` text, or None when the text is not that shape.

    A malformed group is dropped, not fatal.
    """
    try:
        document = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    command = document.get("command", {})
    if not isinstance(command, dict):
        return None
    data = command.get("data")
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return None
    return tuple(g for g in map(_parse_group, groups) if g is not None)


def read_agy_usage(
    binary: str = AGY_BINARY, run: UsageRunner = subprocess.run
) -> tuple[AgyUsageGroup, ...] | None:
    """Run ``agy usage --json`` and parse it. None when it fails, times out or is not that shape."""
    try:
        completed = run(
            [binary, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=USAGE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return parse_agy_usage(completed.stdout)


def usage_group_for(
    groups: tuple[AgyUsageGroup, ...], model_id: str
) -> AgyUsageGroup | None:
    """The first group that names the model's family, or None when no group does."""
    family = agy_quota_family(model_id)
    keywords = _FAMILY_KEYWORDS.get(family, (split_agy_effort(model_id)[0],))
    for group in groups:
        text = f"{group.name} {group.description}".lower()
        if any(keyword in text for keyword in keywords):
            return group
    return None


def _is_spent(bucket: AgyUsageBucket) -> bool:
    return bucket.remaining_fraction is not None and bucket.remaining_fraction <= 0


_EPOCH = datetime.min.replace(tzinfo=UTC)


def _latest_spent(buckets: tuple[AgyUsageBucket, ...]) -> AgyUsageBucket | None:
    """The spent bucket that resets last. A spent bucket with no reset counts as the earliest."""
    spent = [b for b in buckets if _is_spent(b)]
    if not spent:
        return None
    return max(spent, key=lambda b: (b.reset_time is not None, b.reset_time or _EPOCH))


def quota_state_of(group: AgyUsageGroup) -> AgyQuotaState:
    """The state of one matched group: spent when any bucket is at 0 remaining."""
    latest = _latest_spent(group.buckets)
    if latest is None:
        return AgyQuotaState(group.name, None, None, None, exhausted=False)
    resets = [b.reset_time for b in group.buckets if _is_spent(b) and b.reset_time]
    resets_at = max(resets) if resets else None
    return AgyQuotaState(
        group=group.name,
        bucket=latest.id,
        window=latest.window,
        resets_at=resets_at,
        exhausted=True,
    )


def agy_quota_state(
    model_id: str, run: UsageRunner = subprocess.run
) -> AgyQuotaState | None:
    """The quota state of a model's family, or None when usage fails or no group matches."""
    groups = read_agy_usage(run=run)
    if groups is None:
        return None
    group = usage_group_for(groups, model_id)
    if group is None:
        return None
    return quota_state_of(group)
