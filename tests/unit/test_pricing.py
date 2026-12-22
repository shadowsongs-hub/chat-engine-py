"""Prices for the Claude 5-6 model IDs (design D1)."""

import pytest
from conftest import message_delta, message_start

from chat_engine.harnesses.pricing import TurnCostMeter, call_cost


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("claude-opus-5-6", 24.2),
        ("claude-opus-5-6-20261201", 24.2),
        ("claude-sonnet-5-6", 12.1),
        ("claude-sonnet-5-6-20261201", 12.1),
    ],
)
def test_call_cost_prices_the_claude_5_6_models(model: str, expected: float) -> None:
    usage = {
        "input_tokens": 1_000_000,
        "output_tokens": 1_000_000,
        "cache_read_input_tokens": 1_000_000,
    }

    assert call_cost(model, usage) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("claude-opus-5-6", 24.0),
        ("claude-sonnet-5-6", 12.0),
    ],
)
def test_turn_cost_meter_prices_the_claude_5_6_models(
    model: str, expected: float
) -> None:
    meter = TurnCostMeter()

    meter.feed(message_start(model))
    meter.feed(message_delta({"input_tokens": 1_000_000, "output_tokens": 1_000_000}))

    cost = meter.cost()
    assert cost is not None
    assert cost == pytest.approx(expected)
