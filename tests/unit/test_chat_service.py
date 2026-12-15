"""The chat turn service over a fake async runner and an in-memory backend (task 2.5)."""

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from chat_engine.attachments import ChatAttachment
from chat_engine.events import FailureKind
from chat_engine.service.chat_service import (
    STOPPED_MESSAGE,
    ChatService,
    EndedTurn,
    PreparedTurn,
    TurnOpenError,
    TurnRefused,
    TurnStreamLost,
)
from chat_engine.service.queue import InMemoryChatQueue, QueuedMessage
from chat_engine.service.turns import ChatConflict, ChatTurns

SCOPE = "scope-1"


def reply(text: str = "hi", session: str = "s-1") -> list[dict[str, object]]:
    return [
        {"type": "meta", "model": "fake", "sessionId": session},
        {"type": "text", "text": text},
        {
            "type": "done",
            "sessionId": session,
            "result": text,
            "isError": False,
            "usage": {"inputTokens": 3, "contextTokens": 120000},
        },
    ]


async def _wait(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out waiting for the turn"
        await asyncio.sleep(0.01)


class FakeSource:
    """A scripted turn stream. ``hold`` waits after its events; ``lost_at`` raises mid-stream."""

    def __init__(
        self,
        events: list[dict[str, object]] | None = None,
        *,
        hold: bool = False,
        lost_at: int | None = None,
    ) -> None:
        self._events = list(events or [])
        self._hold = hold
        self._lost_at = lost_at
        self._served = 0
        self._closed = False
        self._released = asyncio.Event()
        self.decisions: list[tuple[str, str]] = []
        self.pulls = 0

    @property
    def closed(self) -> bool:
        return self._closed

    async def next(self) -> dict[str, object] | None:
        self.pulls += 1
        if self._lost_at is not None and self._served >= self._lost_at:
            self._lost_at = None
            raise TurnStreamLost()
        if self._events:
            self._served += 1
            return self._events.pop(0)
        if self._hold and not self._closed:
            await self._released.wait()
            if self._closed:
                return None
            if self._events:
                self._served += 1
                return self._events.pop(0)
        return None

    def close(self) -> None:
        self._closed = True
        self._released.set()

    def decide(self, action_id: str, decision: str) -> None:
        self.decisions.append((action_id, decision))
        self._events.extend(
            [
                {"type": "text", "text": "applied"},
                {
                    "type": "done",
                    "sessionId": "s-1",
                    "result": "applied",
                    "isError": False,
                },
            ]
        )
        self._released.set()

    def finish(self, result: str = "done") -> None:
        self._events.append(
            {
                "type": "done",
                "sessionId": "s-1",
                "result": result,
                "isError": False,
            }
        )
        self._released.set()


class FakeRunner:
    """Opens turns from a script or an open hook; records each open and attach."""

    def __init__(
        self,
        script: Callable[[PreparedTurn], list[dict[str, object]]] | None = None,
        open_hook: Callable[[PreparedTurn], FakeSource] | None = None,
    ) -> None:
        self.script = script or (lambda request: reply())
        self.open_hook = open_hook
        self.opened: list[PreparedTurn] = []
        self.sources: list[FakeSource] = []
        self.fail_open: Exception | None = None
        self.attach_result: (
            Callable[[PreparedTurn, int], tuple[FakeSource, dict[str, object]] | None]
            | None
        ) = None
        self.attached: list[tuple[PreparedTurn, int]] = []

    async def open(self, request: PreparedTurn) -> FakeSource:
        self.opened.append(request)
        if self.fail_open is not None:
            raise self.fail_open
        source = (
            self.open_hook(request)
            if self.open_hook is not None
            else FakeSource(self.script(request))
        )
        self.sources.append(source)
        return source

    async def attach(
        self, request: PreparedTurn, after: int
    ) -> tuple[FakeSource, dict[str, object]] | None:
        self.attached.append((request, after))
        if self.attach_result is None:
            return None
        return self.attach_result(request, after)


class FakeBackend:
    """An app stand-in: records what the service asked, and can refuse a prepare."""

    def __init__(self) -> None:
        self.known: set[str] = set()
        self.refuse: str | None = None
        self.prepared: list[tuple[str, str, str, bool]] = []
        self.options: list[object | None] = []
        self.compacts: list[str | None] = []
        self.ended: list[EndedTurn] = []
        self.lost: list[tuple[str, str]] = []
        self.context: object | None = None
        self.resume_session = False
        self.turns: ChatTurns | None = None
        self.lines_at_store: list[int] = []

    def lane(self, scope: str) -> str:
        return scope

    async def find_chat(self, scope: str, chat_id: str) -> bool:
        return chat_id in self.known

    async def prepare_turn(
        self,
        scope: str,
        chat_id: str,
        message: str,
        *,
        new_chat: bool,
        options: object | None,
        compact: str | None = None,
    ) -> PreparedTurn:
        if self.refuse is not None:
            raise TurnRefused(self.refuse, "the app refused the turn", 404)
        self.options.append(options)
        self.compacts.append(compact)
        self.prepared.append((scope, chat_id, message, new_chat))
        self.known.add(chat_id)
        fresh = PreparedTurn(
            workspace=Path("/nonexistent"),
            model="fake",
            effort="high",
            text=f"agent sees: {message}",
            message=message,
            fresh_turn=True,
            context=self.context,
            compact=compact is not None,
            compact_trigger=compact or "manual",
        )
        if not self.resume_session:
            return fresh
        return replace(fresh, session_id="s-old", fresh_retry=fresh, fresh_turn=False)

    async def turn_ended(self, ended: EndedTurn) -> None:
        self.ended.append(ended)
        if self.turns is not None:
            record = self.turns.latest(ended.chat_id)
            assert record is not None
            self.lines_at_store.append(record.log.line_count)

    async def session_lost(self, scope: str, chat_id: str) -> None:
        self.lost.append((scope, chat_id))


async def _lines(record) -> list[dict[str, object]]:  # noqa: ANN001
    return [json.loads(line) async for line in record.log.follow()]


# TC1: the log holds the relayed lines, and the turn is stored before its terminal line.
async def test_a_turn_relays_its_lines_and_is_stored_before_the_terminal_line() -> None:
    backend = FakeBackend()
    turns = ChatTurns()
    backend.turns = turns
    service = ChatService(backend, FakeRunner(), turns)

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    events = await _lines(record)
    assert [event["type"] for event in events] == ["meta", "text", "done"]
    assert len(backend.ended) == 1
    ended = backend.ended[0]
    assert (ended.state, ended.session_id) == ("done", "s-1")
    assert ended.usage is not None and ended.usage.input_tokens == 3
    assert backend.lines_at_store == [2]


# TC2: a session_not_found first event retries once with the fresh request.
async def test_session_not_found_retries_the_fresh_request() -> None:
    backend = FakeBackend()
    backend.resume_session = True

    def script(request: PreparedTurn) -> list[dict[str, object]]:
        if request.session_id == "s-old":
            return [
                {"type": "meta", "model": "fake"},
                {"type": "error", "code": "session_not_found", "message": "gone"},
            ]
        return reply()

    runner = FakeRunner(script=script)
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    assert backend.lost == [(SCOPE, "chat-1")]
    assert len(runner.opened) == 2
    assert runner.opened[1].session_id is None
    assert record.state == "done"


# TC3: an open failure stores a failed turn, except turn_in_progress.
async def test_a_refused_open_fails_the_turn_and_stores_it() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.fail_open = TurnOpenError("x", "msg")
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    assert record.state == "failed"
    assert record.error is not None and record.error.code == "x"
    assert len(backend.ended) == 1 and backend.ended[0].opened is False


async def test_a_turn_in_progress_refusal_stores_nothing() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.fail_open = TurnOpenError("turn_in_progress", "busy")
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    assert record.state == "failed"
    assert backend.ended == []


# TC4: a lost stream re-attaches, or ends in the lost code.
async def test_a_lost_stream_re_attaches_and_continues() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    first = FakeSource(
        [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}],
        lost_at=2,
    )
    second_event = {"type": "text", "text": "b"}
    second = FakeSource(
        [
            second_event,
            {
                "type": "done",
                "sessionId": "s-1",
                "result": "b",
                "isError": False,
            },
        ]
    )
    runner.open_hook = lambda request: first
    runner.attach_result = lambda request, after: (second, second_event)
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    assert record.state == "done"
    assert len(runner.attached) == 1


