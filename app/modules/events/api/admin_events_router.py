from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import CurrentStaffDep
from app.modules.events.api.dependencies import GetAdminEventUseCaseDep, ListAdminEventsUseCaseDep
from app.modules.events.api.schemas import AdminEventPageResponse, AdminEventResponse
from app.modules.events.domain.entities import AdminEventSearch
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.domain.rules.admin_lookup import ADMIN_DEFAULT_SORT_KEY

router = APIRouter(prefix="/admin/events", tags=["admin_events"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


def _event_id(text: str) -> UUID | None:
    """`q` is an event id when it parses as a UUID, otherwise a title fragment."""
    try:
        return UUID(text)
    except ValueError:
        return None


@router.get(
    "",
    operation_id="admin_events_list_events",
    response_model=AdminEventPageResponse,
    summary="Search events by id, title, Organizer or state.",
)
async def admin_events_list_events(
    staff: CurrentStaffDep,
    use_case: ListAdminEventsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging(ADMIN_DEFAULT_SORT_KEY))],
    q: Annotated[
        str | None,
        Query(min_length=1, max_length=80, description="Event id (exact) or title (trigram)."),
    ] = None,
    organizer_id: UUID | None = None,
    state: Annotated[list[EventState] | None, Query()] = None,
    type: EventType | None = None,
    post_review_flagged: bool | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminEventPageResponse:
    """Staff lookup over every event, Private ones included; no user content is translated.
    Sort keys: `start_at` (default), `created_at`, `review_due_at`. Roles: super_admin, admin,
    moderator, support (read-only). Errors: INVALID_SORT_KEY (422), FORBIDDEN (403).
    Trace: BRQ-13 S3 steps 1-2, S1, R3, A1; BRQ-04 4.6."""
    event_id = None if q is None else _event_id(q)
    page = await use_case.execute(
        AdminEventSearch(
            event_id=event_id,
            title_text=q if q is not None and event_id is None else None,
            organizer_id=organizer_id,
            states=tuple(state or ()),
            type=type,
            post_review_flagged=post_review_flagged,
            start_from=start_from,
            start_to=start_to,
            sort_key=params.sort_key,
            descending=params.sorting_method is SortingMethod.DESC,
            offset=(params.page_number - 1) * params.limit,
            limit=params.limit,
        ),
        params.page_number,
    )
    return AdminEventPageResponse.from_dto(page)


@router.get(
    "/{event_id}",
    operation_id="admin_events_get_event",
    response_model=AdminEventResponse,
    summary="The staff event card with history and review fields.",
)
async def admin_events_get_event(
    event_id: UUID,
    staff: CurrentStaffDep,
    use_case: GetAdminEventUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminEventResponse:
    """Every field of the event for staff, hidden photos (signed URLs) and the history included.
    Access-logged (`event_view`). Roles: super_admin, admin, moderator, support (read-only).
    Errors: EVENT_NOT_FOUND (404), FORBIDDEN (403). Trace: BRQ-13 S1 step 3, S7 step 1, R3, R4,
    A1, R7; BRQ-04 S4, 4.6; BRQ-06 4.6."""
    return AdminEventResponse.from_dto(await use_case.execute(staff, event_id))
