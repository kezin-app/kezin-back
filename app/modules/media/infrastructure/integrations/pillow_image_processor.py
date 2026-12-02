import hashlib
import io
from typing import Final

import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

from app.modules.media.domain.entities import ProcessedImage
from app.modules.media.domain.exceptions import UnreadableImage, UnsupportedImageFormat
from app.modules.media.domain.interfaces.integrations import ImageProcessor
from app.modules.media.domain.rules.image_formats import PNG, sniff_image_type, stored_content_type

JPEG_QUALITY: Final = 90
# Larger images are refused as unreadable instead of exhausting memory (decompression bomb).
MAX_PIXELS: Final = 50_000_000

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class PillowImageProcessor(ImageProcessor):
    """Pillow and pillow-heif (D-24). The output is a fresh encode, so EXIF, GPS, XMP and text
    chunks of the input never reach the stored file; the orientation is applied first, and the
    colour profile is not carried over."""

    def process(self, data: bytes) -> ProcessedImage:
        real_type = sniff_image_type(data)
        if real_type is None:
            raise UnsupportedImageFormat
        try:
            with Image.open(io.BytesIO(data)) as opened:
                opened.load()
                oriented = ImageOps.exif_transpose(opened)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise UnreadableImage from exc
        output_type = stored_content_type(real_type)
        encoded = io.BytesIO()
        try:
            if output_type == PNG:
                clean = (
                    oriented
                    if oriented.mode in {"RGB", "RGBA", "L", "LA", "P"}
                    else oriented.convert("RGBA")
                )
                clean.save(encoded, "PNG", optimize=True)
            else:
                clean = oriented.convert("RGB")
                clean.save(encoded, "JPEG", quality=JPEG_QUALITY, optimize=True)
        except (OSError, ValueError) as exc:
            raise UnreadableImage from exc
        body = encoded.getvalue()
        width, height = clean.size
        return ProcessedImage(
            body=body,
            content_type=output_type,
            width=width,
            height=height,
            sha256=hashlib.sha256(body).hexdigest(),
        )
