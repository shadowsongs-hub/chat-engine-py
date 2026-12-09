"""The queued messages of a chat.

A send to a chat whose turn runs is stored here instead of refused. When the turn ends, the
service takes the queue and sends it as one message (``join_queued``). ``ChatQueue`` is the
storage protocol; ``InMemoryChatQueue`` is the reference implementation. An app with a database
implements the protocol over its own store; nothing in the package needs one.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4


@dataclass(frozen=True)
class QueuedMessage:
    """One queued operator message. ``model`` and ``effort`` are the chat's pick."""

    id: str
    seq: int
    text: str
    model: str | None
    effort: str | None
    created_at: datetime
    updated_at: datetime

    def to_wire(self) -> dict[str, object]:
        """The message as a client reads it. ``model`` and ``effort`` are not on the wire."""
        return {
            "id": self.id,
            "text": self.text,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True)
class TurnPick:
    """The model and effort a flush turn runs on, from its queued messages."""

    model: str | None
    effort: str | None


def join_queued(texts: Sequence[str]) -> str:
    """The text of one flush: the queued messages, one per line, oldest first."""
    return "\n".join(texts)


def newest_pick(messages: Sequence[QueuedMessage]) -> TurnPick:
    """The model and effort to run a flush turn on, from its newest harness group.

    A message picks a harness, model or effort when its field is not ``None``. A harness switch
    makes every earlier message a different session, so only the messages at or after the newest
    harness pick decide the model and effort; each field is the newest non-None one in that group.
    A message type without a ``harness`` field is one group from the start.
    """
    start = 0
    for index, message in enumerate(messages):
        if getattr(message, "harness", None) is not None:
            start = index
    model: str | None = None
    effort: str | None = None
    for message in messages[start:]:
        if message.model is not None:
            model = message.model
        if message.effort is not None:
            effort = message.effort
    return TurnPick(model=model, effort=effort)


class ChatQueue(Protocol):
    """The queue of a chat, keyed by the chat id. Every method is a coroutine."""

    async def pending(self, chat_id: str) -> list[QueuedMessage]:
        """The chat's queued messages, oldest first."""
        ...

    async def add(
        self,
        chat_id: str,
        text: str,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> QueuedMessage:
        """Queue one message at the tail."""
        ...

    async def edit(
        self, chat_id: str, message_id: str, text: str
    ) -> QueuedMessage | None:
        """Change a queued message's text. ``None`` when it is not queued on this chat."""
        ...

    async def remove(self, chat_id: str, message_id: str) -> bool:
        """Delete a queued message. ``False`` when it is not queued on this chat."""
        ...

    async def take(self, chat_id: str) -> list[QueuedMessage]:
        """Delete every queued message of the chat and return them, oldest first."""
        ...

    async def restore(self, chat_id: str, messages: Sequence[QueuedMessage]) -> None:
        """Put taken messages back with their own id and seq, ahead of anything added since."""
        ...


class InMemoryChatQueue:
    """The reference ``ChatQueue``: the messages of each chat, in memory, under a lock."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._rows: dict[str, list[QueuedMessage]] = {}
        # The last seq handed out per chat, so a restored message keeps its own and later ones rise.
        self._seq: dict[str, int] = {}

    async def pending(self, chat_id: str) -> list[QueuedMessage]:
        async with self._lock:
            return list(self._rows.get(chat_id, []))

    async def add(
        self,
        chat_id: str,
        text: str,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> QueuedMessage:
        async with self._lock:
            seq = self._seq.get(chat_id, 0) + 1
            self._seq[chat_id] = seq
            now = datetime.now(UTC)
            message = QueuedMessage(
                id=uuid4().hex,
                seq=seq,
                text=text,
                model=model,
                effort=effort,
                created_at=now,
                updated_at=now,
            )
            self._rows.setdefault(chat_id, []).append(message)
            return message

    async def edit(
        self, chat_id: str, message_id: str, text: str
    ) -> QueuedMessage | None:
        async with self._lock:
            rows = self._rows.get(chat_id, [])
            for index, message in enumerate(rows):
                if message.id == message_id:
                    edited = replace(message, text=text, updated_at=datetime.now(UTC))
                    rows[index] = edited
                    return edited
            return None

    async def remove(self, chat_id: str, message_id: str) -> bool:
        async with self._lock:
            rows = self._rows.get(chat_id, [])
            for index, message in enumerate(rows):
                if message.id == message_id:
                    del rows[index]
                    return True
            return False

    async def take(self, chat_id: str) -> list[QueuedMessage]:
        async with self._lock:
            return self._rows.pop(chat_id, [])

    async def restore(self, chat_id: str, messages: Sequence[QueuedMessage]) -> None:
        if not messages:
            return
        async with self._lock:
            merged = [*messages, *self._rows.get(chat_id, [])]
            merged.sort(key=lambda message: message.seq)
            self._rows[chat_id] = merged
            top = max(message.seq for message in merged)
            self._seq[chat_id] = max(self._seq.get(chat_id, 0), top)
