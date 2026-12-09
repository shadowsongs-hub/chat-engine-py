"""The idle compact window, the store and the pass (task 2.6 / design D9)."""

from datetime import UTC, datetime, timedelta

import pytest

from chat_engine.events import TurnUsage
from chat_engine.harnesses import CLAUDE_CODE_HARNESS, HarnessCacheProfile
from chat_engine.service.chat_service import (
    EndedTurn,
    TurnOpenError,
    TurnRefused,
    TurnStreamLost,
)
from chat_engine.service.compact import (
    IdleChat,
    IdleCompactor,
    InMemoryIdleStore,
    is_due,
)
from chat_engine.service.turns import ChatConflict

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
PROFILE = HarnessCacheProfile(
    harness="test-harness",
    cache_ttl_seconds=3600,
    margin_seconds=600,
    min_context_tokens=100_000,
)


def _chat(idle_minutes: float, context_tokens: int = 300_000) -> IdleChat:
    return IdleChat(
        scope="scope-1",
        chat_id="chat-1",
        ended_at=NOW - timedelta(minutes=idle_minutes),
        context_tokens=context_tokens,
    )


def _ended(
    *,
    chat_id: str = "chat-1",
    scope: str = "scope-1",
    context_tokens: int | None = 300_000,
    opened: bool = True,
    compact: bool = False,
) -> EndedTurn:
    usage = (
        None
        if context_tokens is None
        else TurnUsage(
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=None,
            context_tokens=context_tokens,
        )
    )
    return EndedTurn(
        chat_id=chat_id,
        turn_id="turn-1",
        state="done",
        messages=[],
        session_id="s-1",
        usage=usage,
        scope=scope,
        opened=opened,
        compact=compact,
    )


class FakeService:
    """The part of ``ChatService`` the pass uses."""

    def __init__(
        self,
        *,
        held: bool = False,
        running: tuple[str, ...] = (),
        error: Exception | None = None,
    ) -> None:
        self._held = held
        self._running = set(running)
        self._error = error
        self.compacted: list[tuple[str, str, str]] = []

    def held(self) -> bool:
        return self._held

    def running(self, scope: str) -> bool:
        return scope in self._running

    async def compact(
        self, scope: str, chat_id: str, *, trigger: str = "manual"
    ) -> object:
        if self._error is not None:
            raise self._error
        self.compacted.append((scope, chat_id, trigger))
        return object()


# TC1: a chat is due only in the last margin of its TTL, with a large enough context.
@pytest.mark.parametrize(
    ("idle_minutes", "context_tokens", "due"),
    [
        pytest.param(49.9, 300_000, False, id="before-the-margin"),
        pytest.param(50, 300_000, True, id="margin-starts"),
        pytest.param(59.9, 300_000, True, id="cache-still-warm"),
        pytest.param(60, 300_000, False, id="cache-expired"),
        pytest.param(55, 99_999, False, id="context-too-small"),
        pytest.param(55, 100_000, True, id="context-at-the-floor"),
    ],
)
def test_a_chat_is_due_only_in_the_last_margin_of_its_ttl(
    idle_minutes: float, context_tokens: int, due: bool
) -> None:
    assert is_due(_chat(idle_minutes, context_tokens), PROFILE, NOW) is due


# TC2: only an opened turn with a context size on a profiled harness is recorded.
async def test_track_records_a_profiled_open_turn_and_drops_it_after_a_compact() -> (
    None
):
    store = InMemoryIdleStore()
    compactor = IdleCompactor(
        FakeService(), harness=CLAUDE_CODE_HARNESS, store=store, clock=lambda: NOW
    )

    await compactor.track(_ended(), harness=CLAUDE_CODE_HARNESS)

    assert [chat.chat_id for chat in compactor.idle_chats()] == ["chat-1"]
    assert [chat.chat_id for chat in await store.load()] == ["chat-1"]

    await compactor.track(_ended(compact=True), harness=CLAUDE_CODE_HARNESS)

    assert compactor.idle_chats() == []
    assert await store.load() == []


