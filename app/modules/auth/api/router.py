from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Response, status
from pydantic import BeforeValidator, StringConstraints

from app.common.localization.service import translate
from app.common.pagination.schemas import BaseListDep
from app.common.responses.success_response import SuccessResponse
from app.core.authentication import (
    CurrentStaffDep,
    CurrentUserIdDep,
    RestrictedSessionAllowed,
)
from app.core.security import guest_rate_limit
from app.modules.auth.api.dependencies import (
    ConfirmAccountLinkUseCaseDep,
    GetCurrentStaffUseCaseDep,
    ListSessionsUseCaseDep,
    RefreshStaffSessionUseCaseDep,
    RefreshTokenUseCaseDep,
    RequestPhoneVerificationCodeUseCaseDep,
    RequestSmsCodeUseCaseDep,
    RevokeSessionUseCaseDep,
    SetUpStaffPasswordUseCaseDep,
    SignInStaffUseCaseDep,
    SignInWithProviderUseCaseDep,
    SignOutStaffUseCaseDep,
    SignOutUseCaseDep,
    VerifyPhoneUseCaseDep,
    VerifySmsCodeUseCaseDep,
)
from app.modules.auth.api.schemas import (
    AuthAppleSignInRequest,
    AuthConfirmLinkRequest,
    AuthGoogleSignInRequest,
    AuthPhoneLinkRequired,
    AuthPhoneVerificationResponse,
    AuthPhoneVerified,
    AuthPhoneVerifyRequest,
    AuthRefreshRequest,
    AuthRefreshResponse,
    AuthSessionPageResponse,
    AuthSignInResponse,
    AuthSignOutRequest,
    AuthSmsCodeRequest,
    AuthSmsCodeResponse,
    AuthSmsCodeVerifyRequest,
    AuthStaffMeResponse,
    AuthStaffPasswordSetupRequest,
    AuthStaffSessionResponse,
    AuthStaffSignInRequest,
    AuthTokensResponse,
    ClientPlatform,
    phone_verification_response,
    sign_in_response,
)
from app.modules.auth.domain.rules.staff_sign_in import STAFF_COOKIE_PATH, STAFF_REFRESH_COOKIE

router = APIRouter(prefix="/auth", tags=["auth"])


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


# The contract's `AppVersion` header (semver, BRQ-01 S9); stored as the session's `app_version`.
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]


# Contract headers of the sign-in operations. SMS verify does not read `X-Client-Platform` (the
# body's `device.platform` is the session platform); Apple requires it to be `ios` and Google
# takes the audience of its platform. `Accept-Language` is read by the locale middleware.
ClientPlatformHeader = Annotated[
    ClientPlatform | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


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
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
) -> AuthSmsCodeResponse:
    """Guest-callable (`security: []`); the SMS text is in the Accept-Language language."""
    return AuthSmsCodeResponse.from_dto(await use_case.execute(body.phone, client_instance))


