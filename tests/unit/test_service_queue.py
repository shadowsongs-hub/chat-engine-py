"""The in-memory chat queue and the flush pick (task 2.4 / design D8)."""

from dataclasses import dataclass

from chat_engine.service.queue import (
    InMemoryChatQueue,
    TurnPick,
    join_queued,
    newest_pick,
)


# TC1: add, edit and remove the chat's messages.
async def test_add_edit_remove_and_pending() -> None:
    queue = InMemoryChatQueue()

    first = await queue.add("chat-1", "a")
    second = await queue.add("chat-1", "b")

    assert [message.text for message in await queue.pending("chat-1")] == ["a", "b"]
    assert first.seq < second.seq

    edited = await queue.edit("chat-1", second.id, "b2")
    assert edited is not None and edited.text == "b2"
    assert await queue.edit("chat-1", "missing", "x") is None

    assert await queue.remove("chat-1", second.id) is True
    assert await queue.remove("chat-1", second.id) is False
    assert [message.text for message in await queue.pending("chat-1")] == ["a"]


# TC2: a taken queue goes back ahead of anything added since, keeping ids.
async def test_restore_puts_messages_back_ahead_of_later_ones() -> None:
    queue = InMemoryChatQueue()
    first = await queue.add("chat-1", "a")
    second = await queue.add("chat-1", "b")

    taken = await queue.take("chat-1")
    assert [message.text for message in taken] == ["a", "b"]
    assert await queue.pending("chat-1") == []

    third = await queue.add("chat-1", "c")
    await queue.restore("chat-1", taken)

    pending = await queue.pending("chat-1")
    assert [message.text for message in pending] == ["a", "b", "c"]
    assert (pending[0].id, pending[1].id) == (first.id, second.id)
    assert pending[2].id == third.id


@dataclass(frozen=True)
class _Pick:
    """A queued message with a harness pick, as an app's own type may carry."""

    text: str
    model: str | None
    effort: str | None
    harness: str | None = None


# TC3: a harness switch makes earlier picks irrelevant.
def test_newest_pick_reads_only_the_newest_harness_group() -> None:
    messages = [
        _Pick("a", "old-model", "low", "claude-code"),
        _Pick("b", "old-model-2", "medium", "claude-code"),
        _Pick("c", "new-model", "high", "agy"),
        _Pick("d", None, "max", None),
    ]

    assert newest_pick(messages) == TurnPick(model="new-model", effort="max")


def test_newest_pick_with_no_harness_uses_every_message() -> None:
    messages = [_Pick("a", None, "low"), _Pick("b", "m", None)]

    assert newest_pick(messages) == TurnPick(model="m", effort="low")
    assert join_queued(["a", "b"]) == "a\nb"


def test_newest_pick_of_nothing_has_no_pick() -> None:
    assert newest_pick([]) == TurnPick(model=None, effort=None)
