"""Compact an idle chat shortly before its prompt cache expires.

A chat whose cache goes cold pays a full cache write on its whole context at the next turn. A
compact run while the cache is still warm reads that context at the cache-read price, and every
later turn then carries the small summary instead. So the pass compacts an idle chat in the last
``margin_seconds`` of its cache TTL, when its context is large enough to be worth it.

The cache facts belong to the harness that runs the chat. Each harness has a
``HarnessCacheProfile`` in the driver registry. A chat whose harness has no profile is never
compacted here. ``IdleCompactor`` runs one pass over the chats of one ``ChatService``; the app
calls ``poll_once`` on its own timer. The package starts no task.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from loguru import logger

from chat_engine.harnesses import HarnessCacheProfile, find_chat_harness
from chat_engine.service.chat_service import (
    EndedTurn,
    TurnOpenError,
    TurnRefused,
    TurnStreamLost,
)
from chat_engine.service.turns import ChatConflict, TurnRecord


def harness_profile(harness: str) -> HarnessCacheProfile | None:
    """The cache profile of *harness*'s driver, or None when no driver is registered."""
    driver = find_chat_harness(harness)
    return None if driver is None else driver.cache_profile


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class IdleChat:
    """The last ended turn of a chat, as the idle pass reads it."""

    scope: str
    chat_id: str
    ended_at: datetime
    context_tokens: int


def is_due(chat: IdleChat, profile: HarnessCacheProfile, now: datetime) -> bool:
    """Whether *chat* is in its compact window: idle past the margin, its cache still warm."""
    if chat.context_tokens < profile.min_context_tokens:
        return False
    expires = chat.ended_at + timedelta(seconds=profile.cache_ttl_seconds)
    starts = expires - timedelta(seconds=profile.margin_seconds)
    return starts <= now < expires


class IdleStore(Protocol):
    """The record of the idle chats of one chat kind. Every call runs off the event loop.

    A failure is non-fatal: the caller logs it. ``drop_many`` removes several chats in one call.
    """

    async def record(self, chat: IdleChat) -> None: ...

    async def drop(self, chat_id: str) -> None: ...

    async def drop_many(self, chat_ids: list[str]) -> None: ...

    async def load(self) -> list[IdleChat]: ...


