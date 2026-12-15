from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.places.application.dto import AdminPlaceDto, UpsertPlaceCommand
from app.modules.places.application.mappers.place_draft_mapper import place_draft
from app.modules.places.application.operations.attach_place_photos_operation import (
    OWNER_MODULE,
    attach_place_photos,
)
from app.modules.places.application.operations.load_admin_place_operation import load_admin_place
from app.modules.places.application.operations.resolve_place_catalog_items_operation import (
    resolve_place_catalog_items,
)
from app.modules.places.domain.entities import PlaceDraft, PlacePhoto
from app.modules.places.domain.enums import PlaceState
from app.modules.places.domain.events import place_updated_event
from app.modules.places.domain.exceptions import (
    PlaceArchivedError,
    PlaceChangedError,
    PlaceNotFoundError,
)
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
    UnitOfWork,
)
from app.modules.places.domain.rules.checked_at import local_today, next_checked_at
from app.modules.places.domain.rules.place_changes import changed_fields, hours_changed
from app.modules.places.domain.rules.place_validation import (
    validate_hours,
    validate_kind_fields,
    validate_photos,
)


class UpdatePlaceUseCase:
    """`admin_places_update_place` (places.admin.yaml; BRQ-13 S6 steps 1-2, 4; BRQ-04 R14, A20;
    Decision D-13).

    Roles: super_admin, admin, moderator. Full replacement. Order: validate the body (kind
    fields, hours, photos), lock the place row (`PLACE_NOT_FOUND`, then `PLACE_ARCHIVED`, then
    `PLACE_CHANGED` when `expected_updated_at` differs from the stored `updated_at`, D-39), check
    the catalog ids against the locked row's transaction, write the place and its children,
    claim added photos and release removed ones (ascending ids), emit `places.place.updated`,
    audit last, commit. `checked_at` becomes today when hours, exceptions or access rules change
    or `confirm_checked` is set. A body that changes nothing and confirms nothing writes, emits
    and audits nothing; a confirmation alone writes `checked_at` and is audited without an event.
    The clock is read once.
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
        self._attachments = attachments
        self._people = people
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        principal: StaffPrincipal,
        place_id: UUID,
        command: UpsertPlaceCommand,
        expected_updated_at: datetime,
    ) -> AdminPlaceDto:
        now = self._clock()
        today = local_today(now)
        draft = place_draft(command, command.district_id)
        validate_kind_fields(draft)
        validate_hours(draft)
        validate_photos(draft)
        try:
            record = await self._admin_places.lock_place(place_id)
            if record is None:
                raise PlaceNotFoundError()
            if record.state == PlaceState.ARCHIVED:
                raise PlaceArchivedError()
            if record.updated_at != expected_updated_at:
                raise PlaceChangedError()
            draft = await resolve_place_catalog_items(self._catalogs, draft)
            photos = await self._places.list_photos(place_id)
            fields = changed_fields(
                record,
                await self._places.list_all_exceptions(place_id),
                photos,
                await self._places.list_category_ids(place_id),
                draft,
            )
            if not fields and not draft.confirm_checked:
                await self._unit_of_work.rollback()
            else:
                await self._write(
                    principal, place_id, record.checked_at, draft, photos, fields, now
                )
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

    async def _write(
        self,
        principal: StaffPrincipal,
        place_id: UUID,
        stored_checked_at: date | None,
        draft: PlaceDraft,
        old_photos: Sequence[PlacePhoto],
        fields: tuple[str, ...],
        now: datetime,
    ) -> None:
        changed_hours = hours_changed(fields)
        await self._admin_places.update_place(
            place_id,
            draft,
            checked_at=next_checked_at(
                stored_checked_at,
                local_today(now),
                hours_changed=changed_hours,
                confirm_checked=draft.confirm_checked,
            ),
            staff_id=principal.user_id,
            now=now,
        )
        old_ids = {photo.media_id for photo in old_photos}
        new_ids = {photo.media_id for photo in draft.photos}
        if new_ids - old_ids:
            await attach_place_photos(
                self._attachments,
                self._session,
                staff_id=principal.user_id,
                place_id=place_id,
                media_ids=sorted(new_ids - old_ids),
            )
        if old_ids - new_ids:
            await self._attachments.release(
                self._session, sorted(old_ids - new_ids), OWNER_MODULE, place_id
            )
        if fields:
            await self._outbox.emit(
                place_updated_event(place_id, fields, hours_changed=changed_hours, updated_at=now)
            )
        await audit_write(
            self._audit,
            self._session,
            principal,
            action="places.place.update",
            module="places",
            object_type="place",
            object_id=place_id,
            details={
                "changed_fields": list(fields),
                "hours_changed": changed_hours,
                "confirm_checked": draft.confirm_checked,
            },
        )
        await self._unit_of_work.commit()
