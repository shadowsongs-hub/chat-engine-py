"""The eight contract routes over ``mount_chat_turns`` (task 3.2 / design D7)."""

import json

import httpx
import pytest
from fastapi import FastAPI

from chat_engine.fastapi import mount_chat_turns
from chat_engine.service.chat_service import PreparedTurn
from chat_engine.service.conformance import ConformanceBackend, ConformanceRunner

BASE = "/api/conf"


def _app(
    *, code_map: dict[str, str] | None = None, runner: object | None = None
) -> FastAPI:
    app = FastAPI()
    mount_chat_turns(
        app,
        "/api/{scope}",
        ConformanceBackend(),
        runner if runner is not None else ConformanceRunner(),
        code_map=code_map,
    )
    return app


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def _start(client: httpx.AsyncClient) -> str:
    response = await client.post(f"{BASE}/chats", json={})
    assert response.status_code == 201
    return response.json()["chatId"]


def _lines(response: httpx.Response) -> list[dict[str, object]]:
    return [json.loads(line) for line in response.text.splitlines() if line]


# TC1: a bare start has no turn; a start with a message has one and reads back as latest.
async def test_start_and_read_a_chat() -> None:
    async with _client(_app()) as client:
        bare = await client.post(f"{BASE}/chats", json={})
        assert bare.status_code == 201
        chat_id = bare.json()["chatId"]
        assert bare.json() == {"chatId": chat_id, "turn": None}

        started = await client.post(
            f"{BASE}/chats", json={"message": "conformance:reply"}
        )
        assert started.status_code == 201
        turn = started.json()["turn"]
        assert turn["state"] in {"queued", "running", "done"}
        chat_id = started.json()["chatId"]

        read = await client.get(f"{BASE}/chats/{chat_id}")
        assert read.json()["latestTurn"]["turnId"] == turn["turnId"]


# TC2: the route bodies are parsed by hand, so a bad body is the contract's 400.
async def test_bad_turn_bodies_are_invalid_request_and_an_unknown_chat_is_not_found() -> (
    None
):
    async with _client(_app()) as client:
        chat_id = await _start(client)

        not_json = await client.post(
            f"{BASE}/chats/{chat_id}/turns",
            content="{",
            headers={"content-type": "application/json"},
        )
        assert not_json.status_code == 400
        assert not_json.json()["code"] == "invalid_request"

        unknown = await client.post(
            f"{BASE}/chats/{chat_id}/turns", json={"message": "hi", "extra": 1}
        )
        assert unknown.status_code == 400

        empty = await client.post(f"{BASE}/chats/{chat_id}/turns", json={"message": ""})
        assert empty.status_code == 400

        bad_id = await client.post(
            f"{BASE}/chats/{chat_id}/turns", json={"message": "hi", "messageId": 1}
        )
        assert bad_id.status_code == 400

        missing = await client.post(f"{BASE}/chats/nope/turns", json={"message": "hi"})
        assert missing.status_code == 404
        assert missing.json()["code"] == "not_found"


# TC3: the stream is projected, ends with done, and the meta line carries no sessionId.
async def test_the_stream_is_projected_and_ends_with_done() -> None:
    async with _client(_app()) as client:
        started = await client.post(
            f"{BASE}/chats", json={"message": "conformance:reply"}
        )
        chat_id = started.json()["chatId"]
        turn_id = started.json()["turn"]["turnId"]

        response = await client.get(f"{BASE}/chats/{chat_id}/turns/{turn_id}/stream")

    events = _lines(response)
    assert events[0]["type"] == "meta"
    assert "sessionId" not in events[0]
    assert events[-1]["type"] == "done"


# TC4: code_map translates an app error code; without it a non-contract code is dropped.
async def test_code_map_translates_the_stream_error_code() -> None:
    class _Source:
        def __init__(self, events: list[dict[str, object]]) -> None:
            self._events = list(events)
            self._closed = False

        @property
        def closed(self) -> bool:
            return self._closed

        async def next(self) -> dict[str, object] | None:
            return self._events.pop(0) if self._events else None

        def close(self) -> None:
            self._closed = True

        def decide(self, action_id: str, decision: str) -> None:
            raise AssertionError("no action")

    class _ErrorRunner:
        async def open(self, request: PreparedTurn) -> _Source:
            return _Source(
                [
                    {"type": "meta", "model": "fake"},
                    {"type": "error", "code": "hostd_lost", "message": "lost"},
                ]
            )

        async def attach(self, request: PreparedTurn, after: int):  # noqa: ANN201
            return None

    async def _last_line(code_map: dict[str, str] | None) -> dict[str, object]:
        async with _client(_app(code_map=code_map, runner=_ErrorRunner())) as client:
            started = await client.post(f"{BASE}/chats", json={"message": "hello"})
            chat_id = started.json()["chatId"]
            turn_id = started.json()["turn"]["turnId"]
            response = await client.get(
                f"{BASE}/chats/{chat_id}/turns/{turn_id}/stream"
            )
        return _lines(response)[-1]

    mapped = await _last_line({"hostd_lost": "interrupted"})
    assert mapped["code"] == "interrupted"

    unmapped = await _last_line(None)
    assert "code" not in unmapped


# TC5: a bad decision is a 400; a decision with no pending action is a 409.
async def test_decision_errors() -> None:
    async with _client(_app()) as client:
        started = await client.post(
            f"{BASE}/chats", json={"message": "conformance:reply"}
        )
        chat_id = started.json()["chatId"]
        turn_id = started.json()["turn"]["turnId"]
        path = f"{BASE}/chats/{chat_id}/turns/{turn_id}/actions/act-1"

        bad = await client.post(path, json={"decision": "maybe"})
        assert bad.status_code == 400
        assert bad.json()["code"] == "invalid_request"

        no_action = await client.post(path, json={"decision": "apply"})
        assert no_action.status_code == 409
        assert no_action.json()["code"] == "action_not_pending"


# TC6: base_path must hold exactly one path parameter.
@pytest.mark.parametrize("base_path", ["/api/nothing", "/api/{a}/{b}"])
def test_a_base_path_without_exactly_one_parameter_is_refused(base_path: str) -> None:
    app = FastAPI()

    with pytest.raises(ValueError):
        mount_chat_turns(app, base_path, ConformanceBackend(), ConformanceRunner())
