"""The chat turn service: the lifecycle of every turn of one backend.

An app writes a ``ChatBackend``: its agent, prompt, tools, persistence and lane. The service owns
everything about a turn: the lane queue, the open and its ``session_not_found`` retry, the relay of
wire events into the turn log, stop, re-attach after a lost stream, action decisions and the one
``turn_ended`` call. ``ChatService`` runs each turn against an async ``TurnRunner``; it imports no
HTTP library and no runner module.

The 1 s rule: the contract handlers do in-memory work and fast reads only. ``prepare_turn`` and the
runner's open run in the turn's background task, never in a handler.
"""

import asyncio
import copy
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from loguru import logger

from chat_engine.attachments import ATTACHMENT_EXTENSIONS, ChatAttachment
from chat_engine.events import (
    ActionEvent,
    ActionResultEvent,
    FailureKind,
    QueuedEvent,
    TurnUsage,
)
from chat_engine.harnesses import CLAUDE_CODE_HARNESS
from chat_engine.service.messages import (
    TurnMessages,
    turn_failure_from_event,
    turn_usage_from_event,
)
from chat_engine.service.queue import ChatQueue, QueuedMessage, join_queued
from chat_engine.service.turns import (
    FORGET_CHAT_AFTER_S,
    ChatConflict,
    ChatTurns,
    TurnFailure,
    TurnRecord,
)

STOPPED_MESSAGE = "The chat turn was stopped."
# The message of a runner failure that carries no text of its own.
OPEN_FAILED_MESSAGE = "The chat runner did not answer."
# The error a lost turn ends with when it cannot be re-attached. ``interrupted`` is a contract code.
LOST_MESSAGE = (
    "The chat turn was lost and could not be picked up again. "
    "Send a message to continue."
)
# The compact turn's text. A runner that compacts its own session never reads it.
COMPACT_TEXT = "/compact"
# The code a runner that did not answer ends a turn with.
OPEN_FAILED_CODE = "interrupted"


