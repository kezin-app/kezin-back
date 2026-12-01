import hashlib
import io

import pillow_heif
import pytest
from PIL import Image

from app.modules.media.domain.exceptions import UnreadableImage, UnsupportedImageFormat
from app.modules.media.infrastructure.integrations.pillow_image_processor import (
    PillowImageProcessor,
)

PROCESSOR = PillowImageProcessor()
GPS_IFD = 0x8825
ORIENTATION = 0x0112


def _jpeg_with_gps(size: tuple[int, int] = (64, 32), orientation: int = 1) -> bytes:
    image = Image.new("RGB", size, (10, 120, 200))
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    exif[0x010F] = "SyntheticMaker"
    exif[GPS_IFD] = {1: "N", 2: (43.0, 14.0, 17.0), 3: "E", 4: (76.0, 56.0, 43.0)}
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_gps_and_exif_are_removed_from_a_jpeg() -> None:
    source = _jpeg_with_gps()
    assert Image.open(io.BytesIO(source)).getexif().get(GPS_IFD)  # the input has location data

    processed = PROCESSOR.process(source)

    stored = Image.open(io.BytesIO(processed.body))
    assert processed.content_type == "image/jpeg"
    assert dict(stored.getexif()) == {} and not stored.getexif().get_ifd(GPS_IFD)
    assert b"SyntheticMaker" not in processed.body
    assert (processed.width, processed.height) == (64, 32)
    assert processed.sha256 == hashlib.sha256(processed.body).hexdigest()


def test_the_orientation_is_applied_before_the_tag_is_dropped() -> None:
    processed = PROCESSOR.process(_jpeg_with_gps(size=(64, 32), orientation=6))

    assert (processed.width, processed.height) == (32, 64)
    assert dict(Image.open(io.BytesIO(processed.body)).getexif()) == {}


def test_a_png_stays_png_without_text_chunks() -> None:
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("Comment", "SyntheticSecret")
    out = io.BytesIO()
    Image.new("RGBA", (10, 20), (1, 2, 3, 128)).save(out, "PNG", pnginfo=info)

    processed = PROCESSOR.process(out.getvalue())

    assert processed.content_type == "image/png"
    assert b"SyntheticSecret" not in processed.body
    assert (processed.width, processed.height) == (10, 20)


def test_heic_is_converted_to_jpeg() -> None:
    pillow_heif.register_heif_opener()
    out = io.BytesIO()
    Image.new("RGB", (48, 40), (200, 10, 10)).save(out, "HEIF")

    processed = PROCESSOR.process(out.getvalue())

    assert processed.content_type == "image/jpeg"
    assert processed.body.startswith(b"\xff\xd8\xff")
    assert (processed.width, processed.height) == (48, 40)


@pytest.mark.parametrize("data", [b"GIF89a" + b"0" * 30, b"%PDF-1.7 synthetic", b"", b"plain text"])
def test_another_format_is_unsupported_whatever_was_declared(data: bytes) -> None:
    with pytest.raises(UnsupportedImageFormat):
        PROCESSOR.process(data)


def test_a_truncated_or_corrupt_image_is_unreadable() -> None:
    good = _jpeg_with_gps()
    with pytest.raises(UnreadableImage):
        PROCESSOR.process(good[:30])
    with pytest.raises(UnreadableImage):
        PROCESSOR.process(b"\xff\xd8\xff" + b"not an image" * 5)
    with pytest.raises(UnreadableImage):
        PROCESSOR.process(b"\x89PNG\r\n\x1a\n" + b"junk" * 10)
