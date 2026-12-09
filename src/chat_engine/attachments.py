"""Image attachments on a chat send: the limits and the rules, with no HTTP library.

This module is the only source of the attachment limits (4 images, 10 MiB each, 4 media types)
and of the refusal messages. The optional ``chat_engine.fastapi`` layer parses a multipart send
and applies these rules; a runner or a test applies them itself with :func:`check_attachments`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, get_args

AttachmentMediaType = Literal["image/png", "image/jpeg", "image/gif", "image/webp"]
ATTACHMENT_MEDIA_TYPES: tuple[str, ...] = get_args(AttachmentMediaType)
# The file extension of each type, as the turn's folder names it.
ATTACHMENT_EXTENSIONS: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
}
MAX_ATTACHMENTS = 4
MAX_ATTACHMENT_BYTES = 10_485_760
# The one multipart field name that carries a file.
ATTACHMENT_FIELD = "attachments"
# A text field is a message or an id. This bound keeps a field from filling memory.
MAX_TEXT_FIELD_BYTES = 1_048_576
_MAGIC_BYTES: dict[str, tuple[bytes, ...]] = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (),  # checked by the RIFF/WEBP shape below
}


@dataclass(frozen=True)
class ChatAttachment:
    """One image the operator attached to a send."""

    name: str
    content_type: str
    data: bytes


class AttachmentRefused(Exception):
    """A send broke an attachment rule. The route answers 400 with this code and reason."""

    code = "invalid_request"

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def attachment_matches_type(content_type: str, data: bytes) -> bool:
    """Whether the first bytes of *data* are the file type *content_type* declares."""
    if content_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    magics = _MAGIC_BYTES.get(content_type)
    if magics is None:
        return False
    return any(data.startswith(magic) for magic in magics)


def _require_room(count: int) -> None:
    """Refuse *count* attachments when that is more than the limit."""
    if count > MAX_ATTACHMENTS:
        raise AttachmentRefused(
            f"at most {MAX_ATTACHMENTS} attachments are accepted, got more"
        )


def _require_name(name: str) -> None:
    """Refuse an attachment with a blank file name."""
    if name.strip() == "":
        raise AttachmentRefused("an attachment has no file name")


def _require_known_type(name: str, content_type: str) -> None:
    """Refuse an attachment whose declared type is not one of the four media types."""
    if content_type not in ATTACHMENT_MEDIA_TYPES:
        raise AttachmentRefused(
            f"attachment {name!r} has type {content_type or 'none'}; "
            f"only {', '.join(ATTACHMENT_MEDIA_TYPES)} are accepted"
        )


def _require_size(name: str, size: int) -> None:
    """Refuse an attachment larger than the byte limit."""
    if size > MAX_ATTACHMENT_BYTES:
        raise AttachmentRefused(
            f"attachment {name!r} is larger than {MAX_ATTACHMENT_BYTES} bytes"
        )


def _require_magic(name: str, content_type: str, data: bytes) -> None:
    """Refuse an attachment whose bytes are not of its declared type."""
    if not attachment_matches_type(content_type, data):
        raise AttachmentRefused(f"attachment {name!r} is not a {content_type} file")


def check_attachments(attachments: Sequence[ChatAttachment]) -> None:
    """Apply the count, name, type, size and magic-byte rules to *attachments*.

    Raises :class:`AttachmentRefused` with ``invalid_request`` and a reason naming the rule.
    """
    _require_room(len(attachments))
    for attachment in attachments:
        _require_name(attachment.name)
        _require_known_type(attachment.name, attachment.content_type)
        _require_size(attachment.name, len(attachment.data))
        _require_magic(attachment.name, attachment.content_type, attachment.data)
