from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.places.application.dto import AdminPlaceDto
from app.modules.places.application.operations.load_admin_place_operation import load_admin_place
from app.modules.places.domain.enums import PlaceState
from app.modules.places.domain.events import place_updated_event
from app.modules.places.domain.exceptions import PlaceNotArchivedError, PlaceNotFoundError
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
    UnitOfWork,
)
from app.modules.places.domain.rules.checked_at import local_today


class RestorePlaceUseCase:
    """`admin_places_restore_place` (places.admin.yaml; BRQ-13 S6; BRQ-04 4.6; Decision D-13).

    Roles: super_admin, admin, moderator. archived -> active. Order: lock the place row
    (`PLACE_NOT_FOUND`, `PLACE_NOT_ARCHIVED`), clear `archived_at`, emit `places.place.updated`
    (`changed_fields = ["state"]`, hours unchanged), audit with the reason last, commit. The
    clock is read once.
    """

    def __init__(
        self,
        places: PlaceRepository,
        admin_places: AdminPlaceRepository,
        catalogs: CatalogReader,
        activity: EventActivityReader,
        media: MediaReader,
        people: PersonReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._places = places
        self._admin_places = admin_places
        self._catalogs = catalogs
        self._activity = activity
        self._media = media
        self._people = people
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, place_id: UUID, reason: str
    ) -> AdminPlaceDto:
        now = self._clock()
        try:
            record = await self._admin_places.lock_place(place_id)
            if record is None:
                raise PlaceNotFoundError()
            if record.state != PlaceState.ARCHIVED:
                raise PlaceNotArchivedError()
            await self._admin_places.set_state(
                place_id,
                state=PlaceState.ACTIVE,
                archived_at=None,
                staff_id=principal.user_id,
                now=now,
            )
            await self._outbox.emit(
                place_updated_event(place_id, ("state",), hours_changed=False, updated_at=now)
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="places.place.restore",
                module="places",
                object_type="place",
                object_id=place_id,
                reason=reason,
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await load_admin_place(
            self._places,
            self._admin_places,
            self._catalogs,
            self._activity,
            self._media,
            self._people,
            place_id,
            local_today(now),
        )
