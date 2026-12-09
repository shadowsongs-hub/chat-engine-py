"""The three queue routes (task 3.2 TC7 / design D8)."""

import httpx
from fastapi import FastAPI

from chat_engine.fastapi import mount_queue_routes
from chat_engine.service.queue import InMemoryChatQueue

BASE = "/api/conf"


def _app(queue: InMemoryChatQueue) -> FastAPI:
    app = FastAPI()
    mount_queue_routes(app, BASE, queue, lambda request: _chat_id())

    return app


async def _chat_id() -> str:
    return "chat-1"


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


async def test_queue_list_edit_and_delete() -> None:
    queue = InMemoryChatQueue()
    first = await queue.add("chat-1", "a")
    second = await queue.add("chat-1", "b")

    async with _client(_app(queue)) as client:
        listed = await client.get(f"{BASE}/queue")
        assert [item["text"] for item in listed.json()["queued_messages"]] == [
            "a",
            "b",
        ]

        blank = await client.patch(f"{BASE}/queue/{first.id}", json={"text": " "})
        assert blank.status_code == 422

        edited = await client.patch(f"{BASE}/queue/{first.id}", json={"text": "a2"})
        assert edited.status_code == 200
        assert edited.json()["text"] == "a2"

        missing_edit = await client.patch(f"{BASE}/queue/unknown", json={"text": "x"})
        assert missing_edit.status_code == 404
        assert missing_edit.json()["detail"]["code"] == "queued_message_not_found"

        missing_delete = await client.delete(f"{BASE}/queue/unknown")
        assert missing_delete.status_code == 404

        removed = await client.delete(f"{BASE}/queue/{second.id}")
        assert removed.status_code == 204
