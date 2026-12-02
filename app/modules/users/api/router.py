from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response, status
from pydantic import BeforeValidator, StringConstraints

from app.common.localization.service import get_locale
from app.core.authentication import CurrentUserIdDep, RestrictedSessionUserIdDep
from app.core.security import guest_rate_limit
from app.modules.users.api.dependencies import (
    AcceptRiskAcknowledgmentUseCaseDep,
    GetConsentsUseCaseDep,
    GetCurrentUserUseCaseDep,
    GetDataExportDownloadUseCaseDep,
    GetDataExportUseCaseDep,
    GetOwnProfileUseCaseDep,
    GetPublicProfileUseCaseDep,
    GetSettingsUseCaseDep,
    PreviewAccountDeletionUseCaseDep,
    RecordConsentUseCaseDep,
    RegisterUserUseCaseDep,
    RemoveAvatarUseCaseDep,
    RemoveCoverUseCaseDep,
    RequestAccountDeletionUseCaseDep,
    RequestDataExportUseCaseDep,
    SetAvatarUseCaseDep,
    SetCommercialStatusUseCaseDep,
    SetCoverUseCaseDep,
    UpdateOwnProfileUseCaseDep,
    UpdateSettingsUseCaseDep,
)
from app.modules.users.api.schemas import (
    UserAccountResponse,
    UserAcknowledgmentRequest,
    UserAcknowledgmentResponse,
    UserCommercialRequest,
    UserConsentRequest,
    UserConsentsResponse,
    UserDataExportDownloadResponse,
    UserDataExportResponse,
    UserDeletionPreviewResponse,
    UserDeletionRequest,
    UserDeletionResponse,
    UserOwnProfileResponse,
    UserPhotoRequest,
    UserProfileUpdateRequest,
    UserPublicProfileResponse,
    UserRegistrationRequest,
    UserRegistrationResponse,
    UserSettingsResponse,
    UserSettingsUpdateRequest,
)

router = APIRouter(prefix="/users", tags=["users"])


def _blank_is_missing(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


# Contract headers of `users_register_user`. `Accept-Language` is read by the locale middleware;
# `X-App-Version` is stored as the session's `app_version`; `X-Client-Platform` and
# `X-Client-Instance` are declared as in the contract (the guest limit reads the instance from
# the request itself).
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
    Annotated[str, StringConstraints(min_length=16, max_length=64)] | None,
    BeforeValidator(_blank_is_missing),
    Header(
        alias="X-Client-Instance",
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests "
            "and the OTP per-device limit; never stored with any user data or analytics."
        ),
    ),
]


