from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path, Response, status

from app.common.localization.service import get_locale, translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentUserIdDep, OptionalPrincipalDep
from app.modules.events.api.dependencies import (
    CancelEventUseCaseDep,
    CountFeedUseCaseDep,
    CreateEventUseCaseDep,
    DeleteEventUseCaseDep,
    FeedCountQueryDep,
    FeedQueryDep,
    GetEventUseCaseDep,
    GuestRateLimitDep,
    ListFeedUseCaseDep,
    ListPlaceEventsUseCaseDep,
    ListSavedEventsUseCaseDep,
    PlaceEventsQueryDep,
    PublishEventUseCaseDep,
    SavedListQueryDep,
    SaveEventUseCaseDep,
    SearchEventsUseCaseDep,
    SearchQueryDep,
    UnsaveEventUseCaseDep,
    UpdateEventUseCaseDep,
)
from app.modules.events.api.schemas import (
    EventCancelRequest,
    EventCancelResponse,
    EventCreateRequest,
    EventDetailResponse,
    EventFeedCountResponse,
    EventFeedResponse,
    EventPublishResponse,
    EventSaveResponse,
    EventUpdateRequest,
    EventUpdateResponse,
    EventViewerCardPageResponse,
    build_event_detail,
    build_event_feed,
    build_viewer_card_page,
)
from app.modules.events.domain.enums import CancelReasonCode, EventAudience

# The `/v1/events` routes are added by stories 4-11 and `/v1/admin/events` by story 16. The
# router is registered once in `app/main.py` with the module skeleton (story 2).
router = APIRouter(tags=["events"])

# Guest-callable with an optional token (`security: [{}, UserBearer]`): the optional principal
# reads the header itself, so the OpenAPI document declares the contract's two alternatives.
OPTIONAL_BEARER: dict[str, Any] = {"security": [{}, {"UserBearer": []}]}

GUEST_CACHE_CONTROL = "public, max-age=300"
SIGNED_IN_CACHE_CONTROL = "private, no-store"

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]
ClientInstanceHeader = Annotated[
    str | None,
    Header(
        alias="X-Client-Instance",
        min_length=16,
        max_length=64,
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests; "
            "never stored with any user data or analytics."
        ),
    ),
]


@router.get(
    "/events/{event_id}",
    operation_id="events_get_event",
    response_model=EventDetailResponse,
    summary="Get an event page",
    openapi_extra=OPTIONAL_BEARER,
    dependencies=[GuestRateLimitDep],
)
async def events_get_event(
    event_id: Annotated[
        UUID, Path(description="Event id (also the public link id, `/{lang}/e/{eventId}`).")
    ],
    use_case: GetEventUseCaseDep,
    principal: OptionalPrincipalDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
) -> EventDetailResponse:
    """One audience-specific view of an event; whatever hides it answers EVENT_NOT_FOUND."""
    page = await use_case.execute(event_id, principal.user_id if principal else None)
    if page.audience is EventAudience.GUEST:
        response.headers["Cache-Control"] = GUEST_CACHE_CONTROL
        response.headers["Vary"] = "Accept-Language"
    else:
        response.headers["Cache-Control"] = SIGNED_IN_CACHE_CONTROL
    return build_event_detail(page)


def _set_feed_cache_headers(response: Response, *, is_signed_in: bool) -> None:
    if is_signed_in:
        response.headers["Cache-Control"] = SIGNED_IN_CACHE_CONTROL
    else:
        response.headers["Cache-Control"] = GUEST_CACHE_CONTROL
        response.headers["Vary"] = "Accept-Language"


@router.get(
    "/feed",
    operation_id="events_list_feed",
    response_model=EventFeedResponse,
    summary="Get the feed",
    openapi_extra=OPTIONAL_BEARER,
    dependencies=[GuestRateLimitDep],
)
async def events_list_feed(
    use_case: ListFeedUseCaseDep,
    query: FeedQueryDep,
    principal: OptionalPrincipalDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
) -> EventFeedResponse:
    """Public events of the city in time-group order; guests get cards, users get viewer cards."""
    page = await use_case.execute(query, principal.user_id if principal else None)
    _set_feed_cache_headers(response, is_signed_in=page.is_signed_in)
    return build_event_feed(page)


@router.get(
    "/feed/count",
    operation_id="events_count_feed",
    response_model=EventFeedCountResponse,
    summary="Count feed matches",
    openapi_extra=OPTIONAL_BEARER,
    dependencies=[GuestRateLimitDep],
)
async def events_count_feed(
    use_case: CountFeedUseCaseDep,
    query: FeedCountQueryDep,
    principal: OptionalPrincipalDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
) -> EventFeedCountResponse:
    """The number of events the feed would list for the same filters."""
    count = await use_case.execute(query, principal.user_id if principal else None)
    _set_feed_cache_headers(response, is_signed_in=principal is not None)
    return EventFeedCountResponse(count=count)


