"""The contract projection of wire events and the error bodies (design D3, D5)."""

import re

import pytest

from chat_engine.contract import CONTRACT_ERROR_CODES, error_body, project

# TC1: each event type's full product dict projects to only the contract's keys.
PROJECTION_CASES = [
    pytest.param(
        {"type": "meta", "model": "claude-x", "sessionId": "s-1"},
        {"type": "meta", "model": "claude-x"},
        id="meta-drops-session-id",
    ),
    pytest.param(
        {"type": "text", "text": "hi", "extra": 1},
        {"type": "text", "text": "hi"},
        id="text",
    ),
    pytest.param(
        {"type": "compact", "trigger": "auto", "preTokens": 1},
        {"type": "compact", "trigger": "auto"},
        id="compact",
    ),
    pytest.param(
        {
            "type": "tool",
            "id": "t1",
            "name": "Edit",
            "path": "a.py",
            "card": {"k": "v"},
            "input": {"a": 1},
            "appOnly": True,
        },
        {
            "type": "tool",
            "id": "t1",
            "name": "Edit",
            "path": "a.py",
            "card": {"k": "v"},
            "input": {"a": 1},
        },
        id="tool-keeps-input-and-card",
    ),
    pytest.param(
        {
            "type": "tool_result",
            "id": "t1",
            "isError": False,
            "resultChars": 4,
            "ideaId": "idea-9",
        },
        {"type": "tool_result", "id": "t1", "isError": False},
        id="tool-result-drops-result-chars-and-extra",
    ),
    pytest.param(
        {
            "type": "done",
            "sessionId": "s-1",
            "result": "ok",
            "isError": False,
            "usage": {"inputTokens": 1},
            "ceiling": {"calls": 1},
            "commitSha": "abc",
        },
        {
            "type": "done",
            "sessionId": "s-1",
            "result": "ok",
            "isError": False,
            "commitSha": "abc",
        },
        id="done-drops-usage-and-ceiling",
    ),
    pytest.param(
        {"type": "error", "message": "m", "code": "timeout", "detail": "x"},
        {"type": "error", "message": "m", "code": "timeout"},
        id="error",
    ),
    pytest.param(
        {
            "type": "error",
            "message": "m",
            "code": "exit",
            "failureKind": "quota_exhausted",
            "resetsAt": 200,
            "resetsAtIsFallback": False,
        },
        {"type": "error", "message": "m", "code": "exit"},
        id="error-drops-failure-fields",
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
        {
            "type": "done",
            "sessionId": "s-1",
            "result": "r",
            "isError": True,
        },
        id="done-drops-failure-fields",
    ),
    pytest.param(
        {"type": "queued", "position": 2, "lane": "x"},
        {"type": "queued", "position": 2},
        id="queued",
    ),
    pytest.param(
        {"type": "action", "id": "a", "name": "apply", "summary": "s", "tool": "x"},
        {"type": "action", "id": "a", "name": "apply", "summary": "s"},
        id="action",
    ),
    pytest.param(
        {"type": "action_result", "id": "a", "decision": "deny", "who": "x"},
        {"type": "action_result", "id": "a", "decision": "deny"},
        id="action-result",
    ),
]


@pytest.mark.parametrize(("event", "expected"), PROJECTION_CASES)
def test_project_keeps_only_the_contract_keys(
    event: dict[str, object], expected: dict[str, object]
) -> None:
    assert project(event) == expected


def test_project_drops_a_session_id_from_meta() -> None:
    assert project({"type": "meta", "model": "m", "sessionId": "s"}) == {
        "type": "meta",
        "model": "m",
    }


# TC2: the contract's optional tool keys are kept only when they have the contract shape.
def test_project_keeps_a_tool_input_and_a_string_valued_card() -> None:
    event = {
        "type": "tool",
        "id": "t",
        "name": "n",
        "input": {"a": 1},
        "card": {"k": "v"},
    }

    assert project(event) == {
        "type": "tool",
        "id": "t",
        "name": "n",
        "input": {"a": 1},
        "card": {"k": "v"},
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("card", {"k": 1}, id="card-non-string-value"),
        pytest.param("card", "not-a-map", id="card-not-a-map"),
        pytest.param("input", "not-a-map", id="input-not-a-map"),
        pytest.param("input", ["a"], id="input-a-list"),
    ],
)
def test_project_drops_a_tool_key_that_does_not_have_the_contract_shape(
    key: str, value: object
) -> None:
    event = {"type": "tool", "id": "t", "name": "n", key: value}
    projected = project(event)

    assert projected is not None
    assert key not in projected


# TC3: commitSha is kept only when it is a string.
def test_project_keeps_a_string_commit_sha_and_drops_a_non_string_one() -> None:
    done = {"type": "done", "sessionId": "s", "result": "r", "isError": False}
    kept = project({**done, "commitSha": "abc"})
    dropped = project({**done, "commitSha": 5})

    assert kept is not None and kept["commitSha"] == "abc"
    assert dropped is not None and "commitSha" not in dropped


# TC4: only a contract error code survives, after the caller's map.
def test_project_keeps_a_contract_code() -> None:
    assert project({"type": "error", "message": "m", "code": "aborted"}) == {
        "type": "error",
        "message": "m",
        "code": "aborted",
    }


def test_project_drops_an_app_code_with_no_map() -> None:
    assert project({"type": "error", "message": "m", "code": "hostd_lost"}) == {
        "type": "error",
        "message": "m",
    }


def test_project_maps_an_app_code_to_a_contract_code() -> None:
    assert project(
        {"type": "error", "message": "m", "code": "hostd_lost"},
        {"hostd_lost": "interrupted"},
    ) == {"type": "error", "message": "m", "code": "interrupted"}


def test_project_drops_a_code_a_map_sends_to_a_non_contract_value() -> None:
    assert project(
        {"type": "error", "message": "m", "code": "mine"},
        {"mine": "not_a_contract_code"},
    ) == {"type": "error", "message": "m"}


# TC5: an undefined event type or trigger is dropped.
@pytest.mark.parametrize(
    "event",
    [
        pytest.param({"type": "unknown"}, id="unknown-type"),
        pytest.param({"type": "usage", "tokens": 3}, id="usage"),
        pytest.param(
            {"type": "compact", "trigger": "bogus"}, id="compact-bogus-trigger"
        ),
        pytest.param({"type": "compact"}, id="compact-no-trigger"),
    ],
)
def test_project_drops_an_event_the_contract_does_not_define(
    event: dict[str, object],
) -> None:
    assert project(event) is None


@pytest.mark.parametrize("trigger", ["auto", "manual", "idle"])
def test_project_keeps_each_contract_compact_trigger(trigger: str) -> None:
    assert project({"type": "compact", "trigger": trigger}) == {
        "type": "compact",
        "trigger": trigger,
    }


# TC6: the error body shape.
def test_error_body_is_the_message_and_the_code() -> None:
    body = error_body("the chat is gone", "invalid_request")

    assert body == {"error": "the chat is gone", "code": "invalid_request"}
    assert re.fullmatch(r"^[a-z][a-z0-9_]*$", body["code"])


def test_the_contract_codes_are_the_five_contract_values() -> None:
    assert CONTRACT_ERROR_CODES == {
        "timeout",
        "aborted",
        "session_not_found",
        "exit",
        "interrupted",
    }
