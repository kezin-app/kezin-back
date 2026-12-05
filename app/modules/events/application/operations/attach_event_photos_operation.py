from collections.abc import Sequence
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import (
    MediaAlreadyClaimed,
    MediaAttachmentService,
    MediaNotFound,
    MediaNotReady,
    MediaPurposeMismatch,
)
from app.modules.events.application.dto import EventPhotoChoice
from app.modules.events.domain.entities import EventPhoto
from app.modules.events.domain.exceptions import EventPhotoInvalidError
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository

OWNER_MODULE = "events"


async def attach_event_photos(
    event_id: UUID,
    organizer_id: UUID,
    photos: Sequence[EventPhotoChoice],
    *,
    media: MediaAttachmentService,
    repository: EventLifecycleRepository,
    session: AsyncSession,
) -> None:
    """Claims the media objects for the event and stores the photo rows in cover order
    (BRQ-04 R7, A17). A media object that is not the organizer's, not ready, not an event photo
    or already used gives EVENT_PHOTO_INVALID.
    """
    if not photos:
        return
    try:
        await media.attach(
            session,
            organizer_id,
            [photo.media_id for photo in photos],
            "event_photo",
            OWNER_MODULE,
            ref_id=event_id,
        )
    except (MediaNotFound, MediaNotReady, MediaPurposeMismatch, MediaAlreadyClaimed) as error:
        raise EventPhotoInvalidError from error
    await repository.insert_photos(
        [
            EventPhoto(
                id=uuid4(),
                event_id=event_id,
                media_id=photo.media_id,
                alt_text=photo.alt_text.strip(),
                position=position,
            )
            for position, photo in enumerate(photos)
        ]
    )
