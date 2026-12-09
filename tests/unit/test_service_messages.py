"""Stored turn messages and usage (task 1.4 / design D6)."""

from datetime import UTC, datetime

import pytest

from chat_engine.events import ContextCategories, TurnUsage
from chat_engine.service.messages import TurnMessages, turn_usage_from_event

START = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)


def _messages(*events: dict[str, object], **kwargs: object) -> list[dict]:
    turn = TurnMessages("sent", "operator", False, START, **kwargs)
    for event in events:
        turn.add(event)
    return turn.messages()


# TC1: text merges, a tool is a part, a second text follows; a result-less tool is an error.
def test_texts_merge_and_tools_become_parts() -> None:
    messages = _messages(
        {"type": "text", "text": "a"},
        {"type": "text", "text": "b"},
        {"type": "tool", "id": "t1", "name": "Read"},
        {"type": "tool_result", "id": "t1", "isError": False},
        {"type": "text", "text": "c"},
        {"type": "done", "sessionId": "s", "result": "c", "isError": False},
    )

    assert [message["role"] for message in messages] == ["user", "assistant"]
    parts = messages[1]["parts"]
    assert parts[0] == {"type": "text", "text": "ab"}
    assert parts[1]["type"] == "tool"
    assert parts[1]["isError"] is False
    assert parts[2] == {"type": "text", "text": "c"}

    no_result = _messages({"type": "tool", "id": "t2", "name": "Bash"})
    assert no_result[1]["parts"][0]["isError"] is True


# TC2: every extra key of a tool and tool result lands on its part.
def test_tool_and_result_extra_keys_are_copied() -> None:
    messages = _messages(
        {
            "type": "tool",
            "id": "t1",
            "name": "file_idea",
            "card": {"title": "File"},
            "input": {"title": "x"},
            "path": "src/a.py",
            "custom": "value",
        },
        {
            "type": "tool_result",
            "id": "t1",
            "isError": False,
            "ideaId": "i-1",
            "resultFields": {"a": "b"},
            "resultChars": 42,
        },
    )

    part = messages[1]["parts"][0]
    assert part["card"] == {"title": "File"}
    assert part["input"] == {"title": "x"}
    assert part["path"] == "src/a.py"
    assert part["custom"] == "value"
    assert part["ideaId"] == "i-1"
    assert part["resultFields"] == {"a": "b"}
    assert part["resultChars"] == 42


# TC3: an error message, and a done with isError and empty result, become text parts.
def test_error_and_failed_done_become_text_parts() -> None:
    errored = _messages({"type": "error", "code": "exit", "message": "Boom"})
    assert {"type": "text", "text": "Boom"} in errored[1]["parts"]

    failed = _messages(
        {"type": "done", "sessionId": "s", "result": "", "isError": True}
    )
    assert {"type": "text", "text": "The run ended with an error."} in failed[1][
        "parts"
    ]


# TC4: compact parts keep manual, idle and auto; an unknown trigger stores nothing.
def test_compact_parts_keep_known_triggers_only() -> None:
    messages = _messages(
        {"type": "compact", "trigger": "manual"},
        {"type": "compact", "trigger": "idle"},
        {"type": "compact", "trigger": "auto"},
        {"type": "compact", "trigger": "other"},
    )

    parts = messages[1]["parts"]
    assert [part["trigger"] for part in parts] == ["manual", "idle", "auto"]


# TC5: images on the user row only when given.
def test_attachments_are_on_the_user_row_only_when_given() -> None:
    entry = {"file": "abc/1.png", "name": "x.png", "contentType": "image/png"}
    with_images = _messages(attachments=[entry])
    assert with_images[0]["attachments"] == [entry]

    without = _messages()
    assert "attachments" not in without[0]


# TC6: the usage block reads every field, guards counts, and contextWindow 0 is None.
def test_turn_usage_from_event_reads_the_usage_block() -> None:
    usage = turn_usage_from_event(
        {
            "type": "done",
            "usage": {
                "inputTokens": 10,
                "outputTokens": 5,
                "cacheReadTokens": 2,
                "cacheWriteTokens": 1,
                "costUsd": 0.5,
                "contextTokens": 0,
                "contextWindow": 200000,
                "contextCategories": {
                    "systemPrompt": 1,
                    "toolsAndAgents": 2,
                    "memoryAndContexts": 3,
                    "messages": 4,
                },
            },
        }
    )

    assert usage == TurnUsage(
        input_tokens=10,
        output_tokens=5,
        cache_read_tokens=2,
        cache_write_tokens=1,
        cost_usd=0.5,
        context_tokens=0,
        context_window=200000,
        context_categories=ContextCategories(1, 2, 3, 4),
    )


@pytest.mark.parametrize(
    ("tokens", "window", "input_tokens", "context_window"),
    [
        (True, 200000, 0, 200000),  # a bool is not a count
        (-1, 200000, 0, 200000),  # a negative count is zero
        (10, 0, 10, None),  # a window of zero is None
        (10, False, 10, None),  # a bool window is None
    ],
)
def test_bad_usage_counts_are_guarded(
    tokens: object,
    window: object,
    input_tokens: int,
    context_window: int | None,
) -> None:
    usage = turn_usage_from_event(
        {"usage": {"inputTokens": tokens, "contextWindow": window}}
    )

    assert usage is not None
    assert usage.input_tokens == input_tokens
    assert usage.context_window == context_window


def test_no_usage_block_reads_as_none() -> None:
    assert turn_usage_from_event({"type": "done"}) is None
