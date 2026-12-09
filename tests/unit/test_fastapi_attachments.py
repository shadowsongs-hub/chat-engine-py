"""The optional FastAPI layer: send parsing and the contract error response (design D6).

Most cases drive a FastAPI test app. A few use a Starlette request over a receive callable, where
the read must stop before the body ends.
"""

import asyncio
import json
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from chat_engine.attachments import (
    MAX_ATTACHMENT_BYTES,
    MAX_TEXT_FIELD_BYTES,
    AttachmentRefused,
    ChatAttachment,
)
from chat_engine.fastapi import error_response, read_multipart, read_send_body

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
GIF89 = b"GIF89a" + b"\x00" * 16
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 8
BOUNDARY = "xBOUNDARYx"


class Body(BaseModel):
    message: str
    messageId: str | None = None


class Tagged(BaseModel):
    message: str
    tags: list[str] = []
    count: int = 0


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str


def _app(
    model: type[BaseModel] = Body, *, allowed_fields: set[str] | None = None
) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(AttachmentRefused)
    async def _refused(_request: Request, error: AttachmentRefused) -> Any:
        return error_response(400, error.code, error.reason)

    @app.post("/send")
    async def send(request: Request) -> dict[str, Any]:
        payload, attachments = await read_send_body(
            request, model, allowed_fields=allowed_fields
        )
        return {
            "payload": payload.model_dump(),
            "attachments": [
                {
                    "name": attachment.name,
                    "contentType": attachment.content_type,
                    "size": len(attachment.data),
                }
                for attachment in attachments
            ],
        }

    return app


def _part(
    name: str, value: bytes, *, filename: str | None = None, ctype: str | None = None
) -> bytes:
    disposition = f'form-data; name="{name}"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    head = f"--{BOUNDARY}\r\nContent-Disposition: {disposition}\r\n"
    if ctype is not None:
        head += f"Content-Type: {ctype}\r\n"
    return head.encode() + b"\r\n" + value + b"\r\n"


def _multipart(*parts: bytes) -> bytes:
    return b"".join(parts) + f"--{BOUNDARY}--\r\n".encode()


class Recorder:
    """A receive callable that serves the body in chunks and counts the chunks it served."""

    def __init__(self, body: bytes, chunk: int = 65536) -> None:
        self.chunks = [body[i : i + chunk] for i in range(0, len(body), chunk)] or [b""]
        self.total = len(self.chunks)
        self.served = 0

    async def __call__(self) -> dict[str, Any]:
        if self.served < len(self.chunks):
            chunk = self.chunks[self.served]
            self.served += 1
            more = self.served < len(self.chunks)
            return {"type": "http.request", "body": chunk, "more_body": more}
        return {"type": "http.disconnect"}


def _request(body: bytes, content_type: str) -> tuple[Request, Recorder]:
    recorder = Recorder(body)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(b"content-type", content_type.encode())],
    }
    return Request(scope, recorder), recorder


def _mp(body: bytes) -> tuple[Request, Recorder]:
    return _request(body, f"multipart/form-data; boundary={BOUNDARY}")


def _read(
    body: bytes, content_type: str | None = None, model: type[BaseModel] = Body
) -> tuple[Any, tuple[ChatAttachment, ...]]:
    request, _ = _request(
        body, content_type or f"multipart/form-data; boundary={BOUNDARY}"
    )
    return asyncio.run(read_send_body(request, model))


def _refusal(body: bytes, content_type: str | None = None) -> AttachmentRefused:
    with pytest.raises(AttachmentRefused) as caught:
        _read(body, content_type)
    assert caught.value.code == "invalid_request"
    return caught.value


# --- TC1: a JSON body ---------------------------------------------------------------------------


def test_tc1_json_body_fills_the_model_and_carries_no_attachments() -> None:
    client = TestClient(_app())

    response = client.post("/send", json={"message": "hello", "messageId": "m1"})

    assert response.status_code == 200
    assert response.json() == {
        "payload": {"message": "hello", "messageId": "m1"},
        "attachments": [],
    }


def test_json_body_that_fails_the_model_is_a_422_with_body_locations() -> None:
    client = TestClient(_app())

    response = client.post("/send", json={"messageId": "m1"})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "message"]


def test_json_body_that_is_not_json_is_a_422_json_invalid() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        content=b"{not json",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "json_invalid"


# --- TC2: a multipart body ----------------------------------------------------------------------


def test_tc2_multipart_fills_the_model_and_keeps_the_two_png_parts_in_order() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        data={"message": "look"},
        files=[
            ("attachments", ("a.png", PNG, "image/png")),
            ("attachments", ("b.png", PNG + b"x", "image/png")),
        ],
    )

    assert response.status_code == 200
    assert response.json() == {
        "payload": {"message": "look", "messageId": None},
        "attachments": [
            {"name": "a.png", "contentType": "image/png", "size": len(PNG)},
            {"name": "b.png", "contentType": "image/png", "size": len(PNG) + 1},
        ],
    }


def test_read_multipart_returns_the_text_fields_and_the_attachments() -> None:
    body = _multipart(
        _part("message", b"hello"),
        _part("messageId", b"abc"),
        _part("attachments", PNG, filename="a.png", ctype="image/png"),
    )
    request, _ = _mp(body)

    fields, attachments = asyncio.run(read_multipart(request))

    assert fields == {"message": "hello", "messageId": "abc"}
    assert attachments == (
        ChatAttachment(name="a.png", content_type="image/png", data=PNG),
    )