async def test_an_unattachable_lost_stream_ends_in_the_lost_code() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.open_hook = lambda request: FakeSource(
        [{"type": "meta", "model": "fake"}], lost_at=1
    )
    service = ChatService(backend, runner, ChatTurns(), lost_code="hostd_lost")

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    events = await _lines(record)
    assert record.state == "failed"
    assert events[-1]["type"] == "error" and events[-1]["code"] == "hostd_lost"


# TC5: a stop closes the source and ends the turn; a non-reattaching stop is aborted.
async def test_a_stop_closes_the_source_and_ends_the_turn_stopped() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.open_hook = lambda request: FakeSource(
        [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}], hold=True
    )
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: service.turn_messages(record.turn_id) is not None)
    service.stop_turn("chat-1", record.turn_id)
    await _wait(lambda: record.terminal)

    assert record.state == "stopped"
    assert runner.sources[0].closed is True


async def test_a_stop_that_does_not_reattach_is_aborted() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.open_hook = lambda request: FakeSource(
        [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}], hold=True
    )
    service = ChatService(backend, runner, ChatTurns(), reattach_on_stop=False)

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: service.turn_messages(record.turn_id) is not None)
    service.stop_turn("chat-1", record.turn_id)
    await _wait(lambda: record.terminal)

    events = await _lines(record)
    assert record.state == "stopped"
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "aborted"
    assert events[-1]["message"] == STOPPED_MESSAGE


