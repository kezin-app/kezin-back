from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query

from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.core.authentication import CurrentUserIdDep, RestrictedSessionUserIdDep
from app.modules.participations.api.dependencies import (
    ApproveJoinRequestUseCaseDep,
    CancelJoinRequestUseCaseDep,
    ConfirmAttendanceUseCaseDep,
    DeclineJoinRequestUseCaseDep,
    GetMyParticipationUseCaseDep,
    GetOrganizerStatsUseCaseDep,
    JoinEventUseCaseDep,
    JoinWaitlistUseCaseDep,
    LeaveEventUseCaseDep,
    LeaveWaitlistUseCaseDep,
    ListJoinRequestsUseCaseDep,
    ListMembersUseCaseDep,
    ListRosterUseCaseDep,
    ListWaitlistUseCaseDep,
    PromoteWaitlistEntryUseCaseDep,
    ReleaseUnconfirmedUseCaseDep,
)
from app.modules.participations.api.schemas import (
    ParticipationConfirmationStatus,
    ParticipationJoinRequestPageResponse,
    ParticipationMemberPageResponse,
    ParticipationMeResponse,
    ParticipationOrganizerStatsResponse,
    ParticipationPromotionResponse,
    ParticipationReleaseResponse,
    ParticipationRequestDecisionResponse,
    ParticipationRosterPageResponse,
    ParticipationWaitlistPageResponse,
)

# The `/v1/events/{event_id}/participation...` routes; the router is registered once in
# `app/main.py`.
router = APIRouter(tags=["participations"])

EventIdPath = Annotated[UUID, Path(description="Event id.")]
ParticipationIdPath = Annotated[
    UUID, Path(description="Id of the participation record that holds the join request.")
]
WaitlistEntryIdPath = Annotated[UUID, Path()]
PageNumberQuery = Annotated[int, Query(ge=1)]
LimitQuery = Annotated[int, Query(ge=1, le=100)]
SortingMethodQuery = Annotated[SortingMethod, Query()]
SortKeyQuery = Annotated[str, Query(min_length=1)]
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


# Organizer operations (BRQ-05 S2 step 2, S3, A5, R5). The lists default to the queue order:
# ascending by `requested_at` / `position`.


@router.get(
    "/events/{event_id}/participation/requests",
    operation_id="participations_list_join_requests",
    response_model=ParticipationJoinRequestPageResponse,
    summary="List pending join requests (organizer)",
)
async def participations_list_join_requests(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ListJoinRequestsUseCaseDep,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = SortingMethod.ASC,
    sort_key: SortKeyQuery = "requested_at",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationJoinRequestPageResponse:
    """Organizer only. Pending join requests in request order, display name and avatar only;
    never says whether a requester is under the reliability restriction (BRQ-02 R4). Allowed
    sort_key: requested_at. Trace: BRQ-05 S2 step 2, R3, R11, AC2; BRQ-02 R4."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    return ParticipationJoinRequestPageResponse.from_dto(
        await use_case.execute(user_id, event_id, params)
    )


@router.post(
    "/events/{event_id}/participation/requests/{participation_id}/approve",
    operation_id="participations_approve_join_request",
    response_model=ParticipationRequestDecisionResponse,
    summary="Approve a join request (organizer)",
)
async def participations_approve_join_request(
    event_id: EventIdPath,
    participation_id: ParticipationIdPath,
    user_id: CurrentUserIdDep,
    use_case: ApproveJoinRequestUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationRequestDecisionResponse:
    """Organizer only, before start. A free seat: `going`. No free seat: the request is
    approved and the user goes to the top of the Waitlist (A5, Q-PARTICIPATIONS-4). Approving a
    request caused by the reliability restriction is logged (R5). Trace: BRQ-05 S2 step 2, A5,
    R2, R5, R15, 4.6, 4.7; BRQ-10 N2."""
    return ParticipationRequestDecisionResponse.from_dto(
        await use_case.execute(user_id, event_id, participation_id)
    )


@router.post(
    "/events/{event_id}/participation/requests/{participation_id}/decline",
    operation_id="participations_decline_join_request",
    response_model=ParticipationRequestDecisionResponse,
    summary="Decline a join request (organizer)",
)
async def participations_decline_join_request(
    event_id: EventIdPath,
    participation_id: ParticipationIdPath,
    user_id: CurrentUserIdDep,
    use_case: DeclineJoinRequestUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationRequestDecisionResponse:
    """Organizer only. The request becomes `declined`; no reason text (D-15). Trace: BRQ-05 S2
    step 2, R15, 4.6, 4.7; BRQ-10 N2."""
    return ParticipationRequestDecisionResponse.from_dto(
        await use_case.execute(user_id, event_id, participation_id)
    )


@router.get(
    "/events/{event_id}/participation/waitlist",
    operation_id="participations_list_waitlist",
    response_model=ParticipationWaitlistPageResponse,
    summary="List the Waitlist (organizer)",
)
async def participations_list_waitlist(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ListWaitlistUseCaseDep,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = SortingMethod.ASC,
    sort_key: SortKeyQuery = "position",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationWaitlistPageResponse:
    """Organizer only. Waiting entries in promotion order (approved-while-full entries first,
    then request time) with their position; names and avatars only. Allowed sort_key: position.
    Trace: BRQ-05 S3, A5, R4, R5, R11."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    return ParticipationWaitlistPageResponse.from_dto(
        await use_case.execute(user_id, event_id, params)
    )


