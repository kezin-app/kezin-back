from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.people import PersonReader
from app.modules.places.application.dto import AdminPlaceDto, UpsertPlaceCommand
from app.modules.places.application.mappers.place_draft_mapper import place_draft
from app.modules.places.application.operations.attach_place_photos_operation import (
    attach_place_photos,
)
from app.modules.places.application.operations.load_admin_place_operation import load_admin_place
from app.modules.places.application.operations.resolve_place_catalog_items_operation import (
    resolve_place_catalog_items,
)
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
    UnitOfWork,
)
from app.modules.places.domain.rules.checked_at import local_today
from app.modules.places.domain.rules.place_validation import (
    validate_hours,
    validate_kind_fields,
    validate_photos,
)


class CreatePlaceUseCase:
    """`admin_places_create_place` (places.admin.yaml; BRQ-13 S6 steps 1-2, 4, R6; BRQ-04 S7, R13,
    R14, 4.7; Decisions Q-PLACES-1, D-13, Q-DISTRICT).

    Roles: super_admin, admin, moderator. Validation order, first failure wins: kind fields,
    hours, catalog ids (the district is derived from the point when empty), photos, then the
    media claim. One transaction: insert the place and its children, claim the photos, audit
    last, commit. `checked_at` is today (Asia/Almaty); the clock is read once. No event is
    emitted: nothing consumes a new place.
    """

    def __init__(
        self,
        places: PlaceRepository,
        admin_places: AdminPlaceRepository,
        catalogs: CatalogReader,
        activity: EventActivityReader,
        media: MediaReader,
        attachments: MediaAttachmentService,
        people: PersonReader,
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
        self._attachments = attachments
        self._people = people
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: UpsertPlaceCommand
    ) -> AdminPlaceDto:
        now = self._clock()
        today = local_today(now)
        place_id = uuid4()
        draft = place_draft(command, command.district_id)
        validate_kind_fields(draft)
        validate_hours(draft)
        validate_photos(draft)
        try:
            draft = await resolve_place_catalog_items(self._catalogs, draft)
            await self._admin_places.insert_place(
                place_id, draft, checked_at=today, staff_id=principal.user_id, now=now
            )
            await attach_place_photos(
                self._attachments,
                self._session,
                staff_id=principal.user_id,
                place_id=place_id,
                media_ids=[photo.media_id for photo in draft.photos],
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="places.place.create",
                module="places",
                object_type="place",
                object_id=place_id,
                details=_details(draft.kind, len(draft.photos)),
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
            today,
        )


def _details(kind: str, photos: int) -> dict[str, object]:
    return {"kind": kind, "photos": photos}