# TC6: an action decision reaches the source; a wrong id is a conflict.
async def test_a_decision_clears_the_pending_action_and_reaches_the_source() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    runner.open_hook = lambda request: FakeSource(
        [
            {"type": "meta", "model": "fake"},
            {"type": "action", "id": "act-1", "name": "Edit", "summary": "Apply"},
        ],
        hold=True,
    )
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.state == "awaiting_action")

    with pytest.raises(ChatConflict) as refused:
        service.decide("chat-1", record.turn_id, "act-2", "apply")
    assert refused.value.code == "action_not_pending"

    service.decide("chat-1", record.turn_id, "act-1", "apply")
    assert runner.sources[0].decisions == [("act-1", "apply")]
    assert record.state == "running"
    await _wait(lambda: record.terminal)
    assert record.state == "done"


# TC7: retry repeats the message and its attachments; a TurnRefused fails the turn.
async def test_retry_repeats_the_message_and_attachments() -> None:
    image = ChatAttachment(name="x.png", content_type="image/png", data=b"\x89PNG")
    backend = FakeBackend()
    runner = FakeRunner(
        script=lambda request: [
            {"type": "meta", "model": "fake"},
            {"type": "error", "code": "exit", "message": "boom"},
        ]
    )
    service = ChatService(backend, runner, ChatTurns())

    first = await service.send(SCOPE, "chat-1", "hello", attachments=(image,))
    await _wait(lambda: first.terminal)

    retried = await service.retry(SCOPE, "chat-1", first.turn_id)
    await _wait(lambda: retried.terminal)

    assert runner.opened[-1].message == "hello"
    assert runner.opened[-1].attachments == (image,)


async def test_a_refused_prepare_fails_the_turn_with_its_code() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    backend.refuse = "not_resolved"
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    events = await _lines(record)
    assert record.state == "failed"
    assert record.error is not None and record.error.code == "not_resolved"
    assert events[-1]["type"] == "error" and events[-1]["code"] == "not_resolved"


# TC8: a queued send flushes as one turn when the running turn ends done; a stop does not flush.
async def test_a_queued_send_flushes_when_the_turn_ends_done() -> None:
    backend = FakeBackend()
    queue = InMemoryChatQueue()
    holds: list[FakeSource] = []

    def open_hook(request: PreparedTurn) -> FakeSource:
        if "first" == request.message:
            source = FakeSource(
                [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}],
                hold=True,
            )
            holds.append(source)
            return source
        return FakeSource(reply("flushed"))

    runner = FakeRunner(open_hook=open_hook)
    service = ChatService(backend, runner, ChatTurns(), queue=queue)

    first = await service.send(SCOPE, "chat-1", "first")
    await _wait(lambda: service.turn_messages(first.turn_id) is not None)

    assert isinstance(await service.submit(SCOPE, "chat-1", "second"), QueuedMessage)
    assert isinstance(await service.submit(SCOPE, "chat-1", "third"), QueuedMessage)

    holds[0].finish()
    await _wait(lambda: len(runner.opened) == 2)
    await _wait(lambda: service.latest("chat-1").terminal is not None)

    assert runner.opened[1].message == "second\nthird"


async def test_a_stopped_turn_does_not_flush_the_queue() -> None:
    backend = FakeBackend()
    queue = InMemoryChatQueue()
    runner = FakeRunner(
        open_hook=lambda request: FakeSource(
            [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}],
            hold=True,
        )
    )
    service = ChatService(backend, runner, ChatTurns(), queue=queue)

    record = await service.send(SCOPE, "chat-1", "first")
    await _wait(lambda: service.turn_messages(record.turn_id) is not None)
    await service.submit(SCOPE, "chat-1", "queued")

    service.stop_turn("chat-1", record.turn_id)
    await _wait(lambda: record.terminal)
    await asyncio.sleep(0.05)

    assert len(runner.opened) == 1
    assert [message.text for message in await queue.pending("chat-1")] == ["queued"]


