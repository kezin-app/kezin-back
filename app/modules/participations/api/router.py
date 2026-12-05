from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.core.authentication import CurrentUserIdDep
from app.modules.participations.api.dependencies import GetMyParticipationUseCaseDep
from app.modules.participations.api.schemas import ParticipationMeResponse

# The `/v1/events/{event_id}/participation...` routes; the router is registered once in
# `app/main.py`.
router = APIRouter(tags=["participations"])

EventIdPath = Annotated[UUID, Path(description="Event id.")]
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


@router.get(
    "/events/{event_id}/participation",
    operation_id="participations_get_my_participation",
    response_model=ParticipationMeResponse,
    summary="Get my participation state for an event",
)
async def participations_get_my_participation(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetMyParticipationUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """The caller's own relation to the event, the effective join mode with the reliability
    restriction notice, the Attendance Confirmation window and whether leaving now is a late
    withdrawal. An event the caller may not see, or whose Organizer blocked the caller, is
    EVENT_NOT_FOUND (404). Trace: BRQ-05 S1, S2 step 1, S3 step 1, S4, A3, A4, A9, R7, R9, R15,
    4.6; BRQ-02 S3 step 3, R5."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))
