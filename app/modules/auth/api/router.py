from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BeforeValidator, StringConstraints

from app.common.localization.service import translate
from app.common.pagination.schemas import BaseListDep
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import (
    CurrentSessionIdDep,
    CurrentUserIdDep,
    RestrictedSessionAllowed,
)
from app.core.config import get_settings
from app.core.security import guest_rate_limit, limiter
from app.modules.auth.api.dependencies import (
    ListSessionsUseCaseDep,
    LoginUserUseCaseDep,
    RefreshTokenUseCaseDep,
    RequestSmsCodeUseCaseDep,
    RevokeSessionUseCaseDep,
    SignOutUseCaseDep,
    UpdateDeviceNotificationsUseCaseDep,
    VerifyEmailUseCaseDep,
)
from app.modules.auth.api.schemas import (
    AuthRefreshRequest,
    AuthRefreshResponse,
    AuthSessionPageResponse,
    AuthSignOutRequest,
    AuthSmsCodeRequest,
    AuthSmsCodeResponse,
    DeviceNotificationsRequest,
    DeviceNotificationsResponse,
    LoginRequest,
    LoginResponse,
    VerifyRequest,
    VerifyResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])
_config = get_settings()


# The contract's `ClientInstance` header: optional in the component, required by the code request
# (CLIENT_INSTANCE_REQUIRED), and used only as an HMAC rate-limit key (BRQ-01 R3, R8).
def _blank_is_missing(value: object) -> object:
    """A present but blank header counts as missing (CLIENT_INSTANCE_REQUIRED, not 422)."""
    return None if isinstance(value, str) and not value.strip() else value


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


@router.post("/login", response_model=LoginResponse, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(_config.rate_limit_login)
async def auth_login(
    request: Request,
    body: LoginRequest,
    use_case: LoginUserUseCaseDep,
) -> LoginResponse:
    result = await use_case.execute(body.email, body.device.to_domain())
    return LoginResponse(
        message=translate(result.message_code),
        login_request_id=result.login_request_id,
        otp_expires_in=result.otp_expires_in,
    )


@router.post("/verify-email", response_model=VerifyResponse)
@limiter.limit(_config.rate_limit_verify)
async def auth_verify(
    request: Request,
    body: VerifyRequest,
    use_case: VerifyEmailUseCaseDep,
) -> VerifyResponse:
    result = await use_case.execute(body.email, body.code, body.login_request_id)
    return VerifyResponse(access_token=result.access_token, refresh_token=result.refresh_token)


@router.post(
    "/sms-code",
    operation_id="auth_request_sms_code",
    response_model=AuthSmsCodeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request a 6-digit sign-in code by SMS.",
    dependencies=[Depends(guest_rate_limit())],
)
async def auth_request_sms_code(
    body: AuthSmsCodeRequest,
    use_case: RequestSmsCodeUseCaseDep,
    client_instance: ClientInstanceHeader = None,
) -> AuthSmsCodeResponse:
    """Guest-callable (`security: []`); the SMS text is in the Accept-Language language."""
    return AuthSmsCodeResponse.from_dto(await use_case.execute(body.phone, client_instance))


@router.post(
    "/refresh",
    operation_id="auth_refresh_token",
    response_model=AuthRefreshResponse,
    summary="Rotate the refresh token and get a new access token.",
    dependencies=[Depends(guest_rate_limit(by_instance=False))],
)
async def auth_refresh_token(
    body: AuthRefreshRequest, use_case: RefreshTokenUseCaseDep
) -> AuthRefreshResponse:
    """Guest-callable (`security: []`); the session scope follows the current account status."""
    return AuthRefreshResponse.from_dto(await use_case.execute(body.refresh_token))


@router.post(
    "/sign-out",
    operation_id="auth_sign_out",
    response_model=SuccessResponse,
    summary="Sign out on this device or on all devices.",
)
async def auth_sign_out(
    body: AuthSignOutRequest,
    principal: RestrictedSessionAllowed,
    use_case: SignOutUseCaseDep,
) -> SuccessResponse:
    await use_case.execute(principal.user_id, principal.session_id, body.scope)
    return SuccessResponse(message=translate("signed_out"))


@router.get(
    "/sessions",
    operation_id="auth_list_sessions",
    response_model=AuthSessionPageResponse,
    summary="List the user's active sessions.",
)
async def auth_list_sessions(
    principal: RestrictedSessionAllowed,
    request: BaseListDep,
    use_case: ListSessionsUseCaseDep,
) -> AuthSessionPageResponse:
    result = await use_case.execute(principal.user_id, principal.session_id, request)
    return AuthSessionPageResponse.from_dto(result)


@router.delete(
    "/sessions/{session_id}",
    operation_id="auth_revoke_session",
    response_model=SuccessResponse,
    summary="End one session of the user.",
)
async def auth_revoke_session(
    session_id: UUID,
    principal: RestrictedSessionAllowed,
    use_case: RevokeSessionUseCaseDep,
) -> SuccessResponse:
    await use_case.execute(principal.user_id, principal.session_id, session_id)
    return SuccessResponse(message=translate("session_ended"))


@router.patch("/device/notifications", response_model=DeviceNotificationsResponse)
async def auth_update_device_notifications(
    body: DeviceNotificationsRequest,
    user_id: CurrentUserIdDep,
    session_id: CurrentSessionIdDep,
    use_case: UpdateDeviceNotificationsUseCaseDep,
) -> DeviceNotificationsResponse:
    await use_case.execute(user_id, session_id, body.to_domain())
    return DeviceNotificationsResponse()
