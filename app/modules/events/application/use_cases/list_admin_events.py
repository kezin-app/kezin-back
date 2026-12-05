from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.events.application.dto import AdminEventListItemDto, AdminEventPageDto
from app.modules.events.domain.entities import AdminEventSearch
from app.modules.events.domain.interfaces.repositories import EventRepository
from app.modules.events.domain.rules.admin_lookup import ADMIN_SORT_KEYS


class ListAdminEventsUseCase:
    """`admin_events_list_events` (events.admin.yaml; BRQ-13 S1, S3 steps 1-2, R3, A1; BRQ-04
    4.6): staff lookup over every event, Private ones included. User content is never
    translated; the category is named in the request language. Reads only.
    """

    def __init__(
        self,
        events: EventRepository,
        membership: EventMembershipReader,
        catalogs: CatalogReader,
        persons: PersonReader,
    ) -> None:
        self._events = events
        self._membership = membership
        self._catalogs = catalogs
        self._persons = persons

    async def execute(self, search: AdminEventSearch, page_number: int) -> AdminEventPageDto:
        if search.sort_key not in ADMIN_SORT_KEYS:
            raise InvalidSortKeyError(search.sort_key, list(ADMIN_SORT_KEYS))
        ids, total = await self._events.search_admin_event_ids(search)
        events = await self._events.get_events(ids)
        ordered = [events[event_id] for event_id in ids if event_id in events]
        counts = await self._membership.get_counts([event.id for event in ordered])
        categories = await self._catalogs.get_categories(
            list({event.category_id for event in ordered}), get_locale()
        )
        persons = await self._persons.get_person_refs({event.organizer_id for event in ordered})
        items: list[AdminEventListItemDto] = []
        for event in ordered:
            category = categories.get(event.category_id)
            organizer = persons.get(event.organizer_id)
            if category is None:
                raise InvalidDependencyStateError("catalogs")
            if organizer is None:
                raise InvalidDependencyStateError("users")
            event_counts = counts.get(event.id)
            items.append(
                AdminEventListItemDto(
                    event=event,
                    category=category,
                    organizer=organizer,
                    going_count=event_counts.going_count if event_counts else 0,
                )
            )
        return AdminEventPageDto(
            items=tuple(items), page_number=page_number, limit=search.limit, total_items=total
        )
