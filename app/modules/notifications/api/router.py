from typing import Annotated, Literal

from fastapi import APIRouter, Header

from app.common.localization.service import translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentSessionIdDep, CurrentUserIdDep
from app.modules.notifications.api.dependencies import (
    DeletePushTokenUseCaseDep,
    GetSettingsUseCaseDep,
    RegisterPushTokenUseCaseDep,
    UpdateSettingsUseCaseDep,
)
from app.modules.notifications.api.schemas import (
    NotificationPushTokenRequest,
    NotificationPushTokenResponse,
    NotificationSettingsResponse,
    NotificationSettingsUpdateRequest,
)
from app.modules.notifications.domain.entities import PushTokenRegistration, SettingChange

# The center operations arrive with story 3.
router = APIRouter(prefix="/notifications", tags=["notifications"])

# Contract headers; `Accept-Language` is read by the locale middleware.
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
    "/settings",
    operation_id="notifications_get_settings",
    response_model=NotificationSettingsResponse,
    summary="Get per-type settings",
)
async def notifications_get_settings(
    user_id: CurrentUserIdDep,
    use_case: GetSettingsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationSettingsResponse:
    """One row per service notification type N1–N15 with its switch. Types that cannot be turned
    off (N3, N4, N5, N8, N10, N11, N13, N14) are returned with enabled true and can_disable
    false. Defaults: all on. Marketing is not a setting here: it follows consent C5, managed by
    users (`users_record_consent`). Trace: BRQ-10 S2 step 1, S3 step 3, R1, R2, 4.7; BRQ-08 R4."""
    return NotificationSettingsResponse.from_dto(await use_case.execute(user_id))


@router.patch(
    "/settings",
    operation_id="notifications_update_settings",
    response_model=NotificationSettingsResponse,
    summary="Turn optional types on or off",
)
async def notifications_update_settings(
    body: NotificationSettingsUpdateRequest,
    user_id: CurrentUserIdDep,
    use_case: UpdateSettingsUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationSettingsResponse:
    """Changes the switches of optional types (N1, N2, N6, N7, N9, N12, N15). A change applies to
    notifications created after it: no push and no center item for a type that is off. Trying
    to turn off a locked type is rejected. App only (BRQ-12 R12). Errors:
    NOTIFICATION_TYPE_LOCKED (422). Trace: BRQ-10 A2, R1, R9, AC1, AC2, AC13; BRQ-08 R4."""
    changes = [
        SettingChange(type=change.notification_type, enabled=change.enabled)
        for change in body.changes
    ]
    return NotificationSettingsResponse.from_dto(await use_case.execute(user_id, changes))


@router.put(
    "/push-tokens/current",
    operation_id="notifications_register_push_token",
    response_model=NotificationPushTokenResponse,
    summary="Register this device's push token",
)
async def notifications_register_push_token(
    body: NotificationPushTokenRequest,
    user_id: CurrentUserIdDep,
    session_id: CurrentSessionIdDep,
    use_case: RegisterPushTokenUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationPushTokenResponse:
    """Upserts the FCM registration token of the current session's device (session taken from
    the access token), with the platform, the device's interface language (used for push texts,
    R5) and the OS permission state. Called at sign-in, at every launch and when FCM rotates the
    token. A token already registered to another user is moved to the caller. With
    push_permission denied the token is kept but nothing is pushed; items still go to the center
    (A1). iOS and Android only; there is no web push. Errors: PUSH_TOKEN_INVALID (422). Trace:
    BRQ-10 S1 step 3, A1, R5, 4.7, AC4, AC5."""
    registration = PushTokenRegistration(
        user_id=user_id,
        session_id=session_id,
        token=body.token,
        platform=body.platform,
        language=body.language,
        permission=body.permission,
    )
    return NotificationPushTokenResponse.from_entity(await use_case.execute(registration))


@router.delete(
    "/push-tokens/current",
    operation_id="notifications_delete_push_token",
    response_model=SuccessResponse,
    summary="Remove this device's push token",
)
async def notifications_delete_push_token(
    session_id: CurrentSessionIdDep,
    use_case: DeletePushTokenUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """Removes the token of the current session's device. The server also removes tokens itself
    on sign-out, session revocation and account deletion (auth.session.revoked,
    users.user.deleted), so this call is a best-effort cleanup the client makes before signing
    out. Idempotent. Trace: BRQ-10 4.7, 4.9."""
    await use_case.execute(session_id)
    return SuccessResponse(message=translate("push_token_removed"))
