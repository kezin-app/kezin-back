"""Real image type from the first bytes (BRQ-02 R12; D-24). The declared type is a hint only."""

from typing import Final

JPEG: Final = "image/jpeg"
PNG: Final = "image/png"
HEIC: Final = "image/heic"

_PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE: Final = b"\xff\xd8\xff"
_HEIF_BRANDS: Final = frozenset(
    {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1"}
)


def sniff_image_type(data: bytes) -> str | None:
    """`image/jpeg`, `image/png` or `image/heic` by magic bytes; `None` for anything else."""
    if data.startswith(_JPEG_SIGNATURE):
        return JPEG
    if data.startswith(_PNG_SIGNATURE):
        return PNG
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return HEIC
    return None


def stored_content_type(real_type: str) -> str:
    """HEIC is converted to JPEG and the original is not kept (D-24)."""
    return PNG if real_type == PNG else JPEG
