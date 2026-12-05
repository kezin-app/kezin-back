from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.event_facts import EventFacts, EventReader, EventRefValue
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.participations.application.dto import (
    AdminParticipationItemDto,
    AdminParticipationPageDto,
    ListAdminParticipationsQuery,
)
from app.modules.participations.domain.entities import ADMIN_PARTICIPATION_SORT_KEYS
from app.modules.participations.domain.interfaces.repositories import (
    AdminParticipationRepository,
)


def _event_ref(event: EventFacts) -> EventRefValue:
    return EventRefValue(
        event_id=event.event_id,
        title=event.title,
        type=event.type,
        state=event.state,
        start_at=event.start_at,
        end_at=event.end_at,
    )


class ListAdminParticipationsUseCase:
    """`admin_participations_list_participations` (participations.admin.yaml; BRQ-13 S3 step 2,
    R6, R7; BRQ-05 4.7).

    Roles: super_admin, admin, moderator, support (read-only). The participations, join requests
    and Waitlist entries of one user with the staff-only flags `late_withdrawal` and
    `via_reliability_restriction`. Sort keys `created_at` (default) and `event_start_at`, else
    `INVALID_SORT_KEY`. The `profile_view` access entry is committed before the read (DEC-C12),
    so a refused entry stops the read. An unknown user is an empty page.
    """

    def __init__(
        self,
        participations: AdminParticipationRepository,
        events: EventReader,
        audit: AdminAuditContext,
    ) -> None:
        self._participations = participations
        self._events = events
        self._audit = audit

    async def execute(
        self, principal: StaffPrincipal, query: ListAdminParticipationsQuery
    ) -> AdminParticipationPageDto:
        request = query.request
        if request.sort_key not in ADMIN_PARTICIPATION_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(ADMIN_PARTICIPATION_SORT_KEYS))
        await audit_access(
            self._audit,
            principal,
            access_kind="profile_view",
            object_type="user",
            object_id=query.user_id,
            reason=None,
            details={"section": "participations"},
        )
        rows, total = await self._participations.list_user_page(
            query.user_id,
            query.kind,
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        events = await self._events.get_events(list({row.event_id for row in rows}))
        items = []
        for row in rows:
            event = events.get(row.event_id)
            if event is None:
                raise InvalidDependencyStateError("events")
            items.append(AdminParticipationItemDto(row=row, event=_event_ref(event)))
        return AdminParticipationPageDto(
            items=tuple(items),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