# TC9: compact passes its trigger, relays the compact as idle, and refuses when busy.
async def test_compact_passes_the_trigger_and_relays_it_as_idle() -> None:
    backend = FakeBackend()
    runner = FakeRunner(
        script=lambda request: [
            {"type": "meta", "model": "fake"},
            {"type": "compact", "trigger": "manual"},
            {"type": "done", "sessionId": "s-1", "result": "", "isError": False},
        ]
    )
    service = ChatService(backend, runner, ChatTurns())

    record = await service.compact(SCOPE, "chat-1", trigger="idle")
    await _wait(lambda: record.terminal)

    events = await _lines(record)
    assert backend.compacts[-1] == "idle"
    assert events[1] == {"type": "compact", "trigger": "idle"}
    assert backend.ended[0].compact is True


async def test_compact_on_a_busy_chat_is_a_conflict() -> None:
    backend = FakeBackend()
    runner = FakeRunner(
        open_hook=lambda request: FakeSource(
            [{"type": "meta", "model": "fake"}, {"type": "text", "text": "a"}],
            hold=True,
        )
    )
    service = ChatService(backend, runner, ChatTurns())
    record = await service.send(SCOPE, "chat-1", "first")
    await _wait(lambda: service.turn_messages(record.turn_id) is not None)

    with pytest.raises(ChatConflict) as refused:
        await service.compact(SCOPE, "chat-1")

    assert refused.value.code == "turn_in_progress"


# TC11: the ended turn carries the terminal's structured failure fields.
@pytest.mark.parametrize(
    ("terminal", "kind", "resets", "fallback", "error_code"),
    [
        pytest.param(
            {
                "type": "error",
                "code": "exit",
                "message": "boom",
                "failureKind": "quota_exhausted",
                "resetsAt": 200,
                "resetsAtIsFallback": False,
            },
            FailureKind.QUOTA_EXHAUSTED,
            200,
            False,
            "exit",
            id="error-terminal",
        ),
        pytest.param(
            {
                "type": "done",
                "sessionId": "s-1",
                "result": "r",
                "isError": True,
                "failureKind": "rate_limited",
                "resetsAtIsFallback": True,
            },
            FailureKind.RATE_LIMITED,
            None,
            True,
            "agent_error",
            id="failed-done-terminal",
        ),
        pytest.param(
            {"type": "error", "code": "exit", "message": "boom"},
            None,
            None,
            False,
            "exit",
            id="plain-error-defaults",
        ),
        pytest.param(
            {
                "type": "error",
                "code": "exit",
                "message": "boom",
                "failureKind": "unknown",
                "resetsAt": 200,
            },
            None,
            None,
            False,
            "exit",
            id="unknown-failure-kind-defaults",
        ),
        pytest.param(
            {
                "type": "error",
                "code": "exit",
                "message": "boom",
                "resetsAt": True,
            },
            None,
            None,
            False,
            "exit",
            id="bool-resets-at-dropped",
        ),
        pytest.param(
            {
                "type": "error",
                "code": "exit",
                "message": "boom",
                "failureKind": "quota_exhausted",
                "resetsAt": True,
                "resetsAtIsFallback": "yes",
            },
            FailureKind.QUOTA_EXHAUSTED,
            None,
            False,
            "exit",
            id="non-int-resets-and-non-bool-fallback-dropped",
        ),
    ],
)
async def test_ended_turn_carries_the_terminals_structured_failure(
    terminal: dict[str, object],
    kind: FailureKind | None,
    resets: int | None,
    fallback: bool,
    error_code: str,
) -> None:
    backend = FakeBackend()
    runner = FakeRunner(
        script=lambda request: [{"type": "meta", "model": "fake"}, terminal]
    )
    service = ChatService(backend, runner, ChatTurns())

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    ended = backend.ended[0]
    assert ended.failure_kind is kind
    assert ended.resets_at == resets
    assert ended.resets_at_is_fallback is fallback
    assert ended.error_code == error_code


# TC10: a turn fence refusal fails the turn without opening the runner.
async def test_a_turn_fence_refusal_fails_the_turn() -> None:
    backend = FakeBackend()
    runner = FakeRunner()
    service = ChatService(
        backend,
        runner,
        ChatTurns(),
        turn_fence=lambda: TurnRefused("held", "the host is down"),
    )

    record = await service.send(SCOPE, "chat-1", "hello")
    await _wait(lambda: record.terminal)

    assert runner.opened == []
    assert record.error is not None and record.error.code == "held"
    assert service.held() is True