@router.post(
    "/sms-code/verify",
    operation_id="auth_verify_sms_code",
    response_model=AuthSignInResponse,
    summary="Verify the SMS code and sign in, or start registration for a new number.",
    dependencies=[Depends(guest_rate_limit())],
)
async def auth_verify_sms_code(
    body: AuthSmsCodeVerifyRequest,
    use_case: VerifySmsCodeUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthSignInResponse:
    """Guest-callable (`security: []`); a known number signs in, a new one gets a registration
    token for `POST /v1/users/registration`."""
    result = await use_case.execute(
        body.otp_request_id, body.code, body.device.to_session_device(app_version)
    )
    return sign_in_response(result)


@router.post(
    "/apple",
    operation_id="auth_sign_in_with_apple",
    response_model=AuthSignInResponse,
    summary="Sign in with Apple (iOS only).",
    dependencies=[Depends(guest_rate_limit())],
)
async def auth_sign_in_with_apple(
    body: AuthAppleSignInRequest,
    use_case: SignInWithProviderUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthSignInResponse:
    """Guest-callable (`security: []`) with `X-Client-Platform: ios` only (BRQ-01 §5); a linked
    Apple identity signs in, an unknown one gets a registration token."""
    result = await use_case.sign_in_with_apple(
        body.identity_token,
        body.nonce,
        client_platform=client_platform.value if client_platform is not None else None,
        device=body.device.to_session_device(app_version),
    )
    return sign_in_response(result)


@router.post(
    "/google",
    operation_id="auth_sign_in_with_google",
    response_model=AuthSignInResponse,
    summary="Sign in with Google.",
    dependencies=[Depends(guest_rate_limit())],
)
async def auth_sign_in_with_google(
    body: AuthGoogleSignInRequest,
    use_case: SignInWithProviderUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthSignInResponse:
    """Guest-callable (`security: []`) on iOS, Android and web (R16); a linked Google identity
    signs in, an unknown one gets a registration token."""
    result = await use_case.sign_in_with_google(
        body.id_token,
        client_platform=client_platform.value if client_platform is not None else None,
        device=body.device.to_session_device(app_version),
    )
    return sign_in_response(result)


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


@router.post(
    "/phone-verification/sms-code",
    operation_id="auth_request_phone_verification_code",
    response_model=AuthSmsCodeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request an SMS code to verify a phone for the signed-in account.",
)
async def auth_request_phone_verification_code(
    body: AuthSmsCodeRequest,
    user_id: CurrentUserIdDep,
    use_case: RequestPhoneVerificationCodeUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthSmsCodeResponse:
    """For Apple / Google accounts before the first join or publication (BRQ-01 S4.3, R6); the
    sign-in code rules and limits apply (R7, R8)."""
    result = await use_case.execute(user_id, body.phone, client_instance)
    return AuthSmsCodeResponse.from_dto(result)


@router.post(
    "/phone-verification/verify",
    operation_id="auth_verify_phone",
    response_model=AuthPhoneVerificationResponse,
    summary="Verify the phone of the signed-in account.",
)
async def auth_verify_phone(
    body: AuthPhoneVerifyRequest,
    user_id: CurrentUserIdDep,
    use_case: VerifyPhoneUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthPhoneVerified | AuthPhoneLinkRequired:
    """A free number is attached; a number of another account answers
    `link_confirmation_required` with that account's person reference (BRQ-01 A12)."""
    result = await use_case.execute(user_id, body.otp_request_id, body.code)
    return phone_verification_response(result)


@router.post(
    "/phone-verification/confirm-link",
    operation_id="auth_confirm_account_link",
    response_model=AuthTokensResponse,
    summary="Confirm linking the social identity to the account that owns the phone.",
)
async def auth_confirm_account_link(
    body: AuthConfirmLinkRequest,
    user_id: CurrentUserIdDep,
    use_case: ConfirmAccountLinkUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthTokensResponse:
    """Moves the Apple / Google identity to the phone's account, closes the provisional account
    and signs in to the phone's account on this device (BRQ-01 A12, R5, AC8)."""
    result = await use_case.execute(
        user_id, body.link_token, body.device.to_session_device(app_version)
    )
    return AuthTokensResponse.from_dto(result)


# The staff operations of the Web Admin (`/v1/admin/auth`; BRQ-13 A16, R11; Decisions D-8, D-32):
# sign-in, password setup and refresh are unauthenticated by necessity (`security: []`; the cookie
# `kezin_staff_refresh` carries the refresh token), every other operation names its roles with
# `require_staff_roles` (`StaffBearer`).
staff_router = APIRouter(prefix="/admin/auth", tags=["admin_auth"])


STAFF_REFRESH_SET_COOKIE_HEADER = {
    "Set-Cookie": {
        "description": (
            "`kezin_staff_refresh=<token>; HttpOnly; Secure; SameSite=Strict; "
            "Path=/v1/admin/auth`. A browser-session cookie (no Max-Age); the server enforces the "
            "30-minute idle expiry (BRQ-13 A16). Decision D-8."
        ),
        "schema": {"type": "string"},
    }
}


STAFF_REFRESH_CLEAR_COOKIE_HEADER = {
    "Set-Cookie": {
        "description": (
            "`kezin_staff_refresh=; HttpOnly; Secure; SameSite=Strict; Path=/v1/admin/auth; "
            "Max-Age=0`. Decision D-8."
        ),
        "schema": {"type": "string"},
    }
}

StaffRefreshCookie = Annotated[
    str | None,
    Cookie(
        alias=STAFF_REFRESH_COOKIE,
        max_length=512,
        description=(
            "Staff refresh token, set by sign-in and refresh as an httpOnly, Secure, "
            "SameSite=Strict cookie scoped to `/v1/admin/auth` (Decision D-8). Trace BRQ-13 A16, "
            "R11."
        ),
    ),
]


def set_staff_refresh_cookie(response: Response, refresh_token: str) -> None:
    """The refresh token leaves the server only here (Decision D-8): an httpOnly, Secure,
    SameSite=Strict cookie scoped to `/v1/admin/auth`, without Max-Age."""
    response.set_cookie(
        STAFF_REFRESH_COOKIE,
        refresh_token,
        httponly=True,
        secure=True,
        samesite="strict",
        path=STAFF_COOKIE_PATH,
    )


def clear_staff_refresh_cookie(response: Response) -> None:
    """Sign-out clears the cookie with the attributes it was set with and Max-Age=0."""
    response.delete_cookie(
        STAFF_REFRESH_COOKIE,
        httponly=True,
        secure=True,
        samesite="strict",
        path=STAFF_COOKIE_PATH,
    )


@staff_router.post(
    "/sign-in",
    operation_id="admin_auth_sign_in",
    response_model=AuthStaffSessionResponse,
    summary="Staff sign-in with e-mail and password.",
    dependencies=[Depends(guest_rate_limit(by_instance=False))],
    responses={200: {"headers": STAFF_REFRESH_SET_COOKIE_HEADER}},
)
async def admin_auth_sign_in(
    body: AuthStaffSignInRequest,
    response: Response,
    use_case: SignInStaffUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AuthStaffSessionResponse:
    """Unauthenticated by necessity (`security: []`). The access token is in the body; the
    refresh token is only in the `kezin_staff_refresh` cookie."""
    result = await use_case.execute(body.email, body.password)
    set_staff_refresh_cookie(response, result.refresh_token)
    response.headers["Cache-Control"] = "no-store"
    return AuthStaffSessionResponse.from_dto(result)


@staff_router.post(
    "/password-setup",
    operation_id="admin_auth_set_up_password",
    response_model=SuccessResponse,
    summary="Set the first password of a staff account from its setup link.",
    dependencies=[Depends(guest_rate_limit(by_instance=False))],
)
async def admin_auth_set_up_password(
    body: AuthStaffPasswordSetupRequest,
    use_case: SetUpStaffPasswordUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """Unauthenticated (`security: []`): the setup token is the credential."""
    await use_case.execute(body.setup_token, body.password)
    return SuccessResponse(message=translate("staff_password_set"))


@staff_router.post(
    "/refresh",
    operation_id="admin_auth_refresh_token",
    response_model=AuthStaffSessionResponse,
    summary="Refresh a staff session.",
    dependencies=[Depends(guest_rate_limit(by_instance=False))],
    responses={200: {"headers": STAFF_REFRESH_SET_COOKIE_HEADER}},
)
async def admin_auth_refresh_token(
    response: Response,
    use_case: RefreshStaffSessionUseCaseDep,
    refresh_cookie: StaffRefreshCookie = None,
    accept_language: AcceptLanguageHeader = None,
) -> AuthStaffSessionResponse:
    """Unauthenticated (`security: []`): the cookie is the credential. A missing cookie is
    REFRESH_TOKEN_INVALID, not a validation error (the contract's wording)."""
    result = await use_case.execute(refresh_cookie)
    set_staff_refresh_cookie(response, result.refresh_token)
    response.headers["Cache-Control"] = "no-store"
    return AuthStaffSessionResponse.from_dto(result)


@staff_router.post(
    "/sign-out",
    operation_id="admin_auth_sign_out",
    response_model=SuccessResponse,
    summary="End the current staff session.",
    responses={200: {"headers": STAFF_REFRESH_CLEAR_COOKIE_HEADER}},
)
async def admin_auth_sign_out(
    response: Response,
    staff: CurrentStaffDep,
    use_case: SignOutStaffUseCaseDep,
    refresh_cookie: StaffRefreshCookie = None,
    accept_language: AcceptLanguageHeader = None,
) -> SuccessResponse:
    """Revokes the session of the bearer token (all four staff roles) and clears the cookie. The
    cookie value is not read: it names the same session, and clearing it needs no token."""
    await use_case.execute(staff.user_id, staff.session_id)
    clear_staff_refresh_cookie(response)
    return SuccessResponse(message=translate("signed_out"))


@staff_router.get(
    "/me",
    operation_id="admin_auth_get_current_staff",
    response_model=AuthStaffMeResponse,
    summary="The signed-in staff member and session.",
)
async def admin_auth_get_current_staff(
    staff: CurrentStaffDep,
    use_case: GetCurrentStaffUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AuthStaffMeResponse:
    """All four staff roles; the request itself counts as activity."""
    return AuthStaffMeResponse.from_dto(await use_case.execute(staff.user_id, staff.session_id))
