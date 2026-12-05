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


async def replace_event_photos(
    event_id: UUID,
    organizer_id: UUID,
    desired: Sequence[EventPhotoChoice],
    current: Sequence[EventPhoto],
    *,
    media: MediaAttachmentService,
    repository: EventLifecycleRepository,
    session: AsyncSession,
) -> None:
    """Stores the photo list an edit sends: claims the files that are new, releases the ones
    left out and rewrites the rows in cover order (BRQ-04 R7, A17)."""
    held = {photo.media_id for photo in current}
    wanted = {photo.media_id for photo in desired}
    added = [photo.media_id for photo in desired if photo.media_id not in held]
    if added:
        try:
            await media.attach(
                session, organizer_id, added, "event_photo", OWNER_MODULE, ref_id=event_id
            )
        except (MediaNotFound, MediaNotReady, MediaPurposeMismatch, MediaAlreadyClaimed) as error:
            raise EventPhotoInvalidError from error
    await repository.replace_photos(
        event_id,
        [
            EventPhoto(
                id=uuid4(),
                event_id=event_id,
                media_id=photo.media_id,
                alt_text=photo.alt_text.strip(),
                position=position,
            )
            for position, photo in enumerate(desired)
        ],
    )
    removed = [media_id for media_id in held if media_id not in wanted]
    if removed:
        await media.release(session, removed, OWNER_MODULE, ref_id=event_id)
