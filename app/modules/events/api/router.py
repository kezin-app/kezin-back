from typing import Annotated, Literal

from fastapi import APIRouter, Header, status

from app.common.localization.service import get_locale
from app.core.authentication import CurrentUserIdDep
from app.modules.events.api.dependencies import CreateEventUseCaseDep
from app.modules.events.api.schemas import EventCreateRequest, EventPublishResponse

# The `/v1/events` and `/v1/feed` routes are added by stories 4-11 and `/v1/admin/events` by
# story 16. The router is registered once in `app/main.py` with the module skeleton (story 2).
router = APIRouter(tags=["events"])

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
    EVENT_COST_DETAILS_REQUIRED, EVENT_PHOTO_ALT_TEXT_REQUIRED, EVENT_PHOTO_INVALID,
    EVENT_CONTENT_PROHIBITED, VALIDATION_FAILED (422), DEPENDENCY_UNAVAILABLE (503).
    Trace: BRQ-04 S1, S4.1, S5.1-S5.4, S7.4, S7.5, R1-R7, R10, R11, R13, A2-A5, A12, A14, A17,
    A19, A21, A23, A24, AC1-AC4, AC9-AC11, AC15-AC17; BRQ-14 S3.2, A5, AC9."""
    result = await use_case.execute(user_id, body.to_command(), get_locale())
    return EventPublishResponse.from_dto(result)
