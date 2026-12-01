from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Header, Path, status

from app.common.localization.service import translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentUserIdDep
from app.modules.invitations.api.dependencies import (
    CreatePrivateLinkUseCaseDep,
    GetPrivateLinkUseCaseDep,
    RegeneratePrivateLinkUseCaseDep,
    RevokePrivateLinkUseCaseDep,
    UpdatePrivateLinkUseCaseDep,
)
from app.modules.invitations.api.schemas import (
    InvitationPrivateLinkCreateRequest,
    InvitationPrivateLinkResponse,
    InvitationPrivateLinkUpdateRequest,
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

# The `/v1/private-links`, `/v1/invitations` routes are added by stories 3-6.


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