class InMemoryIdleStore:
    """The reference ``IdleStore``: the idle chats in memory, under a lock."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._rows: dict[str, IdleChat] = {}

    async def record(self, chat: IdleChat) -> None:
        async with self._lock:
            self._rows[chat.chat_id] = chat

    async def drop(self, chat_id: str) -> None:
        async with self._lock:
            self._rows.pop(chat_id, None)

    async def drop_many(self, chat_ids: list[str]) -> None:
        async with self._lock:
            for chat_id in chat_ids:
                self._rows.pop(chat_id, None)

    async def load(self) -> list[IdleChat]:
        async with self._lock:
            return list(self._rows.values())


class CompactableService(Protocol):
    """The part of ``ChatService`` the idle pass uses."""

    def held(self) -> bool: ...

    def running(self, scope: str) -> bool: ...

    async def compact(
        self,
        scope: str,
        chat_id: str,
        *,
        trigger: Literal["manual", "idle"] = "manual",
    ) -> TurnRecord: ...


class IdleCompactor:
    """Starts the idle compacts of one ``ChatService`` that are due. Loop-owned.

    *harness* is the harness the service's chats run on. *profile_of* resolves a driver's cache
    profile. *store* persists the idle records; None keeps them in memory only. While the
    service's turn fence refuses a turn (``service.held()``), the pass is skipped and forgets no
    chat, so a chat still in its window after the fence lifts is compacted then.
    """

    def __init__(
        self,
        service: CompactableService,
        *,
        harness: str | None = None,
        profile_of: Callable[[str], HarnessCacheProfile | None] = harness_profile,
        store: IdleStore | None = None,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._service = service
        self._harness = harness
        self._profile_of = profile_of
        self._store = store
        self._clock = clock
        self._idle: dict[str, IdleChat] = {}

    def idle_chats(self) -> list[IdleChat]:
        """The chat's last ended turn, oldest first."""
        return sorted(self._idle.values(), key=lambda chat: chat.ended_at)

    def forget(self, chat_id: str, ended_at: datetime) -> None:
        """Drop *chat_id*'s idle entry, unless a later turn has replaced it."""
        held = self._idle.get(chat_id)
        if held is not None and held.ended_at == ended_at:
            del self._idle[chat_id]

    async def track(self, ended: EndedTurn, *, harness: str) -> None:
        """Keep the chat's last ended turn for the idle pass, or drop it after a compact.

        A compact leaves a small context, so nothing is left to compact until the next turn. A
        turn that reports no context size leaves the entry as it was. A turn on a harness with no
        cache profile is never idle compacted, so it is not kept. The change is persisted to the
        store; a storage failure is logged, not raised.
        """
        # Remember the service's harness, so ``load`` can judge stored rows later.
        self._harness = harness
        change = self._track(ended)
        if change is None:
            return
        await self._persist(ended.chat_id, drop=change == "dropped")

    def _track(self, ended: EndedTurn) -> str | None:
        if ended.compact:
            self._idle.pop(ended.chat_id, None)
            return "dropped"
        usage = ended.usage
        if not ended.opened or usage is None or usage.context_tokens is None:
            return None
        harness = self._harness
        if harness is None or self._profile_of(harness) is None:
            return None
        self._idle[ended.chat_id] = IdleChat(
            scope=ended.scope,
            chat_id=ended.chat_id,
            ended_at=self._clock(),
            context_tokens=usage.context_tokens,
        )
        return "recorded"

    async def _persist(self, chat_id: str, *, drop: bool) -> None:
        """Write one chat's idle record, or delete it. A failure is logged, not raised."""
        if self._store is None:
            return
        try:
            if drop:
                await self._store.drop(chat_id)
                return
            held = self._idle.get(chat_id)
            if held is not None:
                await self._store.record(held)
        except Exception:
            logger.exception("could not persist the idle record of chat {}", chat_id)

    async def load(self) -> int:
        """Load the stored idle chats into memory, and return how many were kept.

        A row is kept while its cache can still go cold with a worthwhile context: the harness has
        a profile, the context is large enough and the cache has not expired. The other rows can
        never be due again, so they are deleted in one call. A later in-memory entry wins over a
        stored one.
        """
        if self._store is None:
            return 0
        stored = await self._store.load()
        profile = self._profile_of(self._harness) if self._harness else None
        now = self._clock()
        keep: list[IdleChat] = []
        stale: list[str] = []
        for chat in stored:
            if (
                profile is not None
                and chat.context_tokens >= profile.min_context_tokens
                and now < chat.ended_at + timedelta(seconds=profile.cache_ttl_seconds)
            ):
                keep.append(chat)
            else:
                stale.append(chat.chat_id)
        for chat in keep:
            held = self._idle.get(chat.chat_id)
            if held is None or held.ended_at < chat.ended_at:
                self._idle[chat.chat_id] = chat
        if stale:
            await self._store.drop_many(stale)
        return len(keep)

    async def poll_once(self) -> int:
        """Start each due compact once, and return how many started.

        A due chat is forgotten before its compact starts, so a refused or failed compact is not
        retried: the next turn of that chat makes it a candidate again. A chat with a turn running
        is left for the next pass. A held service is skipped before its due chats are read.
        """
        if self._held():
            logger.debug("idle compact skipped: the chat host is held")
            return 0
        profile = self._profile_of(self._harness) if self._harness is not None else None
        if profile is None:
            return 0
        started = 0
        now = self._clock()
        for chat in self.idle_chats():
            if not is_due(chat, profile, now) or self._running(chat.scope):
                continue
            self.forget(chat.chat_id, chat.ended_at)
            if await self._compact(chat):
                started += 1
        return started

    async def _compact(self, chat: IdleChat) -> bool:
        try:
            await self._service.compact(chat.scope, chat.chat_id, trigger="idle")
        except (
            TurnRefused,
            ChatConflict,
            TurnOpenError,
            TurnStreamLost,
        ) as error:
            logger.info(
                "idle compact of chat {} on {} did not start: {}",
                chat.chat_id,
                chat.scope,
                error,
            )
            return False
        logger.info(
            "idle compact started for chat {} on {} ({} context tokens, idle since {})",
            chat.chat_id,
            chat.scope,
            chat.context_tokens,
            chat.ended_at.isoformat(),
        )
        return True

    def _held(self) -> bool:
        return self._service.held()

    def _running(self, scope: str) -> bool:
        return self._service.running(scope)
