"""The scripted conformance runner (task 4.2 / design D10)."""

import asyncio
import time
from pathlib import Path

from chat_engine.service.chat_service import PreparedTurn
from chat_engine.service.conformance import (
    ACTION,
    FAIL,
    REPLY,
    SLOW,
    TOOL,
    ConformanceRunner,
    ConformanceSource,
)


def _request(message: str, session_id: str | None = None) -> PreparedTurn:
    return PreparedTurn(
        workspace=Path("/tmp"),
        model="conformance",
        effort=None,
        text=message,
        message=message,
        session_id=session_id,
    )


async def _drain(source: ConformanceSource) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    while True:
        event = await source.next()
        if event is None:
            return events
        events.append(event)


# TC1: the reply, tool and fail scenarios emit their events in order.
async def test_reply_tool_and_fail_scenarios() -> None:
    runner = ConformanceRunner()

    reply = await _drain(await runner.open(_request(REPLY)))
    assert reply[0]["type"] == "meta"
    assert reply[-1]["type"] == "done"

    tool = await _drain(await runner.open(_request(TOOL)))
    kinds = [event["type"] for event in tool]
    assert "tool" in kinds and "tool_result" in kinds
    assert any(event.get("id") == "conf-tool-1" for event in tool)

    fail = await _drain(await runner.open(_request(FAIL)))
    assert fail[-1]["type"] == "error"
    assert fail[-1]["code"] == "exit"


# TC2: the action scenario waits for a decision; apply and deny answer differently.
async def test_the_action_scenario_waits_for_a_decision() -> None:
    runner = ConformanceRunner()
    source = await runner.open(_request(ACTION))

    assert (await source.next())["type"] == "meta"
    assert (await source.next())["type"] == "action"
    pending = asyncio.create_task(source.next())
    await asyncio.sleep(0.05)
    assert not pending.done()
    source.decide("conf-action-1", "apply")
    assert (await pending)["type"] == "text"
    done = await source.next()
    assert done is not None and done["result"] == "Conformance edit applied."

    denied = await runner.open(_request(ACTION))
    await denied.next()
    await denied.next()
    denied.decide("conf-action-1", "deny")
    final = await denied.next()
    assert final is not None and final["result"] == "Conformance edit denied."


async def test_close_while_waiting_for_a_decision_ends_the_stream() -> None:
    source = await ConformanceRunner().open(_request(ACTION))
    await source.next()
    await source.next()
    pending = asyncio.create_task(source.next())
    await asyncio.sleep(0.02)

    source.close()

    assert await asyncio.wait_for(pending, 1) is None


# TC3: close wakes a waiting slow tick at once.
async def test_close_wakes_a_slow_tick() -> None:
    source = await ConformanceRunner().open(_request(SLOW))
    assert (await source.next())["type"] == "meta"
    assert (await source.next())["type"] == "text"

    source.close()
    started = time.monotonic()
    assert await asyncio.wait_for(source.next(), 1) is None
    assert time.monotonic() - started < 0.5


# TC4: an unknown message uses the reply scenario, or the fallback runner.
async def test_an_unknown_message_uses_the_reply_scenario() -> None:
    events = await _drain(await ConformanceRunner().open(_request("anything else")))

    assert events[-1]["type"] == "done"


class _FallbackRunner:
    def __init__(self) -> None:
        self.opened: list[PreparedTurn] = []

    async def open(self, request: PreparedTurn) -> ConformanceSource:
        self.opened.append(request)
        return ConformanceSource(request, lambda source, model: _reply_once(source))

    async def attach(self, request: PreparedTurn, after: int):  # noqa: ANN201
        return None


async def _reply_once(source):  # noqa: ANN001, ANN202
    yield {"type": "meta", "model": "fallback"}
    yield {"type": "done", "sessionId": "s", "result": "", "isError": False}


async def test_an_unknown_message_goes_to_the_fallback_runner() -> None:
    fallback = _FallbackRunner()
    runner = ConformanceRunner(fallback)

    events = await _drain(await runner.open(_request("anything else")))

    assert [request.message for request in fallback.opened] == ["anything else"]
    assert events[-1]["type"] == "done"
