"""Read a chat send as JSON or as multipart with image attachments. Requires ``[fastapi]``.

The collector applies the rules from ``chat_engine.attachments`` to each part as it arrives, so
the limits and refusal messages have one source.
"""

import json
import types
from typing import Any, Union, get_args, get_origin

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import MultipartParser, parse_options_header

from chat_engine.attachments import (
    ATTACHMENT_FIELD,
    MAX_TEXT_FIELD_BYTES,
    AttachmentRefused,
    ChatAttachment,
    _require_known_type,
    _require_magic,
    _require_name,
    _require_room,
    _require_size,
)


async def read_multipart(
    request: Request,
) -> tuple[dict[str, str], tuple[ChatAttachment, ...]]:
    """Read a multipart send into its text fields and its attachments, in send order.

    The body is parsed as it arrives. A part past the size limit, or a fifth attachment, stops
    the read at once, so the rest of the body is never received.
    """
    content_type = request.headers.get("content-type", "")
    _, params = parse_options_header(content_type)
    boundary = params.get(b"boundary")
    if not boundary:
        raise AttachmentRefused("the multipart body has no boundary")
    collector = _MultipartCollector()
    try:
        parser = MultipartParser(boundary, collector.callbacks())
        async for chunk in request.stream():
            parser.write(chunk)
        parser.finalize()
    except FormParserError as error:
        raise AttachmentRefused("the multipart body is malformed") from error
    return collector.fields, tuple(collector.attachments)


class _MultipartCollector:
    """The callbacks of one multipart parse. Each part is checked as its headers finish."""

    def __init__(self) -> None:
        self.fields: dict[str, str] = {}
        self.attachments: list[ChatAttachment] = []
        self._hname = b""
        self._hvalue = b""
        self._headers: dict[bytes, bytes] = {}
        self._name = ""
        self._filename: str | None = None
        self._content_type = ""
        self._buffer = bytearray()

    def callbacks(self) -> Any:
        return {
            "on_part_begin": self._part_begin,
            "on_part_data": self._part_data,
            "on_part_end": self._part_end,
            "on_header_field": self._header_field,
            "on_header_value": self._header_value,
            "on_header_end": self._header_end,
            "on_headers_finished": self._headers_finished,
            "on_end": lambda: None,
        }

    def _part_begin(self) -> None:
        self._headers = {}
        self._name = ""
        self._filename = None
        self._content_type = ""
        self._buffer = bytearray()

    def _header_field(self, data: bytes, start: int, end: int) -> None:
        self._hname += data[start:end]

    def _header_value(self, data: bytes, start: int, end: int) -> None:
        self._hvalue += data[start:end]

    def _header_end(self) -> None:
        self._headers[self._hname.lower()] = self._hvalue
        self._hname = b""
        self._hvalue = b""

    def _headers_finished(self) -> None:
        disposition = self._headers.get(b"content-disposition", b"")
        _, options = parse_options_header(disposition)
        if b"name" not in options:
            raise AttachmentRefused("a multipart part has no field name")
        self._name = options[b"name"].decode("utf-8", errors="replace")
        self._content_type = (
            self._headers.get(b"content-type", b"")
            .decode("latin-1")
            .split(";")[0]
            .strip()
        )
        has_filename = b"filename" in options
        if self._name == ATTACHMENT_FIELD and not has_filename:
            raise AttachmentRefused(
                f"every {ATTACHMENT_FIELD!r} part needs a file name"
            )
        if not has_filename:
            return
        if self._name != ATTACHMENT_FIELD:
            raise AttachmentRefused(
                f"a file part must be named {ATTACHMENT_FIELD!r}, not {self._name!r}"
            )
        self._filename = options[b"filename"].decode("utf-8", errors="replace")
        _require_name(self._filename)
        _require_room(len(self.attachments) + 1)
        _require_known_type(self._filename, self._content_type)

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        self._buffer += data[start:end]
        if self._filename is not None:
            _require_size(self._filename, len(self._buffer))
        elif len(self._buffer) > MAX_TEXT_FIELD_BYTES:
            raise AttachmentRefused(
                f"field {self._name!r} is larger than {MAX_TEXT_FIELD_BYTES} bytes"
            )

    def _part_end(self) -> None:
        if self._filename is None:
            self.fields[self._name] = bytes(self._buffer).decode(
                "utf-8", errors="replace"
            )
            return
        data = bytes(self._buffer)
        _require_magic(self._filename, self._content_type, data)
        name = self._filename.replace("\\", "/").rsplit("/", 1)[-1]
        self.attachments.append(
            ChatAttachment(name=name, content_type=self._content_type, data=data)
        )


def _is_text(annotation: Any) -> bool:
    """Whether a model field takes text: `str`, or `str` with `None`."""
    if annotation is str:
        return True
    if get_origin(annotation) in (Union, types.UnionType):
        args = get_args(annotation)
        return str in args and all(arg in (str, type(None)) for arg in args)
    return False


def _typed_fields(model: type[BaseModel], fields: dict[str, str]) -> dict[str, Any]:
    """The text fields as the model reads them: a non-text field is JSON when it parses."""
    body: dict[str, Any] = {}
    for key, value in fields.items():
        info = model.model_fields.get(key)
        if info is None or _is_text(info.annotation):
            body[key] = value
            continue
        try:
            body[key] = json.loads(value)
        except ValueError:
            body[key] = value
    return body


def _validate[Model: BaseModel](model: type[Model], body: Any) -> Model:
    """Validate *body* with the model. A failure answers as a JSON body's 422 does."""
    try:
        return model.model_validate(body)
    except ValidationError as error:
        errors = [
            {**item, "loc": ("body", *item.get("loc", ()))} for item in error.errors()
        ]
        raise RequestValidationError(errors) from error


async def read_send_body[Model: BaseModel](
    request: Request,
    model: type[Model],
    *,
    allowed_fields: set[str] | None = None,
) -> tuple[Model, tuple[ChatAttachment, ...]]:
    """Read a send body as JSON, or as multipart with its attachments.

    A JSON body is validated as it is today and carries no attachments. A multipart body's text
    fields are validated as JSON keys are. `allowed_fields`, when set, drops every other text
    field of a multipart body first. A model failure raises `RequestValidationError`; an
    attachment rule failure raises `AttachmentRefused`.
    """
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        try:
            body = await request.json()
        except ValueError as error:
            raise RequestValidationError(
                [
                    {
                        "type": "json_invalid",
                        "loc": ("body", 0),
                        "msg": "JSON decode error",
                        "input": {},
                    }
                ]
            ) from error
        return _validate(model, body), ()
    fields, attachments = await read_multipart(request)
    if allowed_fields is not None:
        fields = {key: value for key, value in fields.items() if key in allowed_fields}
    return _validate(model, _typed_fields(model, fields)), attachments
