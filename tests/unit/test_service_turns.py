"""The turn registry and its turn log (task 1.2 / design D1)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from chat_engine.events import ActionEvent
from chat_engine.service import turns as turns_module
from chat_engine.service.turn_log import TurnLog
from chat_engine.service.turns import (
    FORGET_CHAT_AFTER_S,
    RETAINED_TURNS_PER_CHAT,
    ChatConflict,
    ChatTurns,
    TurnFailure,
    TurnRecord,
)

START = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """A mutable clock for the registry: ``clock[0]`` is 'now'."""
    now = [START]
    monkeypatch.setattr(turns_module, "utcnow", lambda: now[0])
    return now


def _run(turns: ChatTurns, chat: str, lane: str = "lane-1") -> TurnRecord:
    return turns.create(chat, lane, f"hello from {chat}", queue=True)


async def _collect(log: TurnLog, out: list[str]) -> None:
    async for line in log.follow():
        out.append(line)


# TC1: two followers, one before and one after three appends, read the same three lines.
async def test_two_followers_read_the_same_lines_and_stop() -> None:
    log = TurnLog("hi")
    first: list[str] = []
    first_task = asyncio.create_task(_collect(log, first))
    await asyncio.sleep(0)
    log.append("a\n")
    log.append("b\n")
    log.append("c\n")
    second: list[str] = []
    second_task = asyncio.create_task(_collect(log, second))
    await asyncio.sleep(0)
    log.end()

    await asyncio.wait_for(asyncio.gather(first_task, second_task), 5)

    assert first == ["a\n", "b\n", "c\n"]
    assert second == first


# TC2: a second chat on a busy lane queues, and finish promotes it.
def test_a_turn_on_another_chat_queues_and_starts_when_the_lane_frees(
    clock: list[datetime],
) -> None:
    turns = ChatTurns()
    first = _run(turns, "chat-a")
    second = _run(turns, "chat-b")

    assert first.state == "running"
    assert second.state == "queued"
    assert turns.position(second.turn_id) == 1

    promoted = turns.finish(first.turn_id, "done")

    assert promoted is second
    assert second.state == "running"
    assert turns.lane_owner("lane-1") is second


# TC3: an open turn on a chat, and a held lane that may not queue, both refuse.
def test_a_chat_with_an_open_turn_and_a_held_lane_refuse(clock: list[datetime]) -> None:
    turns = ChatTurns()
    _run(turns, "chat-a")
    with pytest.raises(ChatConflict) as refused:
        turns.create("chat-a", "lane-2", "again", queue=True)
    assert refused.value.code == "turn_in_progress"

    turns.hold("lane-3")
    with pytest.raises(ChatConflict) as refused:
        turns.create("chat-b", "lane-3", "hi", queue=False)
    assert refused.value.code == "turn_in_progress"


# TC4: a stop requested before the stream attaches runs the callback at attach.
def test_a_stop_requested_before_the_stream_attaches_runs_at_attach(
    clock: list[datetime],
) -> None:
    turns = ChatTurns()
    record = _run(turns, "chat-a")

    assert turns.request_stop(record.turn_id) is True
    closed: list[bool] = []
    turns.attach_stop(record.turn_id, lambda: closed.append(True))

    assert closed == [True]
    turns.finish(record.turn_id, "stopped")
    assert turns.request_stop(record.turn_id) is False


# TC5: retry is allowed only on the latest failed or stopped turn.
def test_retry_is_allowed_only_on_the_latest_failed_or_stopped_turn(
    clock: list[datetime],
) -> None:
    turns = ChatTurns()
    failed = _run(turns, "chat-a")
    turns.finish(failed.turn_id, "failed", TurnFailure("exit", "boom"))
    assert turns.retry_source("chat-a", failed.turn_id) is failed

    done = turns.create("chat-b", "lane-2", "ok", queue=True)
    turns.finish(done.turn_id, "done")
    with pytest.raises(ChatConflict) as refused:
        turns.retry_source("chat-b", done.turn_id)
    assert refused.value.code == "turn_not_retryable"


# TC6: an action is pending until its own decision.
def test_an_action_is_pending_until_its_own_decision(clock: list[datetime]) -> None:
    turns = ChatTurns()
    record = _run(turns, "chat-a")
    action = ActionEvent(id="act-1", name="apply", summary="Apply?")

    assert turns.set_action(record.turn_id, action) is True
    assert record.state == "awaiting_action"
    assert record.pending_action == action

    with pytest.raises(ChatConflict) as refused:
        turns.decide("chat-a", record.turn_id, "act-2")
    assert refused.value.code == "action_not_pending"

    turns.decide("chat-a", record.turn_id, "act-1")
    assert record.state == "running"
    assert record.pending_action is None


# TC7: a queued turn stopped ends and notifies the hook; a lane stop ends both turns.
def test_a_lane_stop_ends_its_queued_turns_and_stops_the_running_one(
    clock: list[datetime],
) -> None:
    turns = ChatTurns()
    ended: list[str] = []
    turns.on_queued_stopped(lambda record: ended.append(record.turn_id))
    running = turns.create("chat-a", "lane-1", "one", queue=False)
    stops: list[int] = []
    turns.attach_stop(running.turn_id, lambda: stops.append(1))
    queued = turns.create("chat-b", "lane-1", "two", queue=True)

    assert turns.request_stop_lane("lane-1") is True
    assert stops == [1]
    assert queued.state == "stopped"
    assert ended == [queued.turn_id]


# TC8: the newest 20 turns are kept, and a stale chat is forgotten on the next create.
def test_the_newest_twenty_turns_are_kept_and_a_stale_chat_is_forgotten(
    clock: list[datetime],
) -> None:
    turns = ChatTurns()
    records = []
    for _ in range(RETAINED_TURNS_PER_CHAT + 1):
        record = _run(turns, "chat-a")
        turns.finish(record.turn_id, "done")
        records.append(record)

    assert turns.get("chat-a", records[0].turn_id) is None
    assert turns.get("chat-a", records[1].turn_id) is records[1]

    clock[0] = START + timedelta(seconds=FORGET_CHAT_AFTER_S + 1)
    turns.create("chat-b", "lane-2", "tick", queue=True)
    assert not turns.has_chat("chat-a")