@pytest.mark.parametrize(
    ("context_tokens", "harness", "opened"),
    [
        (None, CLAUDE_CODE_HARNESS, True),  # no usage
        (300_000, "no-such-harness", True),  # no cache profile
        (300_000, CLAUDE_CODE_HARNESS, False),  # never opened
    ],
)
async def test_track_records_nothing_without_a_usable_turn(
    context_tokens: int | None, harness: str, opened: bool
) -> None:
    compactor = IdleCompactor(FakeService(), harness=harness, clock=lambda: NOW)

    await compactor.track(
        _ended(context_tokens=context_tokens, opened=opened), harness=harness
    )

    assert compactor.idle_chats() == []


# TC3: a due chat is compacted with the idle trigger and forgotten; a running chat or a held
# service is skipped.
async def test_poll_once_compacts_a_due_chat_and_forgets_it() -> None:
    store = InMemoryIdleStore()
    await store.record(_chat(55))
    service = FakeService()
    compactor = IdleCompactor(
        service, harness=CLAUDE_CODE_HARNESS, store=store, clock=lambda: NOW
    )
    assert await compactor.load() == 1

    assert await compactor.poll_once() == 1

    assert service.compacted == [("scope-1", "chat-1", "idle")]
    assert compactor.idle_chats() == []


async def test_poll_once_skips_a_running_chat() -> None:
    store = InMemoryIdleStore()
    await store.record(_chat(55))
    service = FakeService(running=("scope-1",))
    compactor = IdleCompactor(
        service, harness=CLAUDE_CODE_HARNESS, store=store, clock=lambda: NOW
    )
    await compactor.load()

    assert await compactor.poll_once() == 0
    assert service.compacted == []
    assert len(compactor.idle_chats()) == 1


async def test_poll_once_skips_a_held_service() -> None:
    store = InMemoryIdleStore()
    await store.record(_chat(55))
    service = FakeService(held=True)
    compactor = IdleCompactor(
        service, harness=CLAUDE_CODE_HARNESS, store=store, clock=lambda: NOW
    )
    await compactor.load()

    assert await compactor.poll_once() == 0
    assert service.compacted == []


# TC4: a refused or failed compact is logged, not raised.
@pytest.mark.parametrize(
    "error",
    [
        TurnRefused("closed", "the chat is closed"),
        ChatConflict("turn_in_progress", "busy"),
        TurnOpenError("x", "msg"),
        TurnStreamLost(),
    ],
)
async def test_a_failed_compact_is_logged_and_not_raised(error: Exception) -> None:
    store = InMemoryIdleStore()
    await store.record(_chat(55))
    compactor = IdleCompactor(
        FakeService(error=error),
        harness=CLAUDE_CODE_HARNESS,
        store=store,
        clock=lambda: NOW,
    )
    await compactor.load()

    assert await compactor.poll_once() == 0


# TC5: load keeps the rows that can still be due and drops the rest in one call.
class RecordingStore(InMemoryIdleStore):
    def __init__(self, rows: list[IdleChat]) -> None:
        super().__init__()
        self._rows = list(rows)
        self.dropped: list[list[str]] = []

    async def load(self) -> list[IdleChat]:
        return list(self._rows)

    async def drop_many(self, chat_ids: list[str]) -> None:
        self.dropped.append(list(chat_ids))


async def test_load_keeps_due_rows_and_drops_expired_ones_in_one_call() -> None:
    due = _chat(55)
    expired = IdleChat(
        scope="scope-1",
        chat_id="chat-2",
        ended_at=NOW - timedelta(hours=2),
        context_tokens=300_000,
    )
    store = RecordingStore([due, expired])
    compactor = IdleCompactor(
        FakeService(), harness=CLAUDE_CODE_HARNESS, store=store, clock=lambda: NOW
    )

    assert await compactor.load() == 1

    assert [chat.chat_id for chat in compactor.idle_chats()] == ["chat-1"]
    assert store.dropped == [["chat-2"]]