class TurnRefused(Exception):
    """An app refuses to start a turn. ``code`` is the app's code (for example ``not_resolved``).

    ``detail`` is the app's own error body when it has one, so the app's route can answer with its
    exact body.
    """

    def __init__(
        self, code: str, message: str, status: int = 409, detail: object | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail


class TurnOpenError(Exception):
    """The runner refused the turn. ``code`` is the failure code (for example ``turn_in_progress``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TurnStreamLost(Exception):
    """The turn's stream dropped. The service tries to re-attach it."""


@dataclass(frozen=True)
class PreparedTurn:
    """What a runner needs to run one turn, built by the app's ``prepare_turn``.

    ``text`` is what the agent is sent, and ``message`` is the operator's own words.
    ``fresh_retry`` is the request to run instead when the runner no longer holds ``session_id``
    (``session_not_found``); it is None when there is none. ``context`` is the app's own data for
    the turn, handed back in ``EndedTurn``. ``runner_options`` is opaque to the service: the app's
    runner reads it.
    """

    workspace: Path
    model: str
    effort: str | None
    text: str
    message: str
    session_id: str | None = None
    fresh_turn: bool = False
    fresh_retry: "PreparedTurn | None" = None
    harness: str = CLAUDE_CODE_HARNESS
    compact: bool = False
    compact_trigger: Literal["manual", "idle"] = "manual"
    attachments: tuple[ChatAttachment, ...] = ()
    attachment_set: str | None = None
    context: object | None = None
    runner_options: object | None = None


@dataclass(frozen=True)
class EndedTurn:
    """The facts of one turn that ended after it opened, handed to ``ChatBackend.turn_ended`` once."""

    chat_id: str
    turn_id: str
    state: str
    messages: list[dict[str, object]]
    session_id: str | None
    usage: TurnUsage | None
    # The code of the error the turn ended with, or ``None`` (a lost turn is ``lost_code``).
    error_code: str | None = None
    # The typed failure fields of the terminal event, when it carried one (design D10).
    failure_kind: FailureKind | None = None
    resets_at: int | None = None
    resets_at_is_fallback: bool = False
    # The turn's terminal event was a ``done``, whatever its ``isError``.
    done_seen: bool = False
    # The scope the turn was sent to, and the context of the request in use.
    scope: str = ""
    context: object | None = None
    # False when the runner refused the open: the turn never ran, and ``terminal`` is its error line.
    opened: bool = True
    # The event the turn ended with: the relayed done or error, or the error the module wrote.
    terminal: dict[str, object] | None = None
    # True for a flush turn: it carries the queued messages it was started with.
    flush: bool = False
    # The model and effort the turn ran on, from the request in use.
    model: str | None = None
    effort: str | None = None
    # True for a compact turn: it leaves a small context, so the idle pass forgets the chat.
    compact: bool = False


class ChatBackend(Protocol):
    """What an app supplies. ``lane`` is sync; the other hooks run on the event loop.

    The hooks are coroutines so an app can use a loop-owned session without a worker thread. An
    app that blocks does its own ``asyncio.to_thread`` inside the hook.
    """

    def lane(self, scope: str) -> str:
        """The one-turn-at-a-time key of *scope* (the runner's identifier)."""
        ...

    async def find_chat(self, scope: str, chat_id: str) -> bool:
        """Whether *chat_id* is a stored chat of *scope*. A fast read."""
        ...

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
        """Check, prepare and persist what a turn needs. Raises ``TurnRefused`` to refuse.

        *options* is the app's own request body for this send. A contract send and a retry pass
        ``None``. *compact* names the trigger of a compact turn, or None for an ordinary turn.
        Runs in the turn's background task, never in a contract handler (the 1 s rule).
        """
        ...

    async def turn_ended(self, ended: EndedTurn) -> None:
        """Store the turn once. Awaited before the turn's terminal line is published.

        Called once more for a turn whose open failed, with ``ended.opened`` false.
        """
        ...

    async def session_lost(self, scope: str, chat_id: str) -> None:
        """Forget the stored agent session of *chat_id* after the runner reported it gone."""
        ...


class TurnSource(Protocol):
    """One open turn: its events, its close, and the decisions on its actions."""

    @property
    def closed(self) -> bool: ...

    async def next(self) -> dict[str, object] | None:
        """The next event, or ``None`` once the stream ended or was closed."""
        ...

    def close(self) -> None:
        """Close the stream. Idempotent, and safe to call from any thread."""
        ...

    def decide(self, action_id: str, decision: str) -> None:
        """Pass a decision on *action_id* to the turn."""
        ...


class IdleTracker(Protocol):
    """What ``ChatService`` calls after a turn that opened. ``IdleCompactor`` implements it.

    A structural protocol, so the service does not import the idle pass and the idle pass can
    import the service's types without a cycle.
    """

    async def track(self, ended: "EndedTurn", *, harness: str) -> None:
        """Keep the chat for the idle pass, or forget it after a compact."""
        ...


class TurnRunner(Protocol):
    """Opens turns. An app supplies one; the conformance runner is a scripted one.

    A blocking runner (for example a subprocess or an HTTP client) wraps its own blocking read in
    ``asyncio.to_thread`` inside ``TurnSource.next``.
    """

    async def open(self, request: PreparedTurn) -> TurnSource:
        """Open the turn. May raise ``TurnOpenError`` or ``TurnStreamLost``."""
        ...

    async def attach(
        self, request: PreparedTurn, after: int
    ) -> tuple[TurnSource, dict[str, object]] | None:
        """Re-attach after *after* events were received. ``None`` when it cannot be picked up."""
        ...


@dataclass(eq=False)
class TurnHandle:
    """The service's view of one turn that is not yet ended: its scope, its relay and its gate."""

    scope: str
    chat_id: str
    message: str
    record: TurnRecord
    wait_open: bool
    new_chat: bool
    gate: asyncio.Event
    ready: asyncio.Future[None]
    options: object | None = None
    relay: "_Relay | None" = None
    # How an open failure reaches the caller: raised, or answered as the failed record.
    open_errors: Literal["raise", "stream"] = "raise"
    # The queued messages this turn carries, when it is a flush turn.
    flush: list[QueuedMessage] | None = None
    # The new message of a send (text, model, effort), set only with *flush*. It goes back to the
    # queue when the turn does not open and the open error is not raised to the caller.
    flush_new: tuple[str, str | None, str | None] | None = None
    # The images of this send and their set id. Empty for a text send.
    attachments: tuple[ChatAttachment, ...] = ()
    attachment_set: str | None = None


def attachment_refs(
    attachment_set: str | None, attachments: tuple[ChatAttachment, ...]
) -> list[dict[str, str]]:
    """The stored user-row entries of a send's images: ``{file, name, contentType}``.

    The file is the image's path in the turn's folder, ``<set>/<n>.<ext>`` with n from 1 in send
    order. A send with no images stores no entry.
    """
    if attachment_set is None:
        return []
    return [
        {
            "file": f"{attachment_set}/{number}.{ATTACHMENT_EXTENSIONS[item.content_type]}",
            "name": item.name,
            "contentType": item.content_type,
        }
        for number, item in enumerate(attachments, start=1)
    ]


def _with_attachments(handle: "TurnHandle", request: PreparedTurn) -> PreparedTurn:
    """Set the images of a send on the prepared request and its fresh retry.

    An app's ``prepare_turn`` is not changed. A compact turn never carries images.
    """
    if not handle.attachments or request.compact:
        return request
    fresh = request.fresh_retry
    if fresh is not None:
        fresh = replace(
            fresh,
            attachments=handle.attachments,
            attachment_set=handle.attachment_set,
        )
    return replace(
        request,
        fresh_retry=fresh,
        attachments=handle.attachments,
        attachment_set=handle.attachment_set,
    )


@dataclass
class _Relay:
    """The state of one relayed turn: the request in use, its source and what it has produced."""

    request: PreparedTurn
    source: TurnSource
    messages: TurnMessages
    received: int = 0
    session: str | None = None
    usage: TurnUsage | None = None
    finished: bool = False
    done_seen: bool = False
    # The terminal event came from the runner's stream, so the stream is read to its end.
    streamed_terminal: bool = False
    # The event the turn ended with, relayed or written by the module (EndedTurn.terminal).
    terminal: dict[str, object] | None = None
    # Set once turn_ended has run for this turn, so it runs exactly once.
    ended: bool = False
    state: str = "failed"
    failure: TurnFailure | None = field(
        default_factory=lambda: TurnFailure(
            "internal", "The chat turn stopped unexpectedly."
        )
    )


def _open_failure(error: TurnOpenError | TurnStreamLost) -> TurnFailure:
    if isinstance(error, TurnOpenError):
        return TurnFailure(error.code, error.message)
    return TurnFailure(OPEN_FAILED_CODE, str(error) or OPEN_FAILED_MESSAGE)


def _open_raises(handle: "TurnHandle", error: BaseException) -> bool:
    """Whether a failed open is raised from ``send``. A streamed open error is not."""
    if handle.open_errors == "raise":
        return True
    if isinstance(error, TurnStreamLost):
        return False
    if isinstance(error, TurnOpenError):
        return error.code == "turn_in_progress"
    return True


def _line(event: dict[str, object]) -> str:
    return json.dumps(event, separators=(",", ":"), ensure_ascii=False) + "\n"


def turn_state(record: TurnRecord) -> dict[str, object]:
    """A turn as the contract's ``TurnState`` object."""
    action = record.pending_action
    failure = record.error
    return {
        "turnId": record.turn_id,
        "chatId": record.chat_id,
        "state": record.state,
        "message": record.message,
        "createdAt": record.created_at.isoformat(),
        "endedAt": record.ended_at.isoformat() if record.ended_at is not None else None,
        "pendingAction": (
            {"id": action.id, "name": action.name, "summary": action.summary}
            if action is not None
            else None
        ),
        "error": (
            {"code": failure.code, "message": failure.message}
            if failure is not None
            else None
        ),
    }


class ChatService:
    """The turn lifecycle of every chat of one backend. Loop-owned: call it from the event loop."""

    def __init__(
        self,
        backend: ChatBackend,
        runner: TurnRunner,
        turns: ChatTurns | None = None,
        *,
        reattach_on_stop: bool = True,
        stopped_message: str = STOPPED_MESSAGE,
        lost_code: str = "interrupted",
        lost_message: str = LOST_MESSAGE,
        clock: Callable[[], float] = time.monotonic,
        queue: ChatQueue | None = None,
        flush_options: Callable[[str, list[QueuedMessage]], object | None]
        | None = None,
        turn_fence: Callable[[], TurnRefused | None] | None = None,
        idle: "IdleTracker | None" = None,
    ) -> None:
        self._backend = backend
        self._runner = runner
        # An opt-in check before every turn. A refusal it returns ends the turn through the same
        # path as a refusal from prepare_turn. None: no fence.
        self._turn_fence = turn_fence
        self._turns = turns if turns is not None else ChatTurns()
        # The queued messages of each chat. None: a send during a turn is refused.
        self._queue = queue
        # The app's options for a flush turn, from the messages it carries.
        self._flush_options = flush_options
        # The message of the line a stopped turn ends with (the app's wording).
        self._stopped_message = stopped_message
        # A lost turn's error code and message.
        self._lost_code = lost_code
        self._lost_message = lost_message
        # A chat re-attaches after an operator stop, since the stop may have raced a shutdown that
        # left the turn running. An app that ends a stop at once sets this false.
        self._reattach_on_stop = reattach_on_stop
        # Pending chat id -> the clock reading when it was allocated.
        self._pending: dict[str, float] = {}
        self._clock = clock
        self._handles: dict[str, TurnHandle] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        # The loop the turns run on. Set by ``send``; a stop from another thread uses it.
        self._loop: asyncio.AbstractEventLoop | None = None
        # The idle tracker of this service, when the app runs the idle pass.
        self._idle = idle
        self._turns.on_queued_stopped(self._queued_stopped)

    @property
    def stopped_message(self) -> str:
        """The text of a stopped turn's line, the app's own wording."""
        return self._stopped_message

    @property
    def turns(self) -> ChatTurns:
        """The turn registry this service runs on."""
        return self._turns

    # Chats

    def start_chat(self) -> str:
        """Allocate a chat id in memory. It is stored by its first turn, not here.

        An id that gets no turn within ``FORGET_CHAT_AFTER_S`` is dropped here, so it answers
        ``not_found`` as it does after a restart.
        """
        now = self._clock()
        for stale in [
            chat_id
            for chat_id, created in self._pending.items()
            if now - created > FORGET_CHAT_AFTER_S
        ]:
            del self._pending[stale]
        chat_id = str(uuid4())
        self._pending[chat_id] = now
        return chat_id

    async def chat_exists(self, scope: str, chat_id: str) -> bool:
        if chat_id in self._pending or self._turns.has_chat(chat_id):
            return True
        return await self._backend.find_chat(scope, chat_id)

    def latest(self, chat_id: str) -> TurnRecord | None:
        return self._turns.latest(chat_id)

    def turn(self, chat_id: str, turn_id: str) -> TurnRecord | None:
        return self._turns.get(chat_id, turn_id)

    def follow(self, chat_id: str, turn_id: str) -> TurnRecord | None:
        """The turn whose log a reader follows, or ``None`` when the registry does not hold it."""
        return self._turns.get(chat_id, turn_id)

    # Turns

    async def send(
        self,
        scope: str,
        chat_id: str,
        message: str,
        *,
        wait_open: bool = False,
        when_busy: Literal["refuse", "queue"] = "queue",
        options: object | None = None,
        open_errors: Literal["raise", "stream"] = "raise",
        flush: list[QueuedMessage] | None = None,
        flush_new: tuple[str, str | None, str | None] | None = None,
        attachments: tuple[ChatAttachment, ...] = (),
        compact: Literal["manual", "idle"] | None = None,
    ) -> TurnRecord:
        """Start a turn on *chat_id*. Raises ``ChatConflict`` when the chat has an open turn.

        A lane held by another chat queues the turn (``queue``) or refuses it (``refuse``, 409).
        With *wait_open*, the call returns once the turn opened, and raises what the open raised.
        With ``open_errors="stream"``, a runner open failure is not raised: the call returns the
        failed record, whose log holds the error line. A ``turn_in_progress`` refusal and
        ``TurnRefused`` are raised either way. *options* goes to ``ChatBackend.prepare_turn``.
        *flush* marks the turn as one that carries these queued messages. *flush_new* is the
        (text, model, effort) of the new message in a queued send. *attachments* are the images of
        the send; each send with images gets a new set id. *compact* names a compact turn's trigger.
        """
        lane = self._backend.lane(scope)
        record = self._turns.create(
            chat_id,
            lane,
            message,
            queue=when_busy == "queue",
            attachments=attachments,
        )
        attachment_set = uuid4().hex if attachments else None
        loop = asyncio.get_running_loop()
        self._loop = loop
        handle = TurnHandle(
            scope=scope,
            chat_id=chat_id,
            message=message,
            record=record,
            wait_open=wait_open,
            new_chat=chat_id in self._pending,
            gate=asyncio.Event(),
            ready=loop.create_future(),
            options=options,
            open_errors=open_errors,
            flush=flush,
            flush_new=flush_new,
            attachments=attachments,
            attachment_set=attachment_set,
        )
        if record.state == "queued":
            position = self._turns.position(record.turn_id)
            record.log.append(QueuedEvent(position=position).to_json_line())
        else:
            handle.gate.set()
        self._handles[record.turn_id] = handle
        task = loop.create_task(self._drive(handle, compact))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if wait_open:
            await handle.ready
        return record

    async def retry(self, scope: str, chat_id: str, turn_id: str) -> TurnRecord:
        """Start a new turn with the message of the chat's latest failed or stopped turn."""
        original = self._turns.retry_source(chat_id, turn_id)
        # Retry sends the images again under a new set id.
        return await self.send(
            scope, chat_id, original.message, attachments=original.attachments
        )

    async def compact(
        self,
        scope: str,
        chat_id: str,
        *,
        trigger: Literal["manual", "idle"] = "manual",
    ) -> TurnRecord:
        """Compact the chat's session as a turn. Refuses with ``turn_in_progress`` when busy.

        *trigger* is who asked. The turn's compact event carries it.
        """
        return await self.send(
            scope,
            chat_id,
            COMPACT_TEXT,
            wait_open=True,
            when_busy="refuse",
            compact=trigger,
        )

    # Queued messages

    async def submit(
        self,
        scope: str,
        chat_id: str,
        message: str,
        *,
        model: str | None = None,
        effort: str | None = None,
        wait_open: bool = False,
        when_busy: Literal["refuse", "queue"] = "queue",
        options: object | None = None,
        open_errors: Literal["raise", "stream"] = "raise",
        attachments: tuple[ChatAttachment, ...] = (),
    ) -> TurnRecord | QueuedMessage:
        """Send *message*, or queue it while the chat's own turn runs.

        With a queue: a chat with an open turn stores the message and returns it as a
        ``QueuedMessage``. Otherwise the leftover queued messages, if any, go out with *message*
        as one flush turn, and the call returns the started record as ``send`` does. Without a
        queue this is ``send``. *model* and *effort* are kept on a queued message.

        When that flush turn does not open: the leftovers go back to the queue as before, and the
        new message too, at the tail with its model and effort, unless the open error is raised to
        the caller (``wait_open`` and an error ``_open_raises`` raises). In that case the caller
        gets the error and nothing is queued.
        """
        queue = self._queue
        if queue is None:
            return await self.send(
                scope,
                chat_id,
                message,
                wait_open=wait_open,
                when_busy=when_busy,
                options=options,
                open_errors=open_errors,
                attachments=attachments,
            )
        if attachments and self._turns.has_open_turn(chat_id):
            # A send with images is never queued: the queue holds text only.
            raise ChatConflict(
                "turn_in_progress", "a turn of this chat is not terminal"
            )
        if self._turns.has_open_turn(chat_id):
            queued = await queue.add(chat_id, message, model=model, effort=effort)
            if not self._turns.has_open_turn(chat_id):
                # The turn ended while the message was stored, so no flush will take it.
                self._schedule_flush(scope, chat_id)
            return queued
        leftovers = await queue.take(chat_id)
        if not leftovers:
            return await self.send(
                scope,
                chat_id,
                message,
                wait_open=wait_open,
                when_busy=when_busy,
                options=options,
                open_errors=open_errors,
                attachments=attachments,
            )
        try:
            return await self.send(
                scope,
                chat_id,
                join_queued([leftover.text for leftover in leftovers] + [message]),
                wait_open=wait_open,
                when_busy=when_busy,
                options=options,
                open_errors=open_errors,
                flush=leftovers,
                flush_new=(message, model, effort),
                attachments=attachments,
            )
        except ChatConflict:
            # No turn was created, so no turn will hand the leftovers back.
            logger.warning("chat {} is busy; queued messages returned", chat_id)
            await queue.restore(chat_id, leftovers)
            raise

    async def take_queued(self, chat_id: str) -> list[QueuedMessage]:
        """Take every queued message of the chat, for Stop (D9). Empty without a queue."""
        if self._queue is None:
            return []
        return await self._queue.take(chat_id)

    async def queued_messages(self, chat_id: str) -> list[QueuedMessage]:
        """The chat's queued messages, oldest first. Empty without a queue."""
        if self._queue is None:
            return []
        return await self._queue.pending(chat_id)

    def _schedule_flush(self, scope: str, chat_id: str) -> None:
        """Run ``_flush`` as a loop task, tracked like a turn's task."""
        task = asyncio.get_running_loop().create_task(self._flush(scope, chat_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _flush(self, scope: str, chat_id: str) -> None:
        """Send the chat's queued messages as one turn, joined by line breaks.

        A send that finds the chat busy (a turn started between the take and the send) gives the
        messages back.
        """
        queue = self._queue
        if queue is None:
            return
        try:
            messages = await queue.take(chat_id)
        except Exception:
            # The messages stay in the queue when the take itself failed (nothing was deleted).
            logger.exception("could not take the queued messages of chat {}", chat_id)
            return
        if not messages:
            return
        options = (
            self._flush_options(scope, messages)
            if self._flush_options is not None
            else None
        )
        try:
            await self.send(
                scope,
                chat_id,
                join_queued([message.text for message in messages]),
                when_busy="queue",
                options=options,
                flush=messages,
            )
        except ChatConflict:
            logger.warning("chat {} is busy; queued messages returned", chat_id)
            await queue.restore(chat_id, messages)

    async def _restore_unopened(
        self,
        handle: "TurnHandle",
        reason: str,
        error: BaseException | None = None,
    ) -> None:
        """Give a flush turn's messages back when the turn did not open. Before its settle.

        Runs before the open's outcome is answered, so a caller that sees the error also sees the
        queue with the messages in it. *error* is the open's error, or None when nothing is
        raised (a turn stopped while it queued). A queued send's new message goes back to the tail
        of the queue too, unless the error is raised to the caller (then the caller has it).
        """
        if handle.flush is None or self._queue is None:
            return
        logger.warning(
            "chat {} turn {} did not open ({}); queued messages returned",
            handle.chat_id,
            handle.record.turn_id,
            reason,
        )
        try:
            await self._queue.restore(handle.chat_id, handle.flush)
        except Exception:
            logger.exception(
                "could not return queued messages of chat {}", handle.chat_id
            )
        raised = error is not None and handle.wait_open and _open_raises(handle, error)
        # A send with images is not queued again: its failed record holds them for Retry (D4).
        if handle.flush_new is None or raised or handle.attachments:
            return
        text, model, effort = handle.flush_new
        logger.warning(
            "chat {} turn {} did not open ({}); the new message is queued again",
            handle.chat_id,
            handle.record.turn_id,
            reason,
        )
        try:
            await self._queue.add(handle.chat_id, text, model=model, effort=effort)
        except Exception:
            logger.exception(
                "could not queue the new message of chat {}", handle.chat_id
            )

    def turn_messages(self, turn_id: str) -> list[dict[str, Any]] | None:
        """A copy of the messages the running turn has relayed so far, or None.

        A turn's rows are stored only at turn end, so a check that runs mid-turn reads them here.
        None when the turn has no handle or no relay yet. The copy keeps the relay unchanged.
        """
        handle = self._handles.get(turn_id)
        if handle is None or handle.relay is None:
            return None
        return copy.deepcopy(handle.relay.messages.messages())

    def stop_turn(self, chat_id: str, turn_id: str) -> TurnRecord | None:
        """Stop a non-terminal turn. ``None`` when unknown; ``ChatConflict`` 409 when terminal.

        A queued turn ends ``stopped`` at once and never opens. A running turn is asked to stop,
        and its state changes when its stream ends.
        """
        record = self._turns.get(chat_id, turn_id)
        if record is None:
            return None
        if record.terminal:
            raise ChatConflict("no_turn_in_progress", "the turn is not running")
        if record.state == "queued":
            # The registry's hook finishes the stream of a queued turn (``_queued_stopped``).
            self._turns.end_queued(turn_id)
        else:
            self._turns.request_stop(turn_id)
        return record

    def _queued_stopped(self, record: TurnRecord) -> None:
        """A stop ended a queued turn. Any thread may call this: the finish runs on the loop."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._finish_queued, record)

    def _finish_queued(self, record: TurnRecord) -> None:
        """End the stream of a queued turn that was stopped before it opened."""
        record.log.append(
            _line(
                {"type": "error", "code": "aborted", "message": self._stopped_message}
            )
        )
        record.log.end()
        handle = self._handles.pop(record.turn_id, None)
        if handle is not None:
            self._settle(handle)
            handle.gate.set()

    def decide(
        self,
        chat_id: str,
        turn_id: str,
        action_id: str,
        decision: Literal["apply", "deny"],
    ) -> TurnRecord:
        """Record the decision on the pending action and pass it to the turn source.

        Raises ``ChatConflict`` 409 ``action_not_pending`` when *action_id* is not the pending one.
        """
        record = self._turns.decide(chat_id, turn_id, action_id)
        record.log.append(
            ActionResultEvent(id=action_id, decision=decision).to_json_line()
        )
        handle = self._handles.get(turn_id)
        if handle is not None and handle.relay is not None:
            handle.relay.source.decide(action_id, decision)
        return record

    def stop_lane(self, lane: str) -> bool:
        """Stop the lane's turn now or at attach, and end its queued turns. ``False`` when none."""
        return self._turns.request_stop_lane(lane)

    def running(self, lane: str) -> bool:
        return self._turns.lane_owner(lane) is not None or self._turns.is_held(lane)

    def held(self) -> bool:
        """True while the turn fence refuses a turn, so the idle pass waits."""
        return self._turn_fence is not None and self._turn_fence() is not None

    @asynccontextmanager
    async def hold_lane(self, lane: str) -> AsyncIterator[None]:
        """Hold *lane* for the block: turns on it queue or are refused. Raises 409 when it is busy.

        On exit the lane is released, and a turn queued behind the hold starts.
        """
        self._turns.hold(lane)
        try:
            yield
        finally:
            promoted = self._turns.release(lane)
            if promoted is not None:
                waiting = self._handles.get(promoted.turn_id)
                if waiting is not None:
                    waiting.gate.set()

    # The background turn

    async def _drive(
        self, handle: TurnHandle, compact: Literal["manual", "idle"] | None = None
    ) -> None:
        await handle.gate.wait()
        if handle.record.terminal:
            # Stopped while it queued: stop_turn ended it and never opened it. Nothing is
            # raised to the caller, so a queued send's new message is queued again too.
            await self._restore_unopened(handle, "stopped while queued", None)
            self._settle(handle)
            return
        await self._run(handle, compact)

    async def _run(
        self, handle: TurnHandle, compact: Literal["manual", "idle"] | None = None
    ) -> None:
        record = handle.record
        relay: _Relay | None = None
        failure: TurnFailure | None = TurnFailure(
            "internal", "The chat turn stopped unexpectedly."
        )
        state = "failed"
        # The open's error, answered in the finally after the turn finishes.
        open_error: BaseException | None = None
        try:
            try:
                if self._turn_fence is not None:
                    fenced = self._turn_fence()
                    if fenced is not None:
                        raise fenced
                request = await self._backend.prepare_turn(
                    handle.scope,
                    handle.chat_id,
                    handle.message,
                    new_chat=handle.new_chat,
                    options=handle.options,
                    compact=compact,
                )
                request = _with_attachments(handle, request)
            except TurnRefused as refused:
                failure = TurnFailure(refused.code, refused.message)
                open_error = refused
                await self._restore_unopened(handle, refused.code, refused)
                record.log.append(
                    _line(
                        {
                            "type": "error",
                            "code": refused.code,
                            "message": refused.message,
                        }
                    )
                )
                return
            self._pending.pop(handle.chat_id, None)

            try:
                current, source, buffered = await self._open(handle, request)
            except (TurnOpenError, TurnStreamLost) as error:
                failure = _open_failure(error)
                terminal: dict[str, object] = {
                    "type": "error",
                    "code": failure.code,
                    "message": failure.message,
                }
                # A turn_in_progress refusal stores nothing: the turn never became one.
                if not (
                    isinstance(error, TurnOpenError)
                    and error.code == "turn_in_progress"
                ):
                    await self._end_unopened(handle, request, failure, terminal)
                await self._restore_unopened(handle, failure.code, error)
                # Stored before its error line is published (as _relay_event does).
                record.log.append(_line(terminal))
                open_error = error
                return
            self._settle(handle)
            relay = _Relay(
                request=current,
                source=source,
                messages=TurnMessages(
                    current.text,
                    current.message,
                    current.fresh_turn,
                    record.created_at,
                    attachments=attachment_refs(
                        current.attachment_set, current.attachments
                    ),
                ),
            )
            handle.relay = relay
            self._turns.attach_stop(record.turn_id, source.close)
            for event in buffered:
                await self._relay_event(handle, relay, event)
            await self._pump(handle, relay)
            if relay.streamed_terminal:
                # The terminal event is out: read the stream to its end, unrelayed.
                await self._drain(relay.source)
            state, failure = relay.state, relay.failure
        except Exception as error:
            logger.exception(
                "chat turn {} for {} stopped unexpectedly",
                record.turn_id,
                handle.chat_id,
            )
            if relay is None:
                await self._restore_unopened(handle, "internal", error)
            # A caller waiting for the open gets the error, answered in the finally.
            open_error = error
        finally:
            if relay is not None:
                relay.source.close()
                await self._end(handle, relay)
            promoted = self._turns.finish(
                record.turn_id, state, failure if state == "failed" else None
            )
            if state == "done":
                # A turn that ended done keeps no bytes.
                record.attachments = ()
            self._handles.pop(record.turn_id, None)
            record.log.end()
            # Answered after the turn is finished, so the caller sees it terminal and its lane free.
            self._settle(handle, open_error)
            if promoted is not None:
                waiting = self._handles.get(promoted.turn_id)
                if waiting is not None:
                    waiting.gate.set()
            # The queue flushes after a turn that opened and ended done or failed. A stopped turn
            # hands its queue back, and a flush turn that did not open is not retried.
            flush_unopened = handle.flush is not None and relay is None
            if self._queue is not None and state != "stopped" and not flush_unopened:
                self._schedule_flush(handle.scope, handle.chat_id)

    async def _end_unopened(
        self,
        handle: TurnHandle,
        request: PreparedTurn,
        failure: TurnFailure,
        terminal: dict[str, object],
    ) -> None:
        """The one ``turn_ended`` call of a turn whose open failed. A storage failure is logged."""
        messages = TurnMessages(
            request.text,
            request.message,
            request.fresh_turn,
            handle.record.created_at,
            attachments=attachment_refs(request.attachment_set, request.attachments),
        )
        messages.add(terminal)
        ended = EndedTurn(
            chat_id=handle.chat_id,
            turn_id=handle.record.turn_id,
            state="failed",
            messages=messages.messages(),
            session_id=None,
            usage=None,
            error_code=failure.code,
            scope=handle.scope,
            context=request.context,
            opened=False,
            terminal=terminal,
            flush=handle.flush is not None,
            model=request.model,
            effort=request.effort,
            compact=request.compact,
        )
        try:
            await self._backend.turn_ended(ended)
        except Exception:
            logger.exception("could not store chat turn {}", handle.record.turn_id)
            return
        await self._track_idle(ended, request)

    @staticmethod
    async def _drain(source: TurnSource) -> None:
        """Read a stream to its end and drop the events. A stream that fails here is done."""
        while True:
            try:
                event = await source.next()
            except (TurnOpenError, TurnStreamLost):
                return
            if event is None:
                return

    async def _open(
        self, handle: TurnHandle, request: PreparedTurn
    ) -> tuple[PreparedTurn, TurnSource, list[dict[str, object]]]:
        """Open the turn and read to its first non-meta event. One fresh retry on session_not_found."""
        current = request
        while True:
            source = await self._runner.open(current)
            buffered: list[dict[str, object]] = []
            try:
                while True:
                    event = await source.next()
                    if event is None:
                        break
                    buffered.append(event)
                    if event.get("type") != "meta":
                        break
            except TurnOpenError:
                source.close()
                raise
            except TurnStreamLost:
                if not buffered:
                    source.close()
                    raise
                # The runner accepted the turn, then dropped: the relay re-attaches.
                return current, source, buffered
            last = buffered[-1] if buffered else None
            if (
                last is not None
                and last.get("type") == "error"
                and last.get("code") == "session_not_found"
                and current.session_id is not None
                and current.fresh_retry is not None
            ):
                source.close()
                logger.warning(
                    "chat session for {} not found; retrying fresh", handle.chat_id
                )
                await self._backend.session_lost(handle.scope, handle.chat_id)
                current = current.fresh_retry
                continue
            return current, source, buffered

    async def _pump(self, handle: TurnHandle, relay: _Relay) -> None:
        """Relay events until the turn's terminal event, re-attaching when the stream is lost.

        Stop rules. A stop that closed the stream ends the turn as a stop does: when the re-attach
        fails or succeeds, the turn ends with no line of its own. A stop that arrives while the
        turn is re-attached ends it ``aborted``. An app with ``reattach_on_stop`` false ends a stop
        at once with ``aborted``.
        """
        record = handle.record
        while not relay.finished:
            try:
                event = await relay.source.next()
            except TurnOpenError as error:
                await self._relay_error(
                    handle, relay, error.code, error.message, "failed"
                )
                return
            except TurnStreamLost:
                event = None
            if event is not None:
                await self._relay_event(handle, relay, event)
                continue
            stopped = record.stop_pending
            if stopped and not self._reattach_on_stop:
                await self._relay_error(
                    handle, relay, "aborted", self._stopped_message, "stopped"
                )
                return
            outcome = await self._runner.attach(relay.request, relay.received)
            if outcome is None:
                if stopped:
                    await self._end_quietly(handle, relay, "stopped")
                else:
                    logger.warning(
                        "chat turn {} for {} could not be re-attached",
                        record.turn_id,
                        handle.chat_id,
                    )
                    await self._relay_error(
                        handle, relay, self._lost_code, self._lost_message, "failed"
                    )
                return
            source, first = outcome
            relay.source = source
            handle.relay = relay
            self._turns.attach_stop(record.turn_id, source.close)
            if stopped:
                source.close()
                await self._end_quietly(handle, relay, "stopped")
                return
            if record.stop_pending:
                # Stopped while the turn was re-attached: the new stream closes, aborted.
                source.close()
                await self._relay_error(
                    handle, relay, "aborted", self._stopped_message, "stopped"
                )
                return
            await self._relay_event(handle, relay, first)

    async def _relay_event(
        self, handle: TurnHandle, relay: _Relay, event: dict[str, object]
    ) -> None:
        if event.get("type") == "compact" and relay.request.compact_trigger == "idle":
            # The harness reports every compact as manual; an idle turn's is relayed as idle.
            event = {**event, "trigger": "idle"}
        relay.received += 1
        session = event.get("sessionId")
        if isinstance(session, str):
            relay.session = session
        relay.messages.add(event)
        kind = event.get("type")
        if kind == "action":
            self._turns.set_action(
                handle.record.turn_id,
                ActionEvent(
                    id=str(event.get("id", "")),
                    name=str(event.get("name", "")),
                    summary=str(event.get("summary", "")),
                ),
            )
        elif kind == "done":
            relay.usage = turn_usage_from_event(event)
            relay.finished = True
            relay.done_seen = True
            relay.streamed_terminal = True
            relay.terminal = event
            if event.get("isError") is True:
                relay.state = "failed"
                relay.failure = TurnFailure("agent_error", str(event.get("result", "")))
            else:
                relay.state = "done"
                relay.failure = None
        elif kind == "error":
            relay.finished = True
            relay.streamed_terminal = True
            relay.terminal = event
            code = event.get("code")
            if code == "aborted":
                relay.state, relay.failure = "stopped", None
            else:
                relay.state = "failed"
                relay.failure = TurnFailure(
                    code if isinstance(code, str) else "error",
                    str(event.get("message", "")),
                )
        if relay.finished:
            # The turn is stored before its terminal line is published, so a reader that sees
            # the terminal line reads the stored messages.
            await self._end(handle, relay)
        handle.record.log.append(_line(event))

    async def _relay_error(
        self, handle: TurnHandle, relay: _Relay, code: str, message: str, state: str
    ) -> None:
        """End the turn with an error line. The line is part of the stored turn, as the events are."""
        relay.finished = True
        relay.state = state
        relay.failure = TurnFailure(code, message) if state == "failed" else None
        event: dict[str, object] = {"type": "error", "code": code, "message": message}
        relay.terminal = event
        relay.messages.add(event)
        await self._end(handle, relay)
        handle.record.log.append(_line(event))

    async def _end_quietly(self, handle: TurnHandle, relay: _Relay, state: str) -> None:
        """End the turn without a line: a stop that closed the stream, re-attach not needed."""
        relay.finished = True
        relay.state = state
        relay.failure = None
        await self._end(handle, relay)

    async def _end(self, handle: TurnHandle, relay: _Relay) -> None:
        """The one ``turn_ended`` call of a turn that opened. A storage failure is logged."""
        if relay.ended:
            return
        relay.ended = True
        failure_kind, resets_at, resets_at_is_fallback = (
            turn_failure_from_event(relay.terminal)
            if relay.terminal is not None
            else (None, None, False)
        )
        ended = EndedTurn(
            chat_id=handle.chat_id,
            turn_id=handle.record.turn_id,
            state=relay.state,
            messages=relay.messages.messages(),
            session_id=relay.session,
            usage=relay.usage,
            error_code=relay.failure.code if relay.failure is not None else None,
            failure_kind=failure_kind,
            resets_at=resets_at,
            resets_at_is_fallback=resets_at_is_fallback,
            done_seen=relay.done_seen,
            scope=handle.scope,
            context=relay.request.context,
            terminal=relay.terminal,
            flush=handle.flush is not None,
            model=relay.request.model,
            effort=relay.request.effort,
            compact=relay.request.compact,
        )
        try:
            await self._backend.turn_ended(ended)
        except Exception:
            logger.exception("could not store chat turn {}", handle.record.turn_id)
            return
        await self._track_idle(ended, relay.request)

    async def _track_idle(self, ended: EndedTurn, request: PreparedTurn) -> None:
        """Hand the ended turn to the idle tracker. A failure is logged, as a storage failure is."""
        if self._idle is None:
            return
        try:
            await self._idle.track(ended, harness=request.harness)
        except Exception:
            logger.exception("could not track the idle state of chat {}", ended.chat_id)

    @staticmethod
    def _settle(handle: TurnHandle, error: BaseException | None = None) -> None:
        """Answer the open's outcome once: an error for ``wait_open`` callers, else a plain result."""
        if handle.ready.done():
            return
        if error is not None and handle.wait_open and _open_raises(handle, error):
            handle.ready.set_exception(error)
        else:
            handle.ready.set_result(None)
