from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.common.localization.service import get_locale, translate
from app.common.pagination.schemas import PaginationDep
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentSessionIdDep, CurrentUserIdDep
from app.modules.notifications.api.dependencies import (
    DeletePushTokenUseCaseDep,
    GetSettingsUseCaseDep,
    GetUnreadCountUseCaseDep,
    ListNotificationsUseCaseDep,
    MarkAllReadUseCaseDep,
    MarkNotificationReadUseCaseDep,
    RegisterPushTokenUseCaseDep,
    UpdateSettingsUseCaseDep,
)
from app.modules.notifications.api.schemas import (
    NotificationItemPageResponse,
    NotificationPushTokenRequest,
    NotificationPushTokenResponse,
    NotificationSettingsResponse,
    NotificationSettingsUpdateRequest,
    NotificationUnreadCountResponse,
)
from app.modules.notifications.domain.entities import PushTokenRegistration, SettingChange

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
    "",
    operation_id="notifications_list_notifications",
    response_model=NotificationItemPageResponse,
    summary="List the notification center",
)
async def notifications_list_notifications(
    user_id: CurrentUserIdDep,
    use_case: ListNotificationsUseCaseDep,
    request: PaginationDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationItemPageResponse:
    """Items of the last 30 days, newest first (the client groups them Today / Earlier in
    Asia/Almaty). Items of types the user turned off are never created, so they never appear.
    Title and message are rendered for Accept-Language from the stored type and parameters;
    event titles are user content and returned as written. Items never contain phone numbers,
    Private Event addresses or chat author names. Sort keys: created_at (only). Errors:
    INVALID_SORT_KEY (422). Trace: BRQ-10 S3, A2, A9, R5, R6, AC9, AC10; BRQ-12 S6, AC16."""
    return NotificationItemPageResponse.from_dto(
        await use_case.execute(user_id, request, get_locale())
    )


@router.get(
    "/unread-count",
    operation_id="notifications_get_unread_count",
    response_model=NotificationUnreadCountResponse,
    summary="Get the Notifications tab badge",
)
async def notifications_get_unread_count(
    user_id: CurrentUserIdDep,
    use_case: GetUnreadCountUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationUnreadCountResponse:
    """Unread center items of the last 30 days, excluding N9 chat items (chat messages are
    counted on My events). Returns the exact count; the client displays values above 99 as
    "99+". Trace: BRQ-10 S1, S3, R6, R10, AC9, AC17; BRQ-12 S5, AC16."""
    return NotificationUnreadCountResponse(unread_count=await use_case.execute(user_id))


@router.post(
    "/{notification_id}/read",
    operation_id="notifications_mark_notification_read",
    response_model=NotificationUnreadCountResponse,
    summary="Mark one item read",
)
async def notifications_mark_notification_read(
    notification_id: Annotated[UUID, Path()],
    user_id: CurrentUserIdDep,
    use_case: MarkNotificationReadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationUnreadCountResponse:
    """Called when the user taps an item (in the app or on the web) before opening its target.
    Idempotent; returns the new badge value. Errors: NOTIFICATION_NOT_FOUND (404). Trace:
    BRQ-10 S3, AC9; BRQ-12 S6."""
    return NotificationUnreadCountResponse(
        unread_count=await use_case.execute(user_id, notification_id)
    )


@router.post(
    "/read-all",
    operation_id="notifications_mark_all_read",
    response_model=NotificationUnreadCountResponse,
    summary="Mark all items read",
)
async def notifications_mark_all_read(
    user_id: CurrentUserIdDep,
    use_case: MarkAllReadUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> NotificationUnreadCountResponse:
    """ "Mark all as read": marks every unread item of the caller read (N9 items included
    (Decision D-20, DECISIONS.md)) and clears the badge. Available in the app and on the web.
    Trace: BRQ-10 S3 step 2, R6; BRQ-12 S6."""
    return NotificationUnreadCountResponse(unread_count=await use_case.execute(user_id))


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
