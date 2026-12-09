"""The chat turn registry: turn records, per-lane queueing, holds and action decisions.

``ChatTurns`` keys turn records by chat and turn id, and queues turns per lane, so one lane runs
one turn at a time. A turn record keeps its log after it ends, so a reader can replay it. Every
chat backend runs its turns through this registry.
"""

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from chat_engine.attachments import ChatAttachment
from chat_engine.events import ActionEvent
from chat_engine.service.turn_log import TurnLog


def utcnow() -> datetime:
    """The current UTC time. Tests replace it with a fixed clock."""
    return datetime.now(UTC)


# The states a chat turn moves through (contract TurnStateValue).
TurnStateName = Literal[
    "queued", "running", "awaiting_action", "done", "failed", "stopped"
]
TERMINAL_STATES: frozenset[str] = frozenset({"done", "failed", "stopped"})
# The newest turns a chat keeps in memory, and how long a chat with no running turn is kept
# after its last turn ended.
RETAINED_TURNS_PER_CHAT = 20
FORGET_CHAT_AFTER_S = 3600.0


class ChatConflict(Exception):
    """A request the registry refuses. ``code`` is the contract error code (HTTP 409)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TurnFailure:
    """Why a turn ended ``failed``: a code and a message (contract TurnError)."""

    code: str
    message: str


@dataclass
class TurnRecord:
    """One chat turn: its state, its operator message, its pending action and its log."""

    turn_id: str
    chat_id: str
    lane: str
    message: str
    state: str
    created_at: datetime
    log: TurnLog = field(repr=False)
    ended_at: datetime | None = None
    pending_action: ActionEvent | None = None
    error: TurnFailure | None = None
    # The callback that stops the turn's stream, attached once the stream opens.
    stop: Callable[[], None] | None = field(default=None, repr=False)
    # A stop requested before the stream attached. Every later attach honours it.
    stop_pending: bool = False
    # The images of the send, kept so Retry sends them again. Dropped when the turn ends done.
    attachments: tuple[ChatAttachment, ...] = field(default=(), repr=False)

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES


class ChatTurns:
    """The turn records of every chat, safe to touch from any thread.

    A chat holds at most one non-terminal turn. A lane (the runner's identifier) runs one turn at
    a time; a turn that finds its lane held is queued in FIFO order when the caller allows it, and
    ``finish`` returns the queued turn that now owns the lane, so the caller can start it.
    Turn records stay after their turn ends, so a reader can replay them. The newest
    ``RETAINED_TURNS_PER_CHAT`` turns of a chat are kept, and a chat with no running turn is
    forgotten ``FORGET_CHAT_AFTER_S`` after its last turn ended.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chats: dict[str, list[TurnRecord]] = {}
        self._ended_at: dict[str, datetime] = {}
        self._turns: dict[str, TurnRecord] = {}
        self._owner: dict[str, str] = {}
        self._queues: dict[str, deque[str]] = {}
        # Lanes held for a multi-step operation. A held lane has no owner.
        self._held: set[str] = set()
        # Called with each queued turn that a stop ended, from any thread (see end_queued).
        self._queued_stopped: Callable[[TurnRecord], None] | None = None

    def on_queued_stopped(self, hook: Callable[[TurnRecord], None]) -> None:
        """Register the callback that finishes a queued turn ended by a stop (the service's)."""
        self._queued_stopped = hook

    def create(
        self,
        chat_id: str,
        lane: str,
        message: str,
        *,
        queue: bool,
        attachments: tuple[ChatAttachment, ...] = (),
    ) -> TurnRecord:
        """Record a new turn. It runs at once when its lane is free, else it queues.

        Raises ``ChatConflict`` 409 ``turn_in_progress`` when the chat has a turn that is not
        terminal, or when the lane is held and *queue* is false.
        """
        with self._lock:
            self._forget_stale_locked()
            if self._has_open_turn_locked(chat_id):
                raise ChatConflict(
                    "turn_in_progress", "a turn of this chat is not terminal"
                )
            record = TurnRecord(
                turn_id=str(uuid4()),
                chat_id=chat_id,
                lane=lane,
                message=message,
                state="running",
                created_at=utcnow(),
                log=TurnLog(message),
                attachments=attachments,
            )
            if lane in self._owner or lane in self._held:
                if not queue:
                    raise ChatConflict(
                        "turn_in_progress",
                        "a chat turn is still running in this lane",
                    )
                record.state = "queued"
                self._queues.setdefault(lane, deque()).append(record.turn_id)
            else:
                self._owner[lane] = record.turn_id
            self._chats.setdefault(chat_id, []).append(record)
            self._turns[record.turn_id] = record
            self._trim_locked(chat_id)
            return record

    def position(self, turn_id: str) -> int:
        """The place of a queued turn in its lane's queue, from 1 (contract ``queued``)."""
        with self._lock:
            record = self._turns[turn_id]
            return self._queues[record.lane].index(turn_id) + 1

    def get(self, chat_id: str, turn_id: str) -> TurnRecord | None:
        """The turn *turn_id* of *chat_id*, or ``None`` when the registry does not hold it."""
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.chat_id != chat_id:
                return None
            return record

    def latest(self, chat_id: str) -> TurnRecord | None:
        with self._lock:
            turns = self._chats.get(chat_id)
            return turns[-1] if turns else None

    def has_chat(self, chat_id: str) -> bool:
        with self._lock:
            return chat_id in self._chats

    def has_open_turn(self, chat_id: str) -> bool:
        with self._lock:
            return self._has_open_turn_locked(chat_id)

    def __contains__(self, lane: object) -> bool:
        """True while *lane* has a non-terminal turn (running or queued) or is held."""
        if not isinstance(lane, str):
            return False
        with self._lock:
            return (
                lane in self._owner
                or bool(self._queues.get(lane))
                or lane in self._held
            )

    def hold(self, lane: str) -> None:
        """Hold *lane* for an app's own operation. New turns on it queue or are refused.

        Raises ``ChatConflict`` 409 ``turn_in_progress`` when the lane has a running turn, queued
        turns, or is already held.
        """
        with self._lock:
            if lane in self._owner or self._queues.get(lane) or lane in self._held:
                raise ChatConflict(
                    "turn_in_progress", "a chat turn is still running in this lane"
                )
            self._held.add(lane)

    def release(self, lane: str) -> TurnRecord | None:
        """Unhold *lane* and promote its first queued turn, as ``finish`` does. Returns that turn."""
        with self._lock:
            self._held.discard(lane)
            if lane in self._owner:
                return None
            return self._promote_locked(lane)

    def is_held(self, lane: str) -> bool:
        with self._lock:
            return lane in self._held

    def lane_owner(self, lane: str) -> TurnRecord | None:
        """The turn that holds *lane* (running or awaiting an action), or ``None``."""
        with self._lock:
            turn_id = self._owner.get(lane)
            return self._turns[turn_id] if turn_id is not None else None

    def attach_stop(self, turn_id: str, stop: Callable[[], None]) -> None:
        """Set the stop callback of a turn. It runs at once when a stop was already requested."""
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.terminal:
                return
            record.stop = stop
            pending = record.stop_pending
        if pending:
            stop()

    def request_stop(self, turn_id: str) -> bool:
        """Stop a non-terminal turn now, or as soon as its stream attaches.

        The request outlives the callback: a callback attached later runs at once. ``False``
        when the turn is unknown or already ended.
        """
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.terminal:
                return False
            record.stop_pending = True
            callback = record.stop
        if callback is not None:
            callback()
        return True

    def end_queued(self, turn_id: str) -> TurnRecord | None:
        """Stop a queued turn without giving it the lane. ``None`` when it is not queued.

        The registered hook then finishes the turn's stream, so every reader sees its end.
        """
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.state != "queued":
                return None
            self._queues[record.lane].remove(turn_id)
            record.state = "stopped"
            record.ended_at = utcnow()
            self._mark_ended_locked(record)
        if self._queued_stopped is not None:
            self._queued_stopped(record)
        return record

    def request_stop_lane(self, lane: str) -> bool:
        """Stop the lane's running turn now or at attach, and end its queued turns.

        ``True`` when a turn of *lane* was asked to stop or ended. ``False`` when none was open.
        """
        with self._lock:
            owner_id = self._owner.get(lane)
            queued = list(self._queues.get(lane, ()))
        stopped = owner_id is not None and self.request_stop(owner_id)
        for turn_id in queued:
            if self.end_queued(turn_id) is not None:
                stopped = True
        return stopped

    def set_action(self, turn_id: str, action: ActionEvent) -> bool:
        """Put a running turn in ``awaiting_action`` with *action* pending."""
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.terminal:
                return False
            record.state = "awaiting_action"
            record.pending_action = action
            return True

    def decide(self, chat_id: str, turn_id: str, action_id: str) -> TurnRecord:
        """Clear the pending action when *action_id* is it, else raise ``action_not_pending``."""
        with self._lock:
            record = self._turns.get(turn_id)
            if record is None or record.chat_id != chat_id:
                raise ChatConflict("not_found", "no such turn")
            if record.pending_action is None or record.pending_action.id != action_id:
                raise ChatConflict(
                    "action_not_pending", "the action is not pending on this turn"
                )
            record.pending_action = None
            record.state = "running"
            return record

    def retry_source(self, chat_id: str, turn_id: str) -> TurnRecord:
        """The turn a retry repeats. Raises 409 when a turn is open or the turn is not retryable.

        Retry is allowed on the chat's latest turn only, and only when it failed or stopped.
        """
        with self._lock:
            if self._has_open_turn_locked(chat_id):
                raise ChatConflict(
                    "turn_in_progress", "a turn of this chat is not terminal"
                )
            turns = self._chats.get(chat_id, [])
            record = self._turns.get(turn_id)
            if (
                record is None
                or record.chat_id != chat_id
                or not turns
                or turns[-1] is not record
                or record.state not in ("failed", "stopped")
            ):
                raise ChatConflict(
                    "turn_not_retryable",
                    "only the latest turn of a chat can be retried, and only when it failed or stopped",
                )
            return record

    def finish(
        self, turn_id: str, state: str, error: TurnFailure | None = None
    ) -> TurnRecord | None:
        """End a running turn in *state*. Returns the queued turn that now holds the lane, if any."""
        with self._lock:
            record = self._turns[turn_id]
            record.state = state
            record.error = error if state == "failed" else None
            record.pending_action = None
            record.stop = None
            record.ended_at = utcnow()
            promoted: TurnRecord | None = None
            if self._owner.get(record.lane) == turn_id:
                del self._owner[record.lane]
                promoted = self._promote_locked(record.lane)
            self._mark_ended_locked(record)
            return promoted

    def _promote_locked(self, lane: str) -> TurnRecord | None:
        queue = self._queues.get(lane)
        while queue:
            record = self._turns.get(queue.popleft())
            if record is not None and record.state == "queued":
                record.state = "running"
                self._owner[lane] = record.turn_id
                return record
        return None

    def _has_open_turn_locked(self, chat_id: str) -> bool:
        return any(not turn.terminal for turn in self._chats.get(chat_id, []))

    def _mark_ended_locked(self, record: TurnRecord) -> None:
        if record.ended_at is not None:
            self._ended_at[record.chat_id] = record.ended_at
        self._trim_locked(record.chat_id)
        self._forget_stale_locked()

    def _trim_locked(self, chat_id: str) -> None:
        turns = self._chats.get(chat_id, [])
        while len(turns) > RETAINED_TURNS_PER_CHAT and turns[0].terminal:
            dropped = turns.pop(0)
            self._turns.pop(dropped.turn_id, None)

    def _forget_stale_locked(self) -> None:
        now = utcnow()
        for chat_id, ended_at in list(self._ended_at.items()):
            if (now - ended_at).total_seconds() < FORGET_CHAT_AFTER_S:
                continue
            if self._has_open_turn_locked(chat_id):
                continue
            for turn in self._chats.pop(chat_id, []):
                self._turns.pop(turn.turn_id, None)
            del self._ended_at[chat_id]
