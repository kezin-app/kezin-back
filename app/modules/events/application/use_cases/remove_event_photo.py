from app.common.clock import Clock, utc_now
from app.common.contracts.media_events import EVENT_PHOTO_PURPOSE
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import MediaEventCommand
from app.modules.events.domain.events import event_photo_removed_event
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository


class RemoveEventPhotoUseCase:
    """The consumer of `media.media.rejected` and `media.media.hidden` for an event photo
    (BRQ-04 A17, R7, AC15; adversary F11). A rejected file loses its `event_photos` row; a hidden
    one keeps it, because media owns visibility and the cover is read live as the visible photo
    with the lowest position. Both tell the organizer through `events.event.photo_removed`. It
    runs on the worker's session and never commits.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._outbox = outbox
        self._clock = clock

    async def execute(self, command: MediaEventCommand, *, delete_row: bool) -> bool:
        """True when the photo belonged to an event."""
        if command.purpose != EVENT_PHOTO_PURPOSE:
            return False
        photo = await self._repository.find_photo_by_media_id(command.media_id)
        if photo is None:
            return False
        event = await self._repository.get_event(photo.event_id, for_update=True)
        if event is None:
            return False
        if delete_row:
            await self._repository.delete_photo(photo.id)
        await self._outbox.emit(
            event_photo_removed_event(
                event,
                media_id=command.media_id,
                reason_code=command.reason_code,
                removed_at=self._clock(),
            )
        )
        return True
