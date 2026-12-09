"""The ceiling check and the context-categories fill (design D11)."""

import asyncio
import json
from pathlib import Path
from typing import Any

from conftest import FakeHarness, lines_file

from chat_engine.events import (
    ContextCategories,
    DoneEvent,
    TurnUsage,
)
from chat_engine.harnesses.base import CallBoundary
from chat_engine.runner import metering
from chat_engine.runner.local import LocalTurnRunner, TurnRequest
from chat_engine.runner.metering import TurnCeilings


class _BoundaryParser:
    def __init__(self, boundary: CallBoundary | None) -> None:
        self.boundary = boundary

    def call_boundary(self, value: Any) -> CallBoundary | None:
        return self.boundary


def test_the_ceiling_check_reads_a_call_boundary() -> None:
    # TC1: model_calls=2 stops only at the second finished call, with its context.
    assert (
        metering.ceiling_stop_at(
            _BoundaryParser(CallBoundary(finished_calls=1, context_tokens=10)),
            {"model_calls": 2},
            {},
        )
        is None
    )
    stop = metering.ceiling_stop_at(
        _BoundaryParser(CallBoundary(finished_calls=2, context_tokens=10)),
        {"model_calls": 2},
        {},
    )
    assert stop is not None
    assert (stop.reason, stop.calls, stop.context_tokens) == ("model_calls", 2, 10)

    context = metering.ceiling_stop_at(
        _BoundaryParser(CallBoundary(finished_calls=0, context_tokens=1000)),
        {"context_tokens": 1000},
        {},
    )
    assert context is not None
    assert context.reason == "context_tokens"


def test_a_parser_without_a_boundary_enforces_no_ceiling() -> None:
    # TC1.
    assert metering.ceiling_stop_at(object(), {"model_calls": 1}, {}) is None
    assert (
        metering.ceiling_stop_at(_BoundaryParser(None), {"model_calls": 1}, {}) is None
    )


def test_turn_ceilings_state_drops_unset_and_non_positive_values() -> None:
    assert TurnCeilings(model_calls=2, context_tokens=0).state() == {"model_calls": 2}
    assert TurnCeilings().state() is None


def _collect(stream) -> list:
    async def run() -> list:
        return [event async for event in stream]

    return asyncio.run(run())


def _runs(tmp_path: Path, lines: list) -> list:
    script = tmp_path / "fake_cli.py"
    from conftest import FAKE_CLI_SCRIPT

    script.write_text(FAKE_CLI_SCRIPT)
    from chat_engine.harnesses.base import ChatTurnSpec

    harness = FakeHarness(
        script,
        "ndjson-sleep",
        str(lines_file(tmp_path, "lines.ndjson", lines)),
        "1.0",
    )
    request = TurnRequest(
        spec=ChatTurnSpec(model="m", session_id=None, workspace=tmp_path),
        message="go",
        timeout_s=5.0,
        kill_grace_s=0.2,
        ceilings=TurnCeilings(model_calls=2),
    )
    return _collect(LocalTurnRunner().run(harness, request))


def test_a_run_stops_at_the_model_calls_ceiling(tmp_path: Path) -> None:
    # TC2: the group stops and one DoneEvent carries the ceiling and the parser's usage.
    from conftest import message_delta, message_start

    start = message_start("claude-sonnet-5-5")
    delta = message_delta({"output_tokens": 10})
    lines = [json.dumps(item) for item in [start, delta, start, delta, start]]

    events = _runs(tmp_path, lines)

    terminal = events[-1]
    assert isinstance(terminal, DoneEvent)
    assert terminal.ceiling is not None
    assert terminal.ceiling.reason == "model_calls"
    assert terminal.usage is not None
    assert terminal.usage.output_tokens == 20


def test_the_context_fill_sets_the_drivers_answer() -> None:
    # TC3.
    categories = ContextCategories(1, 2, 3, 4)

    class Driver:
        async def context_categories(self, turn, argv, session_id, workspace):
            return categories

    event = DoneEvent(
        session_id="s",
        result="ok",
        is_error=False,
        usage=TurnUsage(1, 2, 3, 4, None),
    )

    filled = asyncio.run(
        metering.fill_context_categories(event, Driver(), None, [], Path("."))
    )

    assert isinstance(filled, DoneEvent) and filled.usage is not None
    assert filled.usage.context_categories == categories


def test_the_context_fill_leaves_a_bare_done_event_unchanged() -> None:
    # TC3: no usage, a driver with no probe, or a driver answering None.
    class Driver:
        async def context_categories(self, turn, argv, session_id, workspace):
            return None

    bare = DoneEvent(session_id="s", result="", is_error=False)
    assert (
        asyncio.run(
            metering.fill_context_categories(bare, Driver(), None, [], Path("."))
        )
        is bare
    )
    with_usage = DoneEvent(
        session_id="s",
        result="",
        is_error=False,
        usage=TurnUsage(1, 2, 3, 4, None),
    )
    filled = asyncio.run(
        metering.fill_context_categories(with_usage, Driver(), None, [], Path("."))
    )
    assert isinstance(filled, DoneEvent) and filled.usage is not None
    assert filled.usage.context_categories is None
