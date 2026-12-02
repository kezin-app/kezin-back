import pytest

from app.modules.media.domain.rules.image_formats import (
    HEIC,
    JPEG,
    PNG,
    sniff_image_type,
    stored_content_type,
)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"\xff\xd8\xff\xe0" + b"0" * 20, JPEG),
        (b"\x89PNG\r\n\x1a\n" + b"0" * 20, PNG),
        (b"\x00\x00\x00\x1cftypheic" + b"0" * 20, HEIC),
        (b"\x00\x00\x00\x18ftypmif1" + b"0" * 20, HEIC),
        (b"GIF89a" + b"0" * 20, None),
        (b"%PDF-1.7", None),
        (b"\x00\x00\x00\x1cftypmp42" + b"0" * 20, None),
        (b"", None),
    ],
)
def test_the_real_type_comes_from_the_bytes(data: bytes, expected: str | None) -> None:
    assert sniff_image_type(data) == expected


def test_heic_is_stored_as_jpeg_and_png_stays_png() -> None:
    assert stored_content_type(HEIC) == JPEG
    assert stored_content_type(JPEG) == JPEG
    assert stored_content_type(PNG) == PNG
