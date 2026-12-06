from typing import Annotated, cast

from fastapi import APIRouter, Header

from app.common.localization.service import get_locale, translate
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import CurrentStaffDep
from app.modules.notifications.api.dependencies import (
    DeleteStaffPushTokenUseCaseDep,
    RegisterStaffPushTokenUseCaseDep,
)
from app.modules.notifications.api.schemas import (
    AdminStaffPushTokenRequest,
    AdminStaffPushTokenResponse,
)
from app.modules.notifications.domain.entities import DeviceLanguage

router = APIRouter(prefix="/admin/notifications/push-tokens", tags=["admin_notifications"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Push language and response language (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.put(
    "/current",
    operation_id="admin_notifications_register_staff_push_token",
    response_model=AdminStaffPushTokenResponse,
    summary="Register this browser's web-push token for the signed-in staff member.",
)
async def admin_notifications_register_staff_push_token(
    body: AdminStaffPushTokenRequest,
    staff: CurrentStaffDep,
    use_case: RegisterStaffPushTokenUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffPushTokenResponse:
    """Upserts the FCM web-push token of the staff member's desktop browser, bound to the
    current staff session. A token already registered to another staff member moves to the
    caller. Push language comes from `Accept-Language`. Only the 80 % deadline alert is pushed;
    the token outlives an idle-expired session and is deleted on sign-out, on any other session
    revocation, on FCM rejection and after 30 days without a new registration. Roles:
    super_admin, admin, moderator, support. Errors: PUSH_TOKEN_INVALID (422). Trace: BRQ-13 A2,
    AC3, R7, R11."""
    language = cast(DeviceLanguage, get_locale())
    return AdminStaffPushTokenResponse.from_entity(
        await use_case.execute(staff, body.token, language)
    )


@router.delete(
    "/current",
    operation_id="admin_notifications_delete_staff_push_token",
    response_model=SuccessResponse,
    summary="Remove this browser's web-push token.",
)
async def admin_notifications_delete_staff_push_token(
    staff: CurrentStaffDep,
    use_case: DeleteStaffPushTokenUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """Removes the web-push token bound to the current staff session; best-effort cleanup before
    sign-out. Idempotent. Roles: super_admin, admin, moderator, support. Trace: BRQ-13 A2,
    R11."""
    await use_case.execute(staff)
    return SuccessResponse(message=translate("push_token_removed"))
