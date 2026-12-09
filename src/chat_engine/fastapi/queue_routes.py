"""The three queued-message routes of a chat. Requires ``[fastapi]``.

``GET``, ``PATCH`` and ``DELETE {base_path}/queue[/{message_id}]`` over any ``ChatQueue``. An app
with no queue does not mount these routes.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from chat_engine.service.queue import ChatQueue

QUEUED_NOT_FOUND = "queued_message_not_found"


class EditQueuedMessageRequest(BaseModel):
    """The body of a queue edit. A blank text is a 422."""

    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


ChatIdOf = Callable[[Request], Awaitable[str | None]]


def mount_queue_routes(
    app: FastAPI,
    base_path: str,
    queue: ChatQueue,
    chat_id_of: ChatIdOf,
) -> None:
    """Register ``GET``, ``PATCH`` and ``DELETE {base_path}/queue[/{message_id}]``.

    *chat_id_of* resolves the request's chat id: it raises the app's own errors for an unknown
    chat, and answers ``None`` when the chat has no id yet (a chat before its first turn), which
    has an empty queue. Call this before the app's catch-all routes, as its other routes are.
    """

    def _not_found(message_id: str) -> HTTPException:
        return HTTPException(
            status_code=404,
            detail={
                "code": QUEUED_NOT_FOUND,
                "reason": f"no queued message {message_id} on this chat",
            },
        )

    async def list_queue(request: Request) -> dict[str, object]:
        chat_id = await chat_id_of(request)
        if chat_id is None:
            return {"queued_messages": []}
        messages = await queue.pending(chat_id)
        return {"queued_messages": [message.to_wire() for message in messages]}

    async def edit_queued(
        request: Request, body: EditQueuedMessageRequest
    ) -> dict[str, object]:
        message_id = str(request.path_params["message_id"])
        chat_id = await chat_id_of(request)
        edited = (
            await queue.edit(chat_id, message_id, body.text)
            if chat_id is not None
            else None
        )
        if edited is None:
            raise _not_found(message_id)
        return edited.to_wire()

    async def remove_queued(request: Request) -> Response:
        message_id = str(request.path_params["message_id"])
        chat_id = await chat_id_of(request)
        removed = (
            await queue.remove(chat_id, message_id) if chat_id is not None else False
        )
        if not removed:
            raise _not_found(message_id)
        return Response(status_code=204)

    collection = f"{base_path}/queue"
    app.add_api_route(
        collection, list_queue, methods=["GET"], name=f"queue_list_{base_path}"
    )
    app.add_api_route(
        f"{collection}/{{message_id}}",
        edit_queued,
        methods=["PATCH"],
        name=f"queue_edit_{base_path}",
    )
    app.add_api_route(
        f"{collection}/{{message_id}}",
        remove_queued,
        methods=["DELETE"],
        name=f"queue_remove_{base_path}",
    )
