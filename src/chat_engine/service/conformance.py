"""Scripted turns for the chat conformance suite.

``chat-conformance`` (the published ``@shadowsongs-hub/chat-contract`` bin) drives a backend with
five scenario messages. ``ConformanceRunner`` serves them in place of a real runner, so a backend
answers the suite with no agent process. It is off by default: no environment variable, no
setting and no route turns it on. An app gets it only by passing ``ConformanceRunner()`` to
``mount_chat_turns``, so a production server cannot serve scripted turns by accident.
"""

import asyncio
import tempfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Literal
from uuid import uuid4

from chat_engine.service.chat_service import (
    EndedTurn,
    PreparedTurn,
    TurnRunner,
    TurnSource,
)

# The scenario messages (contract README, "Scenario messages").
REPLY = "conformance:reply"
TOOL = "conformance:tool"
SLOW = "conformance:slow"
ACTION = "conformance:action"
FAIL = "conformance:fail"

# conformance:slow sends a text every SLOW_TICK_S for SLOW_TURN_S. The contract needs a text at
# least every 500 ms and a turn of at least 5 s; these sit well inside both.
SLOW_TICK_S = 0.2
SLOW_TURN_S = 8.0

_USAGE = {
    "inputTokens": 100,
    "outputTokens": 10,
    "cacheReadTokens": 5,
    "cacheWriteTokens": 1,
    "costUsd": 0.25,
}


class ConformanceSource:
    """One scripted turn. ``next`` runs the scenario's generator one event at a time.

    ``close`` ends the turn at its next wait. ``decide`` releases a turn that waits on an action.
    The waits are asyncio events, so ``close`` and ``decide`` wake a waiting ``next`` at once.
    """

    def __init__(
        self,
        request: PreparedTurn,
        scenario: Callable[
            ["ConformanceSource", str], AsyncIterator[dict[str, object]]
        ],
    ) -> None:
        self._closed = asyncio.Event()
        self._decided = asyncio.Event()
        self.decisions: list[tuple[str, str]] = []
        # A resumed turn keeps its session id; a new one gets a fresh id.
        self.session = request.session_id or f"conf-{uuid4().hex}"
        # Calling the scenario only builds its generator; no line of it runs until ``next``.
        self._events = scenario(self, request.model)

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    async def next(self) -> dict[str, object] | None:
        if self._closed.is_set():
            return None
        try:
            return await anext(self._events)
        except StopAsyncIteration:
            return None

    def close(self) -> None:
        self._closed.set()
        self._decided.set()

    def decide(self, action_id: str, decision: str) -> None:
        self.decisions.append((action_id, decision))
        self._decided.set()

    # The scenario generators read these to wait.

    async def wait(self, seconds: float) -> bool:
        """Sleep up to *seconds*. True when the turn was closed meanwhile."""
        try:
            await asyncio.wait_for(self._closed.wait(), seconds)
        except TimeoutError:
            return False
        return True

    async def wait_for_decision(self) -> str | None:
        """Wait until the action is decided or the turn is closed. The decision, or None."""
        await self._decided.wait()
        if self._closed.is_set() and not self.decisions:
            return None
        return self.decisions[-1][1]


def _meta(source: ConformanceSource, model: str) -> dict[str, object]:
    return {"type": "meta", "model": model, "sessionId": source.session}


def _done(source: ConformanceSource, result: str) -> dict[str, object]:
    return {
        "type": "done",
        "sessionId": source.session,
        "result": result,
        "isError": False,
        "usage": _USAGE,
    }


async def _reply(
    source: ConformanceSource, model: str
) -> AsyncIterator[dict[str, object]]:
    yield _meta(source, model)
    yield {"type": "text", "text": "Conformance reply, part one."}
    yield {"type": "text", "text": "Conformance reply, part two."}
    yield _done(source, "Conformance reply, part two.")


async def _tool(
    source: ConformanceSource, model: str
) -> AsyncIterator[dict[str, object]]:
    yield _meta(source, model)
    yield {
        "type": "tool",
        "id": "conf-tool-1",
        "name": "Read",
        "path": "README.md",
        "input": {},
    }
    yield {"type": "tool_result", "id": "conf-tool-1", "isError": False}
    yield {"type": "text", "text": "Conformance tool done."}
    yield _done(source, "Conformance tool done.")


