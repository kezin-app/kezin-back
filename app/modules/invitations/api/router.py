from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Path, Query, status

from app.common.localization.service import translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentUserIdDep
from app.core.security import guest_rate_limit
from app.modules.invitations.api.dependencies import (
    CandidateListDep,
    CreatePrivateLinkUseCaseDep,
    DeclineInvitationUseCaseDep,
    GetInvitationQuotaUseCaseDep,
    GetPrivateLinkUseCaseDep,
    GetSharePayloadUseCaseDep,
    ListReceivedInvitationsUseCaseDep,
    PreviewPrivateLinkUseCaseDep,
    ReceivedListDep,
    RedeemPrivateLinkUseCaseDep,
    RegeneratePrivateLinkUseCaseDep,
    RevokePrivateLinkUseCaseDep,
    SearchInvitationCandidatesUseCaseDep,
    SendInvitationsUseCaseDep,
    UpdatePrivateLinkUseCaseDep,
)
from app.modules.invitations.api.schemas import (
    InvitationCandidatePageResponse,
    InvitationPrivateLinkAccepted,
    InvitationPrivateLinkActivePreview,
    InvitationPrivateLinkCancelledPreview,
    InvitationPrivateLinkCreateRequest,
    InvitationPrivateLinkPreviewRequest,
    InvitationPrivateLinkPreviewResponse,
    InvitationPrivateLinkRedeemRequest,
    InvitationPrivateLinkRedeemResponse,
    InvitationPrivateLinkResponse,
    InvitationPrivateLinkUpdateRequest,
    InvitationQuotaResponse,
    InvitationReceivedPageResponse,
    InvitationSendRequest,
    InvitationSendResponse,
    InvitationSharePayloadResponse,
    preview_response,
    redeem_response,
)

router = APIRouter(tags=["invitations"])

# The request bodies of create and regenerate are optional: no body means no limits.
NO_LIMITS = InvitationPrivateLinkCreateRequest()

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
NO_SECURITY: dict[str, Any] = {"security": []}


