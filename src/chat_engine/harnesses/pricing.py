"""The list price of a chat turn, from its own API calls (design D11).

The CLI's `total_cost_usd` is the running total of the whole session. On a resume it includes every
earlier turn and the run that made the session, so a chat cannot add it per turn. The turn's cost is
the sum of its calls instead: each `message_start` names the model and each `message_delta` carries
that call's final usage.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

_MTOK = 1_000_000
_DATE_SUFFIX = re.compile(r"-\d{8}$")


@dataclass(frozen=True)
class Rates:
    """USD per million tokens. Cache writes are 1.25x input for 5 minutes, 2x for 1 hour."""

    input: float
    output: float
    cache_read: float

    @property
    def write_5m(self) -> float:
        return self.input * 1.25

    @property
    def write_1h(self) -> float:
        return self.input * 2


@dataclass(frozen=True)
class ModelPrice:
    """A model's rates. `long` applies to a call whose prompt is over `long_above` tokens."""

    base: Rates
    long: Rates | None = None
    long_above: int = 0


# Anthropic list prices (public), read from
# https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-22. The chat models are the
# CLI's `opus`, `sonnet` and `haiku` aliases. On Claude Code 2.1.354 and later the `opus` alias
# resolves to `claude-opus-5-6`; earlier CLIs and resumed sessions still report the 5-5 IDs.
PRICES: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(Rates(input=4.0, output=20.0, cache_read=0.20)),
    "claude-sonnet-5-5": ModelPrice(Rates(input=2.0, output=10.0, cache_read=0.10)),
    "claude-opus-5-6": ModelPrice(Rates(input=4.0, output=20.0, cache_read=0.20)),
    "claude-sonnet-5-6": ModelPrice(Rates(input=2.0, output=10.0, cache_read=0.10)),
    "claude-haiku-5-5": ModelPrice(
        Rates(input=0.10, output=0.50, cache_read=0.01),
        long=Rates(input=0.50, output=2.50, cache_read=0.05),
        long_above=100_000,
    ),
}


def _count(usage: dict[str, Any], key: str) -> int:
    v = usage.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return 0
    return v


def call_cost(model: str, usage: dict[str, Any]) -> float | None:
    """The USD cost of one API call, or None when the model has no price."""
    price = PRICES.get(_DATE_SUFFIX.sub("", model))
    if price is None:
        return None
    read = _count(usage, "cache_read_input_tokens")
    written = _count(usage, "cache_creation_input_tokens")
    split = usage.get("cache_creation")
    split = split if isinstance(split, dict) else {}
    written_5m = _count(split, "ephemeral_5m_input_tokens")
    # A write with no split counts as 1 hour, the TTL the CLI asks for.
    written_1h = max(written - written_5m, 0)
    prompt = _count(usage, "input_tokens") + read + written
    rates = (
        price.long
        if price.long is not None and prompt > price.long_above
        else price.base
    )
    return (
        _count(usage, "input_tokens") * rates.input
        + _count(usage, "output_tokens") * rates.output
        + read * rates.cache_read
        + written_5m * rates.write_5m
        + written_1h * rates.write_1h
    ) / _MTOK


@dataclass
class TurnCostMeter:
    """Adds up the cost of one turn's calls from its stream-json lines.

    A subagent's calls stream under its `parent_tool_use_id`, so the model is tracked per stream.
    `cost()` is None when no call finished or any call used a model with no price.
    """

    # Per stream: the model and the cache-write split of the call in progress.
    _calls_open: dict[str | None, tuple[str, dict[str, Any] | None]] = field(
        default_factory=dict
    )
    _total: float = 0.0
    _calls: int = 0
    _unpriced: bool = False
    # The sums of the calls' finished usage, for a ceiling stop's done event.
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def finished_calls(self) -> int:
        """The calls whose ``message_delta`` this meter has seen."""
        return self._calls

    def feed(self, value: Mapping[str, Any]) -> None:
        """Read one parsed stream-json line. Lines that are not call events are ignored."""
        if value.get("type") != "stream_event":
            return
        event = value.get("event")
        if not isinstance(event, dict):
            return
        parent = value.get("parent_tool_use_id")
        stream = parent if isinstance(parent, str) else None
        if event.get("type") == "message_start":
            message = event.get("message")
            message = message if isinstance(message, dict) else {}
            model = message.get("model")
            usage = message.get("usage")
            split = usage.get("cache_creation") if isinstance(usage, dict) else None
            if isinstance(model, str) and model:
                self._calls_open[stream] = (
                    model,
                    split if isinstance(split, dict) else None,
                )
            else:
                self._calls_open.pop(stream, None)
        elif event.get("type") == "message_delta":
            usage = event.get("usage")
            if not isinstance(usage, dict):
                return
            opened = self._calls_open.pop(stream, None)
            cost = None
            if opened is not None:
                model, split = opened
                # message_delta can omit the write split; message_start carries it.
                if split is not None and not isinstance(
                    usage.get("cache_creation"), dict
                ):
                    usage = {**usage, "cache_creation": split}
                cost = call_cost(model, usage)
            self._calls += 1
            self.input_tokens += _count(usage, "input_tokens")
            self.output_tokens += _count(usage, "output_tokens")
            self.cache_read_tokens += _count(usage, "cache_read_input_tokens")
            self.cache_write_tokens += _count(usage, "cache_creation_input_tokens")
            if cost is None:
                self._unpriced = True
            else:
                self._total += cost

    def cost(self) -> float | None:
        if self._calls == 0 or self._unpriced:
            return None
        return self._total


# Codex list prices (design D14). Standard tier, USD per million tokens, read from
# https://platform.openai.com/docs/pricing on 2026-12-20. The page prices only these four slugs of
# the Codex catalog's `visibility == "list"` models, so the others are left out and cost None.
# `cache_read` is the cached-input rate.
CODEX_PRICES: dict[str, ModelPrice] = {
    "gpt-6.3-astra": ModelPrice(Rates(input=8.0, output=40.0, cache_read=0.40)),
    "gpt-6.2-sol": ModelPrice(Rates(input=2.0, output=10.0, cache_read=0.10)),
    "gpt-6.1-terra": ModelPrice(Rates(input=1.0, output=5.0, cache_read=0.05)),
    "gpt-6-luna": ModelPrice(Rates(input=0.10, output=0.50, cache_read=0.01)),
}


def codex_turn_cost(model: str, usage: Mapping[str, Any]) -> float | None:
    """The USD cost of one Codex turn, or None when the model has no price or the usage is empty.

    Codex's ``input_tokens`` includes the cached part. Cache writes are billed at the input rate,
    since OpenAI lists no separate write price (design D14).
    """
    price = CODEX_PRICES.get(model)
    if price is None:
        return None
    counts = {
        "input_tokens": _count(dict(usage), "input_tokens"),
        "cached_input_tokens": _count(dict(usage), "cached_input_tokens"),
        "cache_write_input_tokens": _count(dict(usage), "cache_write_input_tokens"),
        "output_tokens": _count(dict(usage), "output_tokens"),
    }
    if not any(counts.values()):
        return None
    cached = min(counts["cached_input_tokens"], counts["input_tokens"])
    uncached = counts["input_tokens"] - cached
    rates = price.base
    return (
        (uncached + counts["cache_write_input_tokens"]) * rates.input
        + cached * rates.cache_read
        + counts["output_tokens"] * rates.output
    ) / _MTOK
