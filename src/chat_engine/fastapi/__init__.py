"""Optional HTTP helpers for the chat wire contract. Requires the ``[fastapi]`` extra.

The core modules (``chat_engine.events``, ``chat_engine.contract``,
``chat_engine.attachments``) never import this package.
"""

from fastapi.responses import JSONResponse

from chat_engine.contract import error_body
from chat_engine.fastapi.attachments import read_multipart, read_send_body

__all__ = ["error_response", "read_multipart", "read_send_body"]


def error_response(status: int, code: str, message: str) -> JSONResponse:
    """An error answer with the contract's ``{"error", "code"}`` body and *status*."""
    return JSONResponse(error_body(message, code), status_code=status)
