"""The attachment limits and non-HTTP rules (design D6; tasks 2.2, 2.3)."""

import pytest

from chat_engine.attachments import (
    ATTACHMENT_EXTENSIONS,
    ATTACHMENT_FIELD,
    ATTACHMENT_MEDIA_TYPES,
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS,
    AttachmentRefused,
    ChatAttachment,
    attachment_matches_type,
    check_attachments,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
GIF87 = b"GIF87a" + b"\x00" * 16
GIF89 = b"GIF89a" + b"\x00" * 16
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 8


def _attachments(*items: tuple[str, str, bytes]) -> list[ChatAttachment]:
    return [
        ChatAttachment(name=name, content_type=content_type, data=data)
        for name, content_type, data in items
    ]


def test_the_four_image_types_are_the_only_accepted_types() -> None:
    assert ATTACHMENT_MEDIA_TYPES == (
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
    )
    assert ATTACHMENT_EXTENSIONS == {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/gif": "gif",
        "image/webp": "webp",
    }


def test_the_limits_are_four_images_of_ten_mebibytes_in_the_attachments_field() -> None:
    assert MAX_ATTACHMENTS == 4
    assert MAX_ATTACHMENT_BYTES == 10_485_760
    assert ATTACHMENT_FIELD == "attachments"


# TC7: the magic bytes of each type, and bytes that do not match.
@pytest.mark.parametrize(
    ("content_type", "data"),
    [
        pytest.param("image/png", PNG, id="png"),
        pytest.param("image/jpeg", JPEG, id="jpeg"),
        pytest.param("image/gif", GIF87, id="gif87"),
        pytest.param("image/gif", GIF89, id="gif89"),
        pytest.param("image/webp", WEBP, id="webp"),
    ],
)
def test_attachment_matches_type_accepts_the_true_magic_bytes(
    content_type: str, data: bytes
) -> None:
    assert attachment_matches_type(content_type, data) is True


@pytest.mark.parametrize(
    ("content_type", "data"),
    [
        pytest.param("image/png", JPEG, id="png-with-jpeg-bytes"),
        pytest.param("image/jpeg", PNG, id="jpeg-with-png-bytes"),
        pytest.param("image/gif", PNG, id="gif-with-png-bytes"),
        pytest.param(
            "image/webp", b"RIFF\x00\x00\x00\x00NOPE", id="webp-riff-without-webp"
        ),
        pytest.param("image/webp", b"XXXX\x00\x00\x00\x00WEBP", id="webp-without-riff"),
        pytest.param("image/svg+xml", b"<svg/>", id="unknown-type"),
    ],
)
def test_attachment_matches_type_rejects_wrong_or_unknown_bytes(
    content_type: str, data: bytes
) -> None:
    assert attachment_matches_type(content_type, data) is False


# TC8: check_attachments applies count, type, size, magic and name rules.
def test_check_attachments_accepts_four_valid_images() -> None:
    attachments = _attachments(
        ("a.png", "image/png", PNG),
        ("b.jpg", "image/jpeg", JPEG),
        ("c.gif", "image/gif", GIF89),
        ("d.webp", "image/webp", WEBP),
    )

    assert check_attachments(attachments) is None


@pytest.mark.parametrize(
    ("attachments", "reason_part"),
    [
        pytest.param(
            [("a.png", "image/png", PNG)] * 5,
            "at most 4",
            id="five-images",
        ),
        pytest.param(
            [("a.svg", "image/svg+xml", b"<svg/>")],
            "image/svg+xml",
            id="unknown-type",
        ),
        pytest.param(
            [("big.png", "image/png", PNG + b"\x00" * MAX_ATTACHMENT_BYTES)],
            str(MAX_ATTACHMENT_BYTES),
            id="over-the-size-limit",
        ),
        pytest.param(
            [("a.png", "image/png", JPEG)],
            "image/png",
            id="magic-bytes-do-not-match",
        ),
        pytest.param(
            [("   ", "image/png", PNG)],
            "no file name",
            id="blank-name",
        ),
    ],
)
def test_check_attachments_refuses_a_broken_rule(
    attachments: list[tuple[str, str, bytes]], reason_part: str
) -> None:
    with pytest.raises(AttachmentRefused) as caught:
        check_attachments(_attachments(*attachments))

    assert caught.value.code == "invalid_request"
    assert reason_part in caught.value.reason
    assert str(caught.value) == caught.value.reason
