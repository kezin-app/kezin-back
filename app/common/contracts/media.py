"""Media value types. Owner: media.

Holds only `MediaImageValue`, the registry's shared alias used by `PersonRefValue`; the media
ports (`MediaAttachmentService`, `MediaReader`) arrive with the media module.
"""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class MediaImageValue:
    media_id: UUID
    url: str
    alt_text: str | None
    width: int
    height: int
