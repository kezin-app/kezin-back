from enum import StrEnum


class SessionKind(StrEnum):
    """`auth_sessions.kind` and the access token claim `kind`."""

    APP = "app"
    STAFF = "staff"


class ClientPlatform(StrEnum):
    """`auth_sessions.platform`."""

    IOS = "ios"
    ANDROID = "android"
    WEB = "web"


class RevokeReason(StrEnum):
    """`auth_sessions.revoke_reason` and the `reason` of `auth.session.revoked`."""

    SIGN_OUT = "sign_out"
    REVOKED_BY_USER = "revoked_by_user"
    EXPIRED = "expired"
    ACCOUNT_STATUS = "account_status"
    ACCOUNT_LINKED = "account_linked"
    TOKEN_REUSE = "token_reuse"
    IDLE_TIMEOUT = "idle_timeout"


class AuthIdentityProvider(StrEnum):
    """`auth_identities.provider`."""

    PHONE = "phone"
    APPLE = "apple"
    GOOGLE = "google"
