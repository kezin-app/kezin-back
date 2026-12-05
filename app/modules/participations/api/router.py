from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.core.authentication import CurrentUserIdDep, RestrictedSessionUserIdDep
from app.modules.participations.api.dependencies import (
    CancelJoinRequestUseCaseDep,
    GetMyParticipationUseCaseDep,
    JoinEventUseCaseDep,
    JoinWaitlistUseCaseDep,
    LeaveEventUseCaseDep,
    LeaveWaitlistUseCaseDep,
)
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


@router.post(
    "/events/{event_id}/participation/join",
    operation_id="participations_join_event",
    response_model=ParticipationMeResponse,
    summary="Join an event (Open) or send a join request (Approval)",
)
async def participations_join_event(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: JoinEventUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Open event with a free seat: `going` (the counter row is locked, BRQ-05 R2). Approval
    event, or Open event for a user under the reliability restriction: a `pending` request that
    takes no seat (R3, R15). Open event with no free seat: EVENT_FULL with
    details.offer=join_waitlist. Idempotent for an existing going or pending relation. Trace:
    BRQ-05 S1, S2 step 1, A2, A3, A4, R1, R2, R3, R14, R15, AC1-AC4; BRQ-02 S3 step 2, AC6;
    BRQ-07 R3, R11, AC5; BRQ-12 4.7."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.post(
    "/events/{event_id}/participation/cancel-request",
    operation_id="participations_cancel_join_request",
    response_model=ParticipationMeResponse,
    summary="Cancel my pending join request",
)
async def participations_cancel_join_request(
    event_id: EventIdPath,
    user_id: RestrictedSessionUserIdDep,
    use_case: CancelJoinRequestUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Moves the caller's pending join request to `cancelled`; allowed in a restricted session
    (Q-PARTICIPATIONS-11). Trace: BRQ-05 S2 step 3, R15, 4.6, AC15; BRQ-02 S8."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.post(
    "/events/{event_id}/participation/waitlist",
    operation_id="participations_join_waitlist",
    response_model=ParticipationMeResponse,
    summary="Join the Waitlist of a full Open event",
)
async def participations_join_waitlist(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: JoinWaitlistUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Creates a `waiting` entry ordered by request time and returns the position. Only for an
    Open event with no free seat and a user who could otherwise join instantly; an Approval event
    or a restricted user gets WAITLIST_REQUIRES_REQUEST (Q-PARTICIPATIONS-9). A private-link
    entry counts one link use (Q-INVITATIONS-1). Trace: BRQ-05 S3 step 1, R4, 4.6, 4.7; BRQ-07
    A4, A8, R11; BRQ-12 4.7."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.post(
    "/events/{event_id}/participation/waitlist/leave",
    operation_id="participations_leave_waitlist",
    response_model=ParticipationMeResponse,
    summary="Leave the Waitlist",
)
async def participations_leave_waitlist(
    event_id: EventIdPath,
    user_id: RestrictedSessionUserIdDep,
    use_case: LeaveWaitlistUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Moves the caller's waiting entry to `left`; positions behind it move up. Allowed in a
    restricted session (Q-PARTICIPATIONS-11). Trace: BRQ-05 4.6, 4.7."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.post(
    "/events/{event_id}/participation/leave",
    operation_id="participations_leave_event",
    response_model=ParticipationMeResponse,
    summary="Leave an event",
)
async def participations_leave_event(
    event_id: EventIdPath,
    user_id: RestrictedSessionUserIdDep,
    use_case: LeaveEventUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Moves the caller's going participation to `left`, frees the seat and requests the
    Waitlist promotion (<= 1 min, BRQ-05 R4). Leaving less than 2 h before start sets the private
    late withdrawal flag unless the date, time or place changed within the last 24 h (A8, R9).
    Not allowed after start (Q-PARTICIPATIONS-5). Allowed in a restricted session
    (Q-PARTICIPATIONS-11). Trace: BRQ-05 S5, A8, A11, R9, 4.6, 4.7, AC12; BRQ-02 A5; BRQ-08 A4."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))
