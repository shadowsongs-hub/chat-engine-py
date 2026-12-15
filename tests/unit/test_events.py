"""The NDJSON wire events and the tool-event enricher hook (design D2, D3, D4)."""

import json
from typing import Any, get_args

import pytest

from chat_engine.events import (
    NO_ENRICHMENT,
    ActionEvent,
    ActionResultEvent,
    CeilingStop,
    ChatErrorCode,
    CompactEvent,
    ContextCategories,
    DoneEvent,
    ErrorEvent,
    FailureKind,
    LineSplitter,
    MetaEvent,
    QueuedEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolResultEvent,
    TurnUsage,
)

USAGE = TurnUsage(1, 2, 3, 4, 0.5, 116_053, 200_000)

# TC1: every event type, with optional fields set and unset.
SERIALIZATION_CASES = [
    pytest.param(
        MetaEvent(model="claude-x"),
        {"type": "meta", "model": "claude-x"},
        id="meta-minimal",
    ),
    pytest.param(
        MetaEvent(model="claude-x", session_id="s-1"),
        {"type": "meta", "model": "claude-x", "sessionId": "s-1"},
        id="meta-session",
    ),
    pytest.param(TextEvent(text="hi"), {"type": "text", "text": "hi"}, id="text"),
    pytest.param(
        CompactEvent(trigger="auto"),
        {"type": "compact", "trigger": "auto"},
        id="compact",
    ),
    pytest.param(
        ToolEvent(id="t1", name="Read"),
        {"type": "tool", "id": "t1", "name": "Read"},
        id="tool-minimal",
    ),
    pytest.param(
        ToolEvent(
            id="t1",
            name="Edit",
            path="a.py",
            card={"k": "v"},
            input={"a": 1},
        ),
        {
            "type": "tool",
            "id": "t1",
            "name": "Edit",
            "path": "a.py",
            "card": {"k": "v"},
            "input": {"a": 1},
        },
        id="tool-full",
    ),
    pytest.param(
        ToolResultEvent(id="t1", is_error=False),
        {"type": "tool_result", "id": "t1", "isError": False},
        id="tool-result-minimal",
    ),
    pytest.param(
        ToolResultEvent(id="t1", is_error=True, result_chars=12),
        {"type": "tool_result", "id": "t1", "isError": True, "resultChars": 12},
        id="tool-result-full",
    ),
    pytest.param(
        DoneEvent(session_id="s-1", result="ok", is_error=False),
        {"type": "done", "sessionId": "s-1", "result": "ok", "isError": False},
        id="done-minimal",
    ),
    pytest.param(
        DoneEvent(
            session_id="s-1",
            result="ok",
            is_error=False,
            usage=USAGE,
            ceiling=CeilingStop(reason="calls", calls=3, context_tokens=10),
        ),
        {
            "type": "done",
            "sessionId": "s-1",
            "result": "ok",
            "isError": False,
            "usage": {
                "inputTokens": 1,
                "outputTokens": 2,
                "cacheReadTokens": 3,
                "cacheWriteTokens": 4,
                "costUsd": 0.5,
                "contextTokens": 116_053,
                "contextWindow": 200_000,
                "contextCategories": None,
            },
            "ceiling": {"reason": "calls", "calls": 3, "contextTokens": 10},
        },
        id="done-full",
    ),
    pytest.param(
        ErrorEvent(message="m"), {"type": "error", "message": "m"}, id="error-no-code"
    ),
    pytest.param(
        ErrorEvent(message="m", code="timeout"),
        {"type": "error", "message": "m", "code": "timeout"},
        id="error-code",
    ),
    pytest.param(
        QueuedEvent(position=2), {"type": "queued", "position": 2}, id="queued"
    ),
    pytest.param(
        ActionEvent(id="act-1", name="apply", summary="File it?"),
        {"type": "action", "id": "act-1", "name": "apply", "summary": "File it?"},
        id="action",
    ),
    pytest.param(
        ActionResultEvent(id="act-1", decision="deny"),
        {"type": "action_result", "id": "act-1", "decision": "deny"},
        id="action-result",
    ),
]


@pytest.mark.parametrize(("event", "expected"), SERIALIZATION_CASES)
def test_events_serialise_to_their_camelcase_wire_keys(
    event: Any, expected: dict[str, object]
) -> None:
    assert event.to_dict() == expected


@pytest.mark.parametrize(("event", "expected"), SERIALIZATION_CASES)
def test_to_json_line_is_one_json_object_with_a_trailing_newline(
    event: Any, expected: dict[str, object]
) -> None:
    line = event.to_json_line()
    assert line.endswith("\n")
    assert line.count("\n") == 1
    assert json.loads(line) == expected