def test_an_attachment_named_by_path_keeps_only_its_last_segment() -> None:
    body = _multipart(
        _part("message", b"m"),
        _part("attachments", PNG, filename="pics\\shot.png", ctype="image/png"),
    )

    _, attachments = _read(body)

    assert attachments[0].name == "shot.png"


# --- TC3: every broken multipart rule -----------------------------------------------------------


def test_tc3_a_body_with_no_boundary_is_refused() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        content=b"--x\r\n",
        headers={"content-type": "multipart/form-data"},
    )

    assert response.status_code == 400
    assert "boundary" in response.json()["error"]


def test_tc3_a_part_without_a_name_is_refused() -> None:
    body = _multipart(
        f"--{BOUNDARY}\r\nContent-Disposition: form-data\r\n\r\nx\r\n".encode()
    )

    assert "field name" in _refusal(body).reason


def test_tc3_a_file_part_not_named_attachments_is_refused() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        data={"message": "m"},
        files={"upload": ("a.png", PNG, "image/png")},
    )

    assert response.status_code == 400
    assert "attachments" in response.json()["error"]


def test_tc3_an_attachments_part_without_a_filename_is_refused() -> None:
    body = _multipart(
        _part("message", b"m"), _part("attachments", PNG, ctype="image/png")
    )

    assert "file name" in _refusal(body).reason


def test_tc3_five_files_are_refused_naming_the_count() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        data={"message": "m"},
        files=[
            ("attachments", (f"{index}.png", PNG, "image/png")) for index in range(5)
        ],
    )

    assert response.status_code == 400
    assert "at most 4" in response.json()["error"]


def test_tc3_a_file_one_byte_over_the_limit_is_refused_and_stops_reading() -> None:
    data = PNG + b"\x00" * (MAX_ATTACHMENT_BYTES + 1 - len(PNG))
    body = _multipart(
        _part("message", b"m"),
        _part("attachments", data, filename="big.png", ctype="image/png"),
        _part(
            "attachments",
            PNG + b"\x00" * (4 * MAX_ATTACHMENT_BYTES // 5),
            filename="after.png",
            ctype="image/png",
        ),
    )
    request, recorder = _mp(body)

    with pytest.raises(AttachmentRefused) as caught:
        asyncio.run(read_send_body(request, Body))

    assert str(MAX_ATTACHMENT_BYTES) in caught.value.reason
    assert recorder.served < recorder.total


def test_tc3_a_text_field_over_the_limit_is_refused() -> None:
    body = _multipart(_part("message", b"x" * (MAX_TEXT_FIELD_BYTES + 1)))

    assert str(MAX_TEXT_FIELD_BYTES) in _refusal(body).reason


def test_tc3_bytes_that_do_not_match_the_declared_type_are_refused() -> None:
    client = TestClient(_app())

    response = client.post(
        "/send",
        data={"message": "m"},
        files={"attachments": ("a.png", JPEG, "image/png")},
    )

    assert response.status_code == 400
    assert "image/png" in response.json()["error"]


def test_tc3_a_file_of_exactly_the_limit_is_accepted_and_the_four_types_are_ok() -> (
    None
):
    at_limit = PNG + b"\x00" * (MAX_ATTACHMENT_BYTES - len(PNG))
    body = _multipart(
        _part("message", b"m"),
        _part("attachments", at_limit, filename="big.png", ctype="image/png"),
        _part("attachments", WEBP, filename="a.webp", ctype="image/webp"),
        _part("attachments", GIF89, filename="b.gif", ctype="image/gif"),
        _part("attachments", JPEG, filename="c.jpg", ctype="image/jpeg"),
    )

    _, attachments = _read(body)

    assert [attachment.content_type for attachment in attachments] == [
        "image/png",
        "image/webp",
        "image/gif",
        "image/jpeg",
    ]
    assert len(attachments[0].data) == MAX_ATTACHMENT_BYTES


# --- TC4: non-text model fields and allowed_fields ----------------------------------------------


def test_tc4_a_non_text_model_field_sent_as_json_text_is_parsed() -> None:
    body = _multipart(
        _part("message", b"hi"),
        _part("tags", b'["a", "b"]'),
        _part("count", b"3"),
    )

    model, attachments = _read(body, model=Tagged)

    assert model == Tagged(message="hi", tags=["a", "b"], count=3)
    assert attachments == ()


def test_tc4_allowed_fields_drops_the_other_text_fields_of_a_multipart_body() -> None:
    body = _multipart(_part("message", b"hi"), _part("junk", b"x"))
    request, _ = _mp(body)

    model, _ = asyncio.run(read_send_body(request, Strict, allowed_fields={"message"}))

    assert model == Strict(message="hi")


def test_tc4_a_field_outside_allowed_fields_would_otherwise_fail_the_model() -> None:
    body = _multipart(_part("message", b"hi"), _part("junk", b"x"))
    request, _ = _mp(body)

    with pytest.raises(RequestValidationError):
        asyncio.run(read_send_body(request, Strict))


# --- TC5: the contract error response -----------------------------------------------------------


def test_tc5_error_response_carries_the_contract_body_and_status() -> None:
    response = error_response(400, "invalid_request", "m")

    assert response.status_code == 400
    assert json.loads(response.body) == {"error": "m", "code": "invalid_request"}
