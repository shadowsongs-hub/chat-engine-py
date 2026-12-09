"""The eight chat contract routes, served from a ``ChatService``. Requires ``[fastapi]``.

The handlers parse their bodies themselves, so FastAPI's 422 never leaves the contract. They do
in-memory work only: ``prepare_turn`` and the runner's open run in the turn's background task (the
1 s rule).
"""

import json
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from chat_engine.attachments import AttachmentRefused, ChatAttachment
from chat_engine.contract import project
from chat_engine.fastapi import error_response
from chat_engine.fastapi.attachments import read_multipart
from chat_engine.service.chat_service import (
    LOST_MESSAGE,
    STOPPED_MESSAGE,
    ChatBackend,
    ChatService,
    IdleTracker,
    TurnRefused,
    TurnRunner,
    turn_state,
)
from chat_engine.service.queue import ChatQueue, QueuedMessage
from chat_engine.service.turns import ChatConflict, ChatTurns, TurnRecord

_PARAM = re.compile(r"\{(\w+)\}")
_DECISIONS = ("apply", "deny")


def _line(event: dict[str, object]) -> str:
    return json.dumps(event, separators=(",", ":"), ensure_ascii=False) + "\n"


class _Refused(Exception):
    """A contract request answered with an error body (400, 404 or 409)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _scope_param(base_path: str) -> str:
    names = _PARAM.findall(base_path)
    if len(names) != 1:
        raise ValueError(f"base_path must have exactly one path parameter: {base_path}")
    return names[0]


async def _body(
    request: Request, *, allowed: set[str], allow_empty: bool = False
) -> dict[str, object]:
    raw = await request.body()
    if not raw.strip() and allow_empty:
        return {}
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as error:
        raise _Refused(400, "invalid_request", "the body is not JSON") from error
    if not isinstance(body, dict):
        raise _Refused(400, "invalid_request", "the body must be a JSON object")
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise _Refused(400, "invalid_request", f"unknown field: {unknown[0]}")
    return body


def _is_multipart(request: Request) -> bool:
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return media_type == "multipart/form-data"


async def _multipart_body(
    request: Request,
) -> tuple[dict[str, object], tuple[ChatAttachment, ...]]:
    """The text fields and images of a contract send as multipart.

    Only ``message`` and ``messageId`` are text fields here. Every other field, and every broken
    attachment rule, answers 400 ``invalid_request``.
    """
    try:
        fields, images = await read_multipart(request)
    except AttachmentRefused as refused:
        raise _Refused(400, "invalid_request", refused.reason) from refused
    unknown = sorted(set(fields) - {"message", "messageId"})
    if unknown:
        raise _Refused(400, "invalid_request", f"unknown field: {unknown[0]}")
    return dict(fields), images


def _message(body: dict[str, object], *, required: bool) -> str | None:
    if "message" not in body:
        if required:
            raise _Refused(400, "invalid_request", "message is required")
        return None
    message = body["message"]
    if not isinstance(message, str) or message == "":
        raise _Refused(400, "invalid_request", "message must be a non-empty string")
    return message


def mount_contract_routes(
    app: FastAPI,
    base_path: str,
    service: ChatService,
    *,
    code_map: Mapping[str, str] | None = None,
) -> None:
    """Serve the eight contract routes under *base_path* from *service*.

    The one route set of every chat. ``mount_chat_turns`` builds the service and calls this; an app
    that builds its own ``ChatService`` calls it directly. *code_map* translates an app's own error
    codes to contract codes in every projected event.
    """
    param = _scope_param(base_path)
    mapping = code_map or {}

    def route(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        async def endpoint(request: Request) -> Response:
            try:
                return await handler(request)
            except _Refused as refused:
                return error_response(refused.status, refused.code, refused.message)
            except ChatConflict as conflict:
                status = 404 if conflict.code == "not_found" else 409
                return error_response(status, conflict.code, conflict.message)
            except TurnRefused as refused:
                return error_response(refused.status, refused.code, refused.message)

        endpoint.__name__ = handler.__name__
        return endpoint

    def scope(request: Request) -> str:
        return str(request.path_params[param])

    async def chat_or_404(request: Request) -> str:
        chat_id = str(request.path_params["chatId"])
        if not await service.chat_exists(scope(request), chat_id):
            raise _Refused(404, "not_found", f"no chat {chat_id}")
        return chat_id

    def turn_or_404(request: Request) -> TurnRecord:
        record = service.turn(
            str(request.path_params["chatId"]), str(request.path_params["turnId"])
        )
        if record is None:
            raise _Refused(404, "not_found", "no such turn")
        return record

    @route
    async def start_chat(request: Request) -> Response:
        body = await _body(request, allowed={"message"}, allow_empty=True)
        message = _message(body, required=False)
        chat_id = service.start_chat()
        if message is None:
            return JSONResponse({"chatId": chat_id, "turn": None}, status_code=201)
        record = await service.send(scope(request), chat_id, message)
        return JSONResponse(
            {"chatId": chat_id, "turn": turn_state(record)}, status_code=201
        )

    @route
    async def read_chat(request: Request) -> Response:
        chat_id = await chat_or_404(request)
        latest = service.latest(chat_id)
        return JSONResponse(
            {"chatId": chat_id, "latestTurn": turn_state(latest) if latest else None}
        )

    @route
    async def send_turn(request: Request) -> Response:
        images: tuple[ChatAttachment, ...] = ()
        if _is_multipart(request):
            body, images = await _multipart_body(request)
        else:
            body = await _body(request, allowed={"message", "messageId"})
        message = _message(body, required=True)
        if "messageId" in body and not isinstance(body["messageId"], str):
            raise _Refused(400, "invalid_request", "messageId must be a string")
        chat_id = await chat_or_404(request)
        record = await service.send(
            scope(request),
            chat_id,
            str(message),
            wait_open=False,
            attachments=images,
        )
        return JSONResponse(turn_state(record), status_code=202)

    @route
    async def read_turn(request: Request) -> Response:
        return JSONResponse(turn_state(turn_or_404(request)))

    @route
    async def stream_turn(request: Request) -> Response:
        record = turn_or_404(request)

        async def lines() -> AsyncIterator[str]:
            terminal = False
            async for line in record.log.follow():
                event = json.loads(line)
                terminal = terminal or event.get("type") in ("done", "error")
                projected = project(event, mapping)
                if projected is not None:
                    yield _line(projected)
            if not terminal and record.state == "stopped":
                # A turn stopped quietly has no line of its own; the contract ends it aborted.
                stopped_line: dict[str, object] = {
                    "type": "error",
                    "code": "aborted",
                    "message": service.stopped_message,
                }
                yield _line(project(stopped_line, mapping) or stopped_line)

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    @route
    async def stop_turn(request: Request) -> Response:
        record = service.stop_turn(
            str(request.path_params["chatId"]), str(request.path_params["turnId"])
        )
        if record is None:
            raise _Refused(404, "not_found", "no such turn")
        return JSONResponse(turn_state(record), status_code=202)

    @route
    async def retry_turn(request: Request) -> Response:
        turn_or_404(request)
        record = await service.retry(
            scope(request),
            str(request.path_params["chatId"]),
            str(request.path_params["turnId"]),
        )
        return JSONResponse(turn_state(record), status_code=202)

    @route
    async def decide_action(request: Request) -> Response:
        body = await _body(request, allowed={"decision"})
        decision = body.get("decision")
        if decision not in _DECISIONS:
            raise _Refused(400, "invalid_request", "decision must be apply or deny")
        turn_or_404(request)
        verdict: Literal["apply", "deny"] = "apply" if decision == "apply" else "deny"
        record = service.decide(
            str(request.path_params["chatId"]),
            str(request.path_params["turnId"]),
            str(request.path_params["actionId"]),
            verdict,
        )
        return JSONResponse(turn_state(record), status_code=202)

    collection = f"{base_path}/chats"
    chat = f"{collection}/{{chatId}}"
    turns_path = f"{chat}/turns"
    turn = f"{turns_path}/{{turnId}}"
    app.add_api_route(
        collection, start_chat, methods=["POST"], name="contract_start_chat"
    )
    app.add_api_route(chat, read_chat, methods=["GET"], name="contract_read_chat")
    app.add_api_route(
        turns_path, send_turn, methods=["POST"], name="contract_send_turn"
    )
    app.add_api_route(turn, read_turn, methods=["GET"], name="contract_read_turn")
    app.add_api_route(
        f"{turn}/stream", stream_turn, methods=["GET"], name="contract_stream_turn"
    )
    app.add_api_route(
        f"{turn}/stop", stop_turn, methods=["POST"], name="contract_stop_turn"
    )
    app.add_api_route(
        f"{turn}/retry", retry_turn, methods=["POST"], name="contract_retry_turn"
    )
    app.add_api_route(
        f"{turn}/actions/{{actionId}}",
        decide_action,
        methods=["POST"],
        name="contract_decide_action",
    )


def mount_chat_turns(
    app: FastAPI,
    base_path: str,
    backend: ChatBackend,
    runner: TurnRunner,
    turns: ChatTurns | None = None,
    *,
    code_map: Mapping[str, str] | None = None,
    reattach_on_stop: bool = True,
    stopped_message: str = STOPPED_MESSAGE,
    lost_code: str = "interrupted",
    lost_message: str = LOST_MESSAGE,
    clock: Callable[[], float] = time.monotonic,
    queue: ChatQueue | None = None,
    flush_options: Callable[[str, list[QueuedMessage]], object | None] | None = None,
    turn_fence: Callable[[], TurnRefused | None] | None = None,
    idle: IdleTracker | None = None,
) -> ChatService:
    """Serve the eight contract routes under *base_path* and return the service they call.

    *base_path* has exactly one path parameter, the scope (an item or a project). The handlers
    parse their bodies themselves, so FastAPI's 422 never leaves the contract. *runner* satisfies
    ``TurnRunner``. *code_map* goes to every ``project`` call. The remaining keywords are
    ``ChatService``'s own.
    """
    service = ChatService(
        backend,
        runner,
        turns,
        reattach_on_stop=reattach_on_stop,
        stopped_message=stopped_message,
        lost_code=lost_code,
        lost_message=lost_message,
        clock=clock,
        queue=queue,
        flush_options=flush_options,
        turn_fence=turn_fence,
        idle=idle,
    )
    mount_contract_routes(app, base_path, service, code_map=code_map)
    return service