@router.post(
    "/events/{event_id}/participation/waitlist/{waitlist_entry_id}/promote",
    operation_id="participations_promote_waitlist_entry",
    response_model=ParticipationPromotionResponse,
    summary="Promote a specific waitlisted user (organizer)",
)
async def participations_promote_waitlist_entry(
    event_id: EventIdPath,
    waitlist_entry_id: WaitlistEntryIdPath,
    user_id: CurrentUserIdDep,
    use_case: PromoteWaitlistEntryUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationPromotionResponse:
    """Organizer only, before start. Promotes the chosen waiting entry out of order when a
    participant seat is free; never overbooks (R2). Out-of-order promotion is logged (R5).
    Trace: BRQ-05 R2, R5, 4.6; BRQ-10 N3."""
    return ParticipationPromotionResponse.from_dto(
        await use_case.execute(user_id, event_id, waitlist_entry_id)
    )


# Attendance Confirmation, the participant lists, the headcount and the release (BRQ-05 S4, S6,
# R7, R8, R11, R13).


@router.post(
    "/events/{event_id}/participation/confirm",
    operation_id="participations_confirm_attendance",
    response_model=ParticipationMeResponse,
    summary='Confirm attendance ("I\'m coming")',
)
async def participations_confirm_attendance(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ConfirmAttendanceUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMeResponse:
    """Stores the caller's Attendance Confirmation inside [start - 24 h, start) (BRQ-05 R7). A
    reset confirmation is confirmed again the same way; idempotent when already confirmed.
    Before the window: CONFIRMATION_WINDOW_NOT_OPEN with details.retry_at. Trace: BRQ-05 S4
    steps 1-2, A8, A9, R7, R13, 4.6, 4.7, AC9, AC10; BRQ-08 S2 step 1, AC5."""
    return ParticipationMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.get(
    "/events/{event_id}/participation/members",
    operation_id="participations_list_members",
    response_model=ParticipationMemberPageResponse,
    summary="List participants (members only)",
)
async def participations_list_members(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ListMembersUseCaseDep,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = SortingMethod.ASC,
    sort_key: SortKeyQuery = "joined_at",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationMemberPageResponse:
    """The Organizer (always the first item) and every going participant, display name and
    avatar only. Only for the Organizer and joined participants; others get
    PARTICIPANT_LIST_MEMBERS_ONLY, an event the caller may not see is EVENT_NOT_FOUND. Allowed
    sort_key: joined_at, display_name. Trace: BRQ-05 S6, A11, R11, R12, AC13."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    return ParticipationMemberPageResponse.from_dto(
        await use_case.execute(user_id, event_id, params)
    )


@router.get(
    "/events/{event_id}/participation/roster",
    operation_id="participations_list_roster",
    response_model=ParticipationRosterPageResponse,
    summary="List participants with confirmation state (organizer)",
)
async def participations_list_roster(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ListRosterUseCaseDep,
    confirmation_status: Annotated[ParticipationConfirmationStatus | None, Query()] = None,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = SortingMethod.ASC,
    sort_key: SortKeyQuery = "joined_at",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationRosterPageResponse:
    """Organizer only. Going participants with their confirmation state (none, confirmed,
    reset), optionally filtered by it. No reliability, no late withdrawal, no join time. Allowed
    sort_key: joined_at, display_name. Trace: BRQ-05 4.2, S4 step 2, R11."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    return ParticipationRosterPageResponse.from_dto(
        await use_case.execute(
            user_id,
            event_id,
            params,
            confirmation_status=None if confirmation_status is None else confirmation_status.value,
        )
    )


@router.get(
    "/events/{event_id}/participation/stats",
    operation_id="participations_get_organizer_stats",
    response_model=ParticipationOrganizerStatsResponse,
    summary="Get headcount and confirmation counts (organizer)",
)
async def participations_get_organizer_stats(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetOrganizerStatsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationOrganizerStatsResponse:
    """Organizer only. Capacity, participant seats, going, seats left, confirmed and unconfirmed
    counts, pending requests, Waitlist size, the confirmation window and the release moment
    (start - 2 h). Trace: BRQ-05 4.2, S4 steps 2-3, R6, R7, R8, AC9."""
    return ParticipationOrganizerStatsResponse.from_dto(await use_case.execute(user_id, event_id))


@router.post(
    "/events/{event_id}/participation/release-unconfirmed",
    operation_id="participations_release_unconfirmed",
    response_model=ParticipationReleaseResponse,
    summary="Release unconfirmed participants (organizer)",
)
async def participations_release_unconfirmed(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ReleaseUnconfirmedUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ParticipationReleaseResponse:
    """Organizer only, from start - 2 h until start. Going participants without a current
    confirmation become `left` with end reason released (not a late withdrawal); freed seats go
    to the Waitlist in order in the same transaction. Before start - 2 h:
    RELEASE_NOT_YET_ALLOWED with details.retry_at. Trace: BRQ-05 S4 step 3, R8, AC11."""
    return ParticipationReleaseResponse.from_dto(await use_case.execute(user_id, event_id))