async def _slow(
    source: ConformanceSource, model: str
) -> AsyncIterator[dict[str, object]]:
    yield _meta(source, model)
    ticks = int(SLOW_TURN_S / SLOW_TICK_S)
    for tick in range(ticks):
        if await source.wait(SLOW_TICK_S):
            # Closed by a stop: the generator ends with no terminal line of its own.
            return
        yield {"type": "text", "text": f"Conformance slow tick {tick + 1}."}
    yield _done(source, "Conformance slow done.")


async def _action(
    source: ConformanceSource, model: str
) -> AsyncIterator[dict[str, object]]:
    yield _meta(source, model)
    yield {
        "type": "action",
        "id": "conf-action-1",
        "name": "Edit",
        "summary": "Apply the conformance edit",
    }
    decision = await source.wait_for_decision()
    if decision is None:
        return
    if decision == "apply":
        yield {"type": "text", "text": "Conformance edit applied."}
        yield _done(source, "Conformance edit applied.")
        return
    yield _done(source, "Conformance edit denied.")


async def _fail(
    source: ConformanceSource, model: str
) -> AsyncIterator[dict[str, object]]:
    yield _meta(source, model)
    yield {"type": "error", "code": "exit", "message": "Conformance failure."}


_SCENARIOS: dict[
    str, Callable[[ConformanceSource, str], AsyncIterator[dict[str, object]]]
] = {
    REPLY: _reply,
    TOOL: _tool,
    SLOW: _slow,
    ACTION: _action,
    FAIL: _fail,
}


class ConformanceRunner:
    """A ``TurnRunner`` that serves the conformance scenarios.

    A message equal to one of ``conformance:reply|tool|slow|action|fail`` runs that scenario. Any
    other message goes to *fallback* when it is set, else to the reply scenario. A scripted turn
    is never re-attached; an attach for a fallback turn goes to the fallback.
    """

    def __init__(self, fallback: TurnRunner | None = None) -> None:
        self._fallback = fallback

    async def open(self, request: PreparedTurn) -> TurnSource:
        scenario = _SCENARIOS.get(request.message)
        if scenario is not None:
            return ConformanceSource(request, scenario)
        if self._fallback is not None:
            return await self._fallback.open(request)
        return ConformanceSource(request, _reply)

    async def attach(
        self, request: PreparedTurn, after: int
    ) -> tuple[TurnSource, dict[str, object]] | None:
        # A scripted turn is never re-attached (no restart in the suite).
        if request.message in _SCENARIOS or self._fallback is None:
            return None
        return await self._fallback.attach(request, after)


class ConformanceBackend:
    """An in-memory ``ChatBackend`` for the conformance suite."""

    def __init__(self) -> None:
        self._chats: dict[str, bool] = {}
        self._sessions: dict[str, str | None] = {}
        self._messages: dict[str, list[dict[str, object]]] = {}

    def lane(self, scope: str) -> str:
        return scope

    async def find_chat(self, scope: str, chat_id: str) -> bool:
        return self._chats.get(chat_id, False)

    async def prepare_turn(
        self,
        scope: str,
        chat_id: str,
        message: str,
        *,
        new_chat: bool,
        options: object | None,
        compact: Literal["manual", "idle"] | None = None,
    ) -> PreparedTurn:
        self._chats[chat_id] = True
        session = self._sessions.get(chat_id)
        fresh = PreparedTurn(
            workspace=Path(tempfile.gettempdir()),
            model="conformance",
            effort=None,
            text=message,
            message=message,
            fresh_turn=True,
            context=chat_id,
            compact=compact is not None,
            compact_trigger=compact if compact is not None else "manual",
        )
        if session is None:
            return fresh
        return PreparedTurn(
            workspace=fresh.workspace,
            model=fresh.model,
            effort=fresh.effort,
            text=fresh.text,
            message=fresh.message,
            session_id=session,
            fresh_turn=True,
            fresh_retry=fresh,
            context=chat_id,
            compact=fresh.compact,
            compact_trigger=fresh.compact_trigger,
        )

    async def turn_ended(self, ended: EndedTurn) -> None:
        self._chats[ended.chat_id] = True
        self._messages[ended.chat_id] = ended.messages
        if ended.session_id is not None:
            self._sessions[ended.chat_id] = ended.session_id

    async def session_lost(self, scope: str, chat_id: str) -> None:
        self._sessions.pop(chat_id, None)
