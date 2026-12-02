from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import (
    MediaAlreadyClaimed,
    MediaAttachmentService,
    MediaNotFound,
    MediaNotReady,
    MediaPurposeMismatch,
)
from app.modules.places.domain.exceptions import PlacePhotoInvalidError

OWNER_MODULE = "places"


async def attach_place_photos(
    media: MediaAttachmentService,
    session: AsyncSession,
    *,
    staff_id: UUID,
    place_id: UUID,
    media_ids: Sequence[UUID],
) -> None:
    """Claim the added photos for the place (`place_photo` media the staff member uploaded).
    An unknown, foreign, unready or wrongly purposed object is `PLACE_PHOTO_INVALID`."""
    try:
        await media.attach(
            session, staff_id, sorted(media_ids), "place_photo", OWNER_MODULE, place_id
        )
    except (MediaNotFound, MediaNotReady, MediaPurposeMismatch, MediaAlreadyClaimed) as error:
        raise PlacePhotoInvalidError() from error