@router.post(
    "/registration",
    operation_id="users_register_user",
    response_model=UserRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create the account after sign-in found no account (registration, S5).",
    dependencies=[Depends(guest_rate_limit())],
)
async def users_register_user(
    body: UserRegistrationRequest,
    use_case: RegisterUserUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserRegistrationResponse:
    """Guest-callable (`security: []`); redeems the registration token of the sign-in."""
    result = await use_case.execute(body.to_command(app_version=app_version, language=get_locale()))
    return UserRegistrationResponse.from_dto(result)


@router.get(
    "/me",
    operation_id="users_get_current_user",
    response_model=UserAccountResponse,
    summary="The signed-in user's account state.",
)
async def users_get_current_user(
    user_id: RestrictedSessionUserIdDep,
    use_case: GetCurrentUserUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserAccountResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    return UserAccountResponse.from_dto(await use_case.execute(user_id, get_locale()))


@router.get(
    "/me/settings",
    operation_id="users_get_settings",
    response_model=UserSettingsResponse,
    summary="Interface language and feed mode.",
)
async def users_get_settings(
    user_id: CurrentUserIdDep,
    use_case: GetSettingsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserSettingsResponse:
    return UserSettingsResponse.from_settings(await use_case.execute(user_id, get_locale()))


@router.patch(
    "/me/settings",
    operation_id="users_update_settings",
    response_model=UserSettingsResponse,
    summary="Change interface language or feed mode.",
)
async def users_update_settings(
    user_id: CurrentUserIdDep,
    body: UserSettingsUpdateRequest,
    use_case: UpdateSettingsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserSettingsResponse:
    settings = await use_case.execute(user_id, body.to_command(request_language=get_locale()))
    return UserSettingsResponse.from_settings(settings)


@router.get(
    "/me/consents",
    operation_id="users_get_consents",
    response_model=UserConsentsResponse,
    summary="Current consents and pending re-consents.",
)
async def users_get_consents(
    user_id: CurrentUserIdDep,
    use_case: GetConsentsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserConsentsResponse:
    return UserConsentsResponse.from_dto(await use_case.execute(user_id, get_locale()))


@router.post(
    "/me/consents",
    operation_id="users_record_consent",
    response_model=UserConsentsResponse,
    summary="Grant or withdraw a consent, or accept a new document version.",
)
async def users_record_consent(
    user_id: CurrentUserIdDep,
    body: UserConsentRequest,
    use_case: RecordConsentUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserConsentsResponse:
    result = await use_case.execute(user_id, body.to_command(language=get_locale()))
    return UserConsentsResponse.from_dto(result)


@router.post(
    "/me/acknowledgments",
    operation_id="users_accept_risk_acknowledgment",
    response_model=UserAcknowledgmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Accept the risk acknowledgment before the first join or first publication.",
)
async def users_accept_risk_acknowledgment(
    user_id: CurrentUserIdDep,
    body: UserAcknowledgmentRequest,
    use_case: AcceptRiskAcknowledgmentUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserAcknowledgmentResponse:
    return UserAcknowledgmentResponse.from_entity(
        await use_case.execute(user_id, body.to_command())
    )


@router.get(
    "/me/deletion-preview",
    operation_id="users_preview_account_deletion",
    response_model=UserDeletionPreviewResponse,
    summary='Consequences shown before "Delete account" is confirmed.',
)
async def users_preview_account_deletion(
    user_id: RestrictedSessionUserIdDep,
    use_case: PreviewAccountDeletionUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserDeletionPreviewResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    return UserDeletionPreviewResponse.from_entity(await use_case.execute(user_id))


@router.post(
    "/me/deletion",
    operation_id="users_request_account_deletion",
    response_model=UserDeletionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Confirm account deletion (also C1 withdrawal).",
)
async def users_request_account_deletion(
    user_id: RestrictedSessionUserIdDep,
    body: UserDeletionRequest,
    use_case: RequestAccountDeletionUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserDeletionResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    return UserDeletionResponse.from_dto(await use_case.execute(user_id, body.to_command()))


@router.post(
    "/me/data-exports",
    operation_id="users_request_data_export",
    response_model=UserDataExportResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary='Request "Download my data" (JSON).',
    responses={
        status.HTTP_200_OK: {
            "model": UserDataExportResponse,
            "description": "An export requested in the last 24 h already exists.",
        },
        status.HTTP_202_ACCEPTED: {"description": "Export requested."},
    },
)
async def users_request_data_export(
    user_id: RestrictedSessionUserIdDep,
    use_case: RequestDataExportUseCaseDep,
    response: Response,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserDataExportResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    result = await use_case.execute(user_id)
    if not result.is_new:
        response.status_code = status.HTTP_200_OK
    return UserDataExportResponse.from_dto(result.export)


@router.get(
    "/me/data-exports/{export_id}",
    operation_id="users_get_data_export",
    response_model=UserDataExportResponse,
    summary="Status of one data export.",
)
async def users_get_data_export(
    user_id: RestrictedSessionUserIdDep,
    export_id: UUID,
    use_case: GetDataExportUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserDataExportResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    return UserDataExportResponse.from_dto(await use_case.execute(user_id, export_id))


@router.get(
    "/me/data-exports/{export_id}/download",
    operation_id="users_get_data_export_download",
    response_model=UserDataExportDownloadResponse,
    summary="Get a short-lived download URL for a ready export.",
)
async def users_get_data_export_download(
    user_id: RestrictedSessionUserIdDep,
    export_id: UUID,
    use_case: GetDataExportDownloadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserDataExportDownloadResponse:
    """Allowed in a restricted session (`x-allow-restricted-session: true`)."""
    return UserDataExportDownloadResponse.from_dto(await use_case.execute(user_id, export_id))


@router.get(
    "/me/profile",
    operation_id="users_get_own_profile",
    response_model=UserOwnProfileResponse,
    summary="The user's own profile with stats and own reliability.",
)
async def users_get_own_profile(
    user_id: CurrentUserIdDep,
    use_case: GetOwnProfileUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    return UserOwnProfileResponse.from_dto(await use_case.execute(user_id, get_locale()))


@router.patch(
    "/me/profile",
    operation_id="users_update_own_profile",
    response_model=UserOwnProfileResponse,
    summary="Edit name, interests, languages, city and gender.",
)
async def users_update_own_profile(
    user_id: CurrentUserIdDep,
    body: UserProfileUpdateRequest,
    use_case: UpdateOwnProfileUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    result = await use_case.execute(user_id, body.to_command(language=get_locale()))
    return UserOwnProfileResponse.from_dto(result)


@router.put(
    "/me/avatar",
    operation_id="users_set_avatar",
    response_model=UserOwnProfileResponse,
    summary="Set the avatar from an uploaded image.",
)
async def users_set_avatar(
    user_id: CurrentUserIdDep,
    body: UserPhotoRequest,
    use_case: SetAvatarUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    """Attaches a ready media object of purpose `avatar` owned by the user. Also used by "Undo"
    after a removal, with the previous media id, while that media still exists (A21). The previous
    avatar is detached and purged later. Errors: MEDIA_NOT_FOUND (404), MEDIA_NOT_READY (409),
    MEDIA_PURPOSE_MISMATCH (422). Trace: BRQ-02 S9.1-S9.3, S9.5, A19, A21, R14, AC17."""
    return UserOwnProfileResponse.from_dto(
        await use_case.execute(user_id, body.media_id, get_locale())
    )


@router.delete(
    "/me/avatar",
    operation_id="users_remove_avatar",
    response_model=UserOwnProfileResponse,
    summary="Remove the avatar.",
)
async def users_remove_avatar(
    user_id: CurrentUserIdDep,
    use_case: RemoveAvatarUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    """Removes without confirmation; the media object stays restorable for "Undo" until the
    orphan purge. Trace: BRQ-02 S9.5, A21."""
    return UserOwnProfileResponse.from_dto(await use_case.execute(user_id, get_locale()))


@router.put(
    "/me/cover",
    operation_id="users_set_cover",
    response_model=UserOwnProfileResponse,
    summary="Set the cover photo from an uploaded image.",
)
async def users_set_cover(
    user_id: CurrentUserIdDep,
    body: UserPhotoRequest,
    use_case: SetCoverUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    """Attaches a ready media object of purpose `cover`. On failure the previous cover stays;
    nothing is half-saved (A14). Also used by "Undo" (A21, AC18). Errors: MEDIA_NOT_FOUND (404),
    MEDIA_NOT_READY (409), MEDIA_PURPOSE_MISMATCH (422).
    Trace: BRQ-02 S9.1-S9.3, S9.5, A14, A19, A21, R12, R14, AC12, AC16, AC18."""
    return UserOwnProfileResponse.from_dto(
        await use_case.execute(user_id, body.media_id, get_locale())
    )


@router.delete(
    "/me/cover",
    operation_id="users_remove_cover",
    response_model=UserOwnProfileResponse,
    summary="Remove the cover photo.",
)
async def users_remove_cover(
    user_id: CurrentUserIdDep,
    use_case: RemoveCoverUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    """The default mountain cover is shown at once (A15, AC18); "Undo" re-attaches the previous
    media with PUT while it still exists. Trace: BRQ-02 S9.5, A15, A21, AC18."""
    return UserOwnProfileResponse.from_dto(await use_case.execute(user_id, get_locale()))


@router.put(
    "/me/commercial",
    operation_id="users_set_commercial_status",
    response_model=UserOwnProfileResponse,
    summary='Turn "I organize commercially" on or off.',
)
async def users_set_commercial_status(
    user_id: CurrentUserIdDep,
    body: UserCommercialRequest,
    use_case: SetCommercialStatusUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserOwnProfileResponse:
    result = await use_case.execute(user_id, body.is_commercial, get_locale())
    return UserOwnProfileResponse.from_dto(result)


@router.get(
    "/{user_id}",
    operation_id="users_get_public_profile",
    response_model=UserPublicProfileResponse,
    summary="Another person's public profile (signed-in users only).",
)
async def users_get_public_profile(
    viewer_id: CurrentUserIdDep,
    user_id: UUID,
    use_case: GetPublicProfileUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> UserPublicProfileResponse:
    result = await use_case.execute(viewer_id, user_id, get_locale())
    return UserPublicProfileResponse.from_dto(result)