@router.post(
    "/private-links/preview",
    operation_id="invitations_preview_private_link",
    response_model=InvitationPrivateLinkPreviewResponse,
    summary="Restricted view of a private link (guest)",
    openapi_extra=NO_SECURITY,
    dependencies=[Depends(guest_rate_limit())],
)
async def invitations_preview_private_link(
    body: InvitationPrivateLinkPreviewRequest,
    use_case: PreviewPrivateLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkActivePreview | InvitationPrivateLinkCancelledPreview:
    """Guest-callable; the token is in the body so it does not reach access logs. Never counts a
    use. A link that was active when its event was cancelled answers the cancelled variant.
    Errors: PRIVATE_LINK_INVALID (410), RATE_LIMITED (429).
    Trace: BRQ-07 S5 step 1, R3, R6, R11, A3, AC5, AC6, AC10, AC15; BRQ-12 S3 step 2, A9, A11."""
    return preview_response(await use_case.execute(body.token))


@router.post(
    "/private-links/redeem",
    operation_id="invitations_redeem_private_link",
    response_model=InvitationPrivateLinkRedeemResponse,
    summary="Open a private link while signed in (records the join right)",
)
async def invitations_redeem_private_link(
    body: InvitationPrivateLinkRedeemRequest,
    user_id: CurrentUserIdDep,
    use_case: RedeemPrivateLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkAccepted | InvitationPrivateLinkCancelledPreview:
    """One redemption per user and link; no use is counted (Q-INVITATIONS-1). An Organizer who
    blocked the caller gives EVENT_NOT_FOUND. Errors: PRIVATE_LINK_INVALID (410),
    EVENT_NOT_FOUND (404). Trace: BRQ-07 S3 step 3, S5 steps 1-2, R3, R11, A3, AC5, AC11."""
    return redeem_response(await use_case.execute(body.token, user_id))


@router.get(
    "/events/{event_id}/private-link",
    operation_id="invitations_get_private_link",
    response_model=InvitationPrivateLinkResponse,
    summary="Get the active private link of a Private Event (Organizer)",
)
async def invitations_get_private_link(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetPrivateLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkResponse:
    """The Organizer copies the link at any time; the token is derived, not stored.
    Errors: EVENT_NOT_FOUND, PRIVATE_LINK_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403),
    PRIVATE_LINK_PUBLIC_EVENT (409). Trace: BRQ-07 S3 step 1, R11, AC14."""
    return InvitationPrivateLinkResponse.from_dto(await use_case.execute(event_id, user_id))


@router.post(
    "/events/{event_id}/private-link",
    operation_id="invitations_create_private_link",
    response_model=InvitationPrivateLinkResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create the private link of a Private Event (Organizer)",
)
async def invitations_create_private_link(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: CreatePrivateLinkUseCaseDep,
    body: Annotated[InvitationPrivateLinkCreateRequest, Body()] = NO_LIMITS,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkResponse:
    """Errors: EVENT_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403), PRIVATE_LINK_PUBLIC_EVENT,
    PRIVATE_LINK_ALREADY_ACTIVE, EVENT_NOT_INVITABLE, EVENT_ALREADY_STARTED (409),
    PRIVATE_LINK_EXPIRY_INVALID (422). Trace: BRQ-07 S3 step 2, R3, R11, AC6, AC14, AC15."""
    return InvitationPrivateLinkResponse.from_dto(
        await use_case.execute(event_id, user_id, body.to_command())
    )


@router.patch(
    "/events/{event_id}/private-link",
    operation_id="invitations_update_private_link",
    response_model=InvitationPrivateLinkResponse,
    summary="Change the limits of the private link (Organizer)",
)
async def invitations_update_private_link(
    event_id: EventIdPath,
    body: InvitationPrivateLinkUpdateRequest,
    user_id: CurrentUserIdDep,
    use_case: UpdatePrivateLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkResponse:
    """Errors: EVENT_NOT_FOUND, PRIVATE_LINK_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403),
    PRIVATE_LINK_PUBLIC_EVENT (409), PRIVATE_LINK_EXPIRY_INVALID,
    PRIVATE_LINK_MAX_USES_BELOW_USES (422). Trace: BRQ-07 S3 step 2, R11, AC6, AC15."""
    return InvitationPrivateLinkResponse.from_dto(
        await use_case.execute(event_id, user_id, body.to_command())
    )


@router.post(
    "/events/{event_id}/private-link/revoke",
    operation_id="invitations_revoke_private_link",
    response_model=SuccessResponse,
    summary="Revoke the private link (Organizer)",
)
async def invitations_revoke_private_link(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: RevokePrivateLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """Errors: EVENT_NOT_FOUND, PRIVATE_LINK_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403),
    PRIVATE_LINK_PUBLIC_EVENT (409). Trace: BRQ-07 S3 step 4, AC6, AC14."""
    await use_case.execute(event_id, user_id)
    return SuccessResponse(message=translate("private_link_revoked"))


@router.post(
    "/events/{event_id}/private-link/regenerate",
    operation_id="invitations_regenerate_private_link",
    response_model=InvitationPrivateLinkResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Replace the private link with a new one (Organizer)",
)
async def invitations_regenerate_private_link(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: RegeneratePrivateLinkUseCaseDep,
    body: Annotated[InvitationPrivateLinkCreateRequest, Body()] = NO_LIMITS,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationPrivateLinkResponse:
    """The old token stops working; the new link takes the limits of the body and starts at zero
    uses. Errors: EVENT_NOT_FOUND, PRIVATE_LINK_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403),
    PRIVATE_LINK_PUBLIC_EVENT, EVENT_NOT_INVITABLE, EVENT_ALREADY_STARTED (409),
    PRIVATE_LINK_EXPIRY_INVALID (422). Trace: BRQ-07 S3 step 4, AC6, AC14, AC15."""
    return InvitationPrivateLinkResponse.from_dto(
        await use_case.execute(event_id, user_id, body.to_command())
    )


@router.get(
    "/invitations/share-payload",
    operation_id="invitations_get_share_payload",
    response_model=InvitationSharePayloadResponse,
    summary="Share sheet payload of an event",
)
async def invitations_get_share_payload(
    event_id: Annotated[UUID, Query(description="The event to invite to.")],
    user_id: CurrentUserIdDep,
    use_case: GetSharePayloadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationSharePayloadResponse:
    """Public link with address for a Public Event; the current private link and never the Event
    Location or Meeting Point for a Private Event. Text and subject in the request language.
    Errors: EVENT_NOT_FOUND (404). Trace: BRQ-07 S1, S2, A1, A2, R1, R2, R4, AC1, AC2."""
    return InvitationSharePayloadResponse.from_dto(await use_case.execute(event_id, user_id))


@router.get(
    "/invitations/candidates",
    operation_id="invitations_search_candidates",
    response_model=InvitationCandidatePageResponse,
    summary="Find people to invite by display name",
)
async def invitations_search_candidates(
    event_id: Annotated[UUID, Query(description="The event to invite to.")],
    query: Annotated[
        str, Query(min_length=2, max_length=40, description="Display name fragment (BRQ-07 R8).")
    ],
    request: CandidateListDep,
    user_id: CurrentUserIdDep,
    use_case: SearchInvitationCandidatesUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationCandidatePageResponse:
    """Display name only. Sort key `display_name` (best match first); any other is
    INVALID_SORT_KEY. Errors: EVENT_NOT_FOUND (404), INVALID_SORT_KEY (422).
    Trace: BRQ-07 S4 step 1, R1, R8, AC16."""
    return InvitationCandidatePageResponse.from_dto(
        await use_case.execute(event_id, user_id, query, request)
    )


@router.post(
    "/invitations",
    operation_id="invitations_send_invitations",
    response_model=InvitationSendResponse,
    summary="Send in-app invitations",
)
async def invitations_send_invitations(
    body: InvitationSendRequest,
    user_id: CurrentUserIdDep,
    use_case: SendInvitationsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationSendResponse:
    """30 per Asia/Almaty day; a batch over the remaining quota is refused whole. The response
    never carries per-recipient outcomes. Errors: EVENT_NOT_FOUND (404),
    INVITATION_COOLDOWN_ACTIVE (403, `blocked_until`), EVENT_NOT_INVITABLE,
    EVENT_ALREADY_STARTED (409), INVITATION_DAILY_LIMIT_REACHED (429, `retry_at`).
    Trace: BRQ-07 S4 step 1, R1, R5, R8, A5, A6, A7, AC7, AC8, AC9."""
    return InvitationSendResponse.from_dto(
        await use_case.execute(user_id, body.event_id, body.recipient_user_ids)
    )


@router.get(
    "/invitations/quota",
    operation_id="invitations_get_quota",
    response_model=InvitationQuotaResponse,
    summary="Invitation quota and own cooldown",
)
async def invitations_get_quota(
    user_id: CurrentUserIdDep,
    use_case: GetInvitationQuotaUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationQuotaResponse:
    """Trace: BRQ-07 R5, A6, AC8."""
    return InvitationQuotaResponse.from_dto(await use_case.execute(user_id))


@router.get(
    "/invitations/received",
    operation_id="invitations_list_received",
    response_model=InvitationReceivedPageResponse,
    summary="Active invitations received by the caller",
)
async def invitations_list_received(
    request: ReceivedListDep,
    user_id: CurrentUserIdDep,
    use_case: ListReceivedInvitationsUseCaseDep,
    event_id: Annotated[UUID | None, Query()] = None,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> InvitationReceivedPageResponse:
    """Status sent, delivered, event not started. Sort key `created_at`; any other is
    INVALID_SORT_KEY (422). Trace: BRQ-07 S4 step 2, R9, 4.6."""
    return InvitationReceivedPageResponse.from_dto(
        await use_case.execute(user_id, event_id, request)
    )


@router.post(
    "/invitations/{invitation_id}/decline",
    operation_id="invitations_decline_invitation",
    response_model=SuccessResponse,
    summary="Decline an invitation silently",
)
async def invitations_decline_invitation(
    invitation_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: DeclineInvitationUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """The sender is never told. Errors: INVITATION_NOT_FOUND (404), INVITATION_NOT_ACTIVE (409).
    Trace: BRQ-07 S4 step 3, R9, AC13."""
    await use_case.execute(user_id, invitation_id)
    return SuccessResponse(message=translate("invitation_declined"))