def test_to_json_line_keeps_non_ascii_text_unescaped() -> None:
    line = TextEvent(text="héllo").to_json_line()
    assert "héllo" in line


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        pytest.param(
            ErrorEvent(message="m", code="exit"),
            {"type": "error", "message": "m", "code": "exit"},
            id="error-failure-none",
        ),
        pytest.param(
            ErrorEvent(
                message="m",
                code="exit",
                resets_at=5,
                resets_at_is_fallback=True,
            ),
            {"type": "error", "message": "m", "code": "exit"},
            id="error-fields-without-kind-omitted",
        ),
        pytest.param(
            ErrorEvent(
                message="m",
                failure_kind=FailureKind.QUOTA_EXHAUSTED,
                resets_at=1765000000,
            ),
            {
                "type": "error",
                "message": "m",
                "failureKind": "quota_exhausted",
                "resetsAt": 1765000000,
                "resetsAtIsFallback": False,
            },
            id="error-failure-set",
        ),
        pytest.param(
            DoneEvent(
                session_id="s",
                result="r",
                is_error=True,
                failure_kind=FailureKind.RATE_LIMITED,
                resets_at_is_fallback=True,
            ),
            {
                "type": "done",
                "sessionId": "s",
                "result": "r",
                "isError": True,
                "failureKind": "rate_limited",
                "resetsAtIsFallback": True,
            },
            id="done-failure-set-no-resets",
        ),
    ],
)
def test_failure_fields_serialize_by_the_omit_when_none_rule(
    event: Any, expected: dict[str, object]
) -> None:
    assert event.to_dict() == expected


def test_turn_usage_always_writes_context_categories_null_when_there_are_none() -> None:
    categories = ContextCategories(3679, 34915, 2383, 75078)
    with_categories = TurnUsage(1, 2, 3, 4, None, 116_053, 200_000, categories)
    without = TurnUsage(1, 2, 3, 4, None, 116_053, 200_000)

    assert with_categories.to_dict()["contextCategories"] == {
        "systemPrompt": 3679,
        "toolsAndAgents": 34915,
        "memoryAndContexts": 2383,
        "messages": 75078,
    }
    assert without.to_dict()["contextCategories"] is None


def test_the_contract_error_codes_are_the_five_contract_values() -> None:
    assert get_args(ChatErrorCode) == (
        "timeout",
        "aborted",
        "session_not_found",
        "exit",
        "interrupted",
    )


# TC2: an event code has the contract's shape, but may be an app's own code.
@pytest.mark.parametrize(
    "code", ["timeout", "hostd_lost", "chat_process_unrecorded", None]
)
def test_an_error_event_accepts_a_contract_code_an_app_code_or_none(
    code: str | None,
) -> None:
    expected: dict[str, object] = {"type": "error", "message": "m"}
    if code is not None:
        expected["code"] = code

    assert ErrorEvent(message="m", code=code).to_dict() == expected


@pytest.mark.parametrize("code", ["Bad-Code", "", "9lives", "with space"])
def test_an_error_event_refuses_a_code_of_another_shape(code: str) -> None:
    with pytest.raises(ValueError):
        ErrorEvent(message="m", code=code)


# TC3: app fields merge after the core keys.
def test_tool_event_extra_keys_are_written_after_the_core_keys() -> None:
    event = ToolEvent(id="t1", name="Read", extra={"ideaHint": 1})

    assert event.to_dict() == {
        "type": "tool",
        "id": "t1",
        "name": "Read",
        "ideaHint": 1,
    }
    assert list(event.to_dict()) == ["type", "id", "name", "ideaHint"]


def test_tool_result_event_extra_keys_are_written_after_the_core_keys() -> None:
    extra = {"ideaId": "x", "resultFields": {"title": "Scope"}}
    event = ToolResultEvent(id="t1", is_error=False, result_chars=4, extra=extra)

    assert event.to_dict() == {
        "type": "tool_result",
        "id": "t1",
        "isError": False,
        "resultChars": 4,
        "ideaId": "x",
        "resultFields": {"title": "Scope"},
    }


# TC4: an app field must not overwrite a core wire key.
@pytest.mark.parametrize("key", ["type", "id", "name", "path", "card", "input"])
def test_a_tool_event_extra_key_may_not_collide_with_a_core_key(key: str) -> None:
    with pytest.raises(ValueError, match="collides"):
        ToolEvent(id="t1", name="Read", extra={key: "x"})


@pytest.mark.parametrize("key", ["type", "id", "isError", "resultChars"])
def test_a_tool_result_extra_key_may_not_collide_with_a_core_key(key: str) -> None:
    with pytest.raises(ValueError, match="collides"):
        ToolResultEvent(id="t1", is_error=False, extra={key: "x"})


def test_a_tool_enrichment_carries_the_card_input_and_extra_fields() -> None:
    enrichment = ToolEnrichment(card={"k": "v"}, input={"a": 1}, extra={"b": 2})

    assert enrichment.card == {"k": "v"}
    assert enrichment.input == {"a": 1}
    assert enrichment.extra == {"b": 2}


# TC5: the default enricher adds nothing.
def test_no_enrichment_returns_none_from_both_methods() -> None:
    assert NO_ENRICHMENT.enrich_tool("Read", {}) is None
    assert NO_ENRICHMENT.enrich_result(None, None, {}, False) is None


# TC6: the splitter buffers partial lines and partial characters.
def test_line_splitter_joins_a_line_split_across_chunks_and_a_split_character() -> None:
    splitter = LineSplitter()
    encoded = "héllo\nworld\n\n".encode()

    assert splitter.push(encoded[:2]) == []
    assert splitter.push(encoded[2:5]) == []
    assert splitter.push(encoded[5:]) == ["héllo", "world"]
    assert splitter.end() == []


def test_line_splitter_end_returns_a_trailing_line_without_a_newline() -> None:
    splitter = LineSplitter()
    splitter.push(b"one\ntwo")

    assert splitter.end() == ["two"]
    assert splitter.end() == []
