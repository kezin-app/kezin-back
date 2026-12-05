from collections.abc import Mapping
from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.attendance_records import AttendanceRecordReader, RecordingStatus
from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.localization.service import get_locale
from app.modules.events.application.dto import AdminEventCardDto, AdminEventCountsDto
from app.modules.events.domain.exceptions import EventNotFoundError
from app.modules.events.domain.interfaces.repositories import EventRepository


class GetAdminEventUseCase:
    """`admin_events_get_event` (events.admin.yaml; BRQ-13 S1 step 3, S7 step 1, R3, R4, R7, A1;
    BRQ-04 S4, 4.6; BRQ-06 4.6): the staff event card with the Private address, the counts, the
    review routing, the reasons, the cancellation, the recording status, hidden photos (signed
    URLs) and the history. The `event_view` access entry is written first, in its own committed
    unit of work (DEC-C12), so it exists even when the read then fails. Reads only.
    """

    def __init__(
        self,
        events: EventRepository,
        membership: EventMembershipReader,
        catalogs: CatalogReader,
        media: MediaReader,
        persons: PersonReader,
        recordings: AttendanceRecordReader,
        audit: AdminAuditContext,
    ) -> None:
        self._events = events
        self._membership = membership
        self._catalogs = catalogs
        self._media = media
        self._persons = persons
        self._recordings = recordings
        self._audit = audit

    async def execute(self, principal: StaffPrincipal, event_id: UUID) -> AdminEventCardDto:
        await audit_access(
            self._audit,
            principal,
            access_kind="event_view",
            object_type="event",
            object_id=event_id,
            reason=None,
        )
        event = await self._events.get_event(event_id)
        if event is None:
            raise EventNotFoundError()
        language = get_locale()
        photos = await self._events.list_photos(event.id)
        images = await self._media.get_restricted_images([photo.media_id for photo in photos])
        counts = (await self._membership.get_counts([event.id])).get(event.id)
        person = (await self._persons.get_person_refs([event.organizer_id])).get(event.organizer_id)
        if person is None:
            raise InvalidDependencyStateError("users")
        district = None
        if event.district_id is not None:
            district = _item(
                await self._catalogs.get_districts([event.district_id], language), event.district_id
            )
        statuses = await self._recordings.get_recording_statuses([event.id])
        return AdminEventCardDto(
            event=event,
            category=_item(
                await self._catalogs.get_categories([event.category_id], language),
                event.category_id,
            ),
            city=_item(await self._catalogs.get_cities([event.city_id], language), event.city_id),
            district=district,
            photos=tuple(images[photo.media_id] for photo in photos if photo.media_id in images),
            organizer=person,
            counts=AdminEventCountsDto(
                going_count=counts.going_count if counts else 0,
                confirmed_count=counts.confirmed_count if counts else 0,
                waitlist_count=counts.waitlist_count if counts else 0,
                pending_count=counts.pending_count if counts else 0,
            ),
            # reports has no port for the open event_review case yet (deferred-work).
            review_case_id=None,
            recording_status=statuses.get(event.id, RecordingStatus.PENDING),
            transitions=tuple(await self._events.list_transitions(event.id)),
            changes=tuple(await self._events.list_changes(event.id)),
        )


def _item(items: Mapping[UUID, CatalogItemValue], item_id: UUID) -> CatalogItemValue:
    item = items.get(item_id)
    if item is None:
        raise InvalidDependencyStateError("catalogs")
    return item