@router.get(
    "/feed/search",
    operation_id="events_search_events",
    response_model=EventFeedResponse,
    summary="Search events",
    openapi_extra=OPTIONAL_BEARER,
    dependencies=[GuestRateLimitDep],
)
async def events_search_events(
    use_case: SearchEventsUseCaseDep,
    query: SearchQueryDep,
    principal: OptionalPrincipalDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
) -> EventFeedResponse:
    """Search of Public events in the city with the feed's filters and blocks."""
    page = await use_case.execute(query, principal.user_id if principal else None)
    _set_feed_cache_headers(response, is_signed_in=page.is_signed_in)
    return build_event_feed(page)


@router.post(
    "/events",
    operation_id="events_create_event",
    response_model=EventPublishResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and publish an event",
)
async def events_create_event(
    body: EventCreateRequest,
    user_id: CurrentUserIdDep,
    use_case: CreateEventUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> EventPublishResponse:
    """Publishes the device Draft: eligibility, validation, screening and review routing, then
    the event is published or sent to review. A repeated `client_draft_id` returns the existing
    event. Errors: PHONE_VERIFICATION_REQUIRED, ORGANIZER_ACKNOWLEDGMENT_REQUIRED,
    ORGANIZING_RESTRICTED, ACCOUNT_SUSPENDED (403), EVENT_END_BEFORE_START, EVENT_START_IN_PAST,
    EVENT_LOCATION_INVALID, EVENT_PLACE_NOT_FOUND, EVENT_CATEGORY_INVALID, EVENT_CITY_INVALID,
    EVENT_RESTRICTION_INVALID, EVENT_RESTRICTION_JUSTIFICATION_REQUIRED,
    EVENT_COST_DETAILS_REQUIRED, EVENT_PHOTO_INVALID, EVENT_CONTENT_PROHIBITED,
    VALIDATION_FAILED (422), DEPENDENCY_UNAVAILABLE (503).
    Trace: BRQ-04 S1, S4.1, S5.1-S5.4, S7.4, S7.5, R1-R7, R10, R11, R13, A2-A5, A12, A14, A17,
    A19, A21, A23, A24, AC1-AC4, AC9-AC11, AC15-AC17; BRQ-14 S3.2, A5, AC9."""
    result = await use_case.execute(user_id, body.to_command(), get_locale())
    return EventPublishResponse.from_dto(result)


@router.post(
    "/events/{event_id}/publish",
    operation_id="events_publish_event",
    response_model=EventPublishResponse,
    summary="Publish a returned draft again",
)
async def events_publish_event(
    event_id: UUID,
    user_id: CurrentUserIdDep,
    use_case: PublishEventUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventPublishResponse:
    """Resubmits a draft a moderator returned: the same checks, screening and routing as create.
    An ever-published draft is a resume, refused after the start. Errors: EVENT_NOT_FOUND (404),
    EVENT_ACTION_FORBIDDEN (403), EVENT_NOT_PUBLISHABLE (409), EVENT_ALREADY_STARTED (409),
    PHONE_VERIFICATION_REQUIRED, ORGANIZER_ACKNOWLEDGMENT_REQUIRED, ORGANIZING_RESTRICTED (403),
    EVENT_START_IN_PAST, EVENT_CONTENT_PROHIBITED (422),
    DEPENDENCY_UNAVAILABLE (503). Trace: BRQ-04 S1.4, S1.5, S4.2, S5, A11, R1, R10, AC9."""
    result = await use_case.execute(user_id, event_id, get_locale())
    return EventPublishResponse.from_dto(result)


@router.delete(
    "/events/{event_id}",
    operation_id="events_delete_event",
    response_model=SuccessResponse,
    summary="Delete a returned draft that was never published",
)
async def events_delete_event(
    event_id: UUID,
    user_id: CurrentUserIdDep,
    use_case: DeleteEventUseCaseDep,
) -> SuccessResponse:
    """Soft-deletes a draft that was declined at its first review. Errors: EVENT_NOT_FOUND (404),
    EVENT_ACTION_FORBIDDEN (403), EVENT_NOT_DELETABLE (409), EVENT_DELETE_NOT_ALLOWED (409).
    Trace: BRQ-04 4.6 (Draft to Deleted), R12."""
    await use_case.execute(user_id, event_id)
    return SuccessResponse(message=translate("event_deleted"))


@router.put(
    "/events/{event_id}/saved",
    operation_id="events_save_event",
    response_model=EventSaveResponse,
    summary="Save an event",
)
async def events_save_event(
    event_id: Annotated[
        UUID, Path(description="Event id (also the public link id, `/{lang}/e/{eventId}`).")
    ],
    use_case: SaveEventUseCaseDep,
    user_id: CurrentUserIdDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventSaveResponse:
    """Idempotent; only an event the user may open."""
    await use_case.execute(event_id, user_id)
    return EventSaveResponse(event_id=event_id, is_saved=True)


@router.delete(
    "/events/{event_id}/saved",
    operation_id="events_unsave_event",
    response_model=EventSaveResponse,
    summary="Remove an event from saved",
)
async def events_unsave_event(
    event_id: Annotated[
        UUID, Path(description="Event id (also the public link id, `/{lang}/e/{eventId}`).")
    ],
    use_case: UnsaveEventUseCaseDep,
    user_id: CurrentUserIdDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventSaveResponse:
    """Idempotent; works for cancelled or no longer visible events too."""
    await use_case.execute(event_id, user_id)
    return EventSaveResponse(event_id=event_id, is_saved=False)


@router.get(
    "/feed/saved",
    operation_id="events_list_saved_events",
    response_model=EventViewerCardPageResponse,
    summary="List saved events",
)
async def events_list_saved_events(
    use_case: ListSavedEventsUseCaseDep,
    query: SavedListQueryDep,
    user_id: CurrentUserIdDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventViewerCardPageResponse:
    """The user's saved events that are still visible to them."""
    page = await use_case.execute(query, user_id)
    response.headers["Cache-Control"] = SIGNED_IN_CACHE_CONTROL
    return build_viewer_card_page(page)


@router.get(
    "/feed/places/{place_id}",
    operation_id="events_list_place_events",
    response_model=EventViewerCardPageResponse,
    summary="List upcoming events at a place",
)
async def events_list_place_events(
    use_case: ListPlaceEventsUseCaseDep,
    query: PlaceEventsQueryDep,
    user_id: CurrentUserIdDep,
    response: Response,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventViewerCardPageResponse:
    """The published Public Events at the place that have not started, nearest start first."""
    page = await use_case.execute(query, user_id)
    response.headers["Cache-Control"] = SIGNED_IN_CACHE_CONTROL
    return build_viewer_card_page(page)


@router.patch(
    "/events/{event_id}",
    operation_id="events_update_event",
    response_model=EventUpdateResponse,
    summary="Edit an event",
)
async def events_update_event(
    event_id: UUID,
    body: EventUpdateRequest,
    user_id: CurrentUserIdDep,
    use_case: UpdateEventUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventUpdateResponse:
    """Edits the sent fields of an event before its start. Capacity cannot go below the joined
    count and a restriction cannot be added or tightened once someone joined; changed text is
    re-screened (a clear match refuses, a new match hides a published event). Errors:
    EVENT_NOT_FOUND (404), EVENT_ACTION_FORBIDDEN (403), EVENT_NOT_EDITABLE,
    EVENT_ALREADY_STARTED, EVENT_CAPACITY_BELOW_PARTICIPANTS, EVENT_RESTRICTION_AFTER_JOIN (409),
    the create validation errors (422), RATE_LIMITED (429), DEPENDENCY_UNAVAILABLE (503).
    Trace: BRQ-04 S2, S5.1, R2-R8, A8, A9, A16, A19, AC5, AC6; BRQ-05 A8, R6; BRQ-14 S3.2."""
    result = await use_case.execute(user_id, event_id, body.to_command(), get_locale())
    return EventUpdateResponse.from_dto(result)


@router.post(
    "/events/{event_id}/cancel",
    operation_id="events_cancel_event",
    response_model=EventCancelResponse,
    summary="Cancel an event",
)
async def events_cancel_event(
    event_id: UUID,
    body: EventCancelRequest,
    user_id: CurrentUserIdDep,
    use_case: CancelEventUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> EventCancelResponse:
    """Cancels an event from review, published, or an ever-published draft, before its end. A
    reason is mandatory (`other` needs text). Joining closes in the same transaction and joined and
    waitlisted users are in the event. Errors: EVENT_NOT_FOUND (404), EVENT_ACTION_FORBIDDEN
    (403), EVENT_NOT_CANCELLABLE (409), EVENT_CANCEL_REASON_REQUIRED, VALIDATION_FAILED (422).
    Trace: BRQ-04 S3, S8, R9, R15, A6, A10, AC7, AC8; BRQ-05 A7, A10; BRQ-12 A2."""
    result = await use_case.execute(
        user_id,
        event_id,
        CancelReasonCode(body.reason_code.value),
        body.reason_text,
        get_locale(),
    )
    return EventCancelResponse.from_dto(result)
