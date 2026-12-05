from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.outbox import EventOutbox
from app.modules.events.application.operations.load_authored_event_operation import (
    load_authored_event,
)
from app.modules.events.domain.enums import EventState
from app.modules.events.domain.events import event_deleted_event
from app.modules.events.domain.exceptions import (
    EventDeleteNotAllowedError,
    EventNotDeletableError,
)
from app.modules.events.domain.interfaces.repositories import (
    EventLifecycleRepository,
    UnitOfWork,
)

OWNER_MODULE = "events"


class DeleteEventUseCase:
    """`events_delete_event`: the author discards a returned draft that was never published
    (events.yaml; BRQ-04 4.6 Draft to Deleted, R12; AD-16; Decision Q-EVENTS-5; `_lifecycle.md`
    T12).

    Order: one clock reading; the `events` row lock and the author check; the guards; the soft
    delete; the release of the photo claims; the outbox row; one commit. An ever-published event
    is refused whatever its state: it is cancelled, never deleted.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        media: MediaAttachmentService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._media = media
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, organizer_id: UUID, event_id: UUID) -> None:
        now = self._clock()
        event = await load_authored_event(event_id, organizer_id, repository=self._repository)
        if event.first_published_at is not None:
            raise EventDeleteNotAllowedError
        if event.state is not EventState.DRAFT:
            raise EventNotDeletableError
        photos = await self._repository.list_photos(event.id)
        await self._repository.soft_delete_event(event.id, now)
        if photos:
            await self._media.release(
                self._session,
                [photo.media_id for photo in photos],
                OWNER_MODULE,
                ref_id=event.id,
            )
        await self._outbox.emit(event_deleted_event(event, deleted_at=now))
        await self._unit_of_work.commit()
