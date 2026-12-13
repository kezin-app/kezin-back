import base64
import binascii
import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Self
from urllib.parse import urlparse, urlunparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# AWS SigV4 caps a presigned URL at 7 days.
_MAX_PRESIGN_EXPIRE_SECONDS = 7 * 24 * 60 * 60

# Vendor implementations each `*_PROVIDER` setting may name (CAP-13). SMS and e-mail have only the
# logging fakes; push also has FCM (notifications CAP-6); geocoding also has MapTiler. `app/core/integrations/providers.py` resolves a name
# to its implementation.
FAKE_PROVIDER = "fake"
MAPTILER_PROVIDER = "maptiler"
FCM_PROVIDER = "fcm"
DEFAULT_MAPTILER_BASE_URL = "https://api.maptiler.com"
AVAILABLE_PROVIDERS: dict[str, frozenset[str]] = {
    "SMS_PROVIDER": frozenset({FAKE_PROVIDER}),
    "PUSH_PROVIDER": frozenset({FAKE_PROVIDER, FCM_PROVIDER}),
    "EMAIL_PROVIDER": frozenset({FAKE_PROVIDER}),
    "GEOCODING_PROVIDER": frozenset({FAKE_PROVIDER, MAPTILER_PROVIDER}),
}
DEV_ONLY_ENVIRONMENTS = frozenset({"development", "test"})


class IntegrationSettingsError(ValueError):
    """A provider or dev-only setting that must stop the process at startup."""


def check_provider_setting(setting: str, value: str, environment: str) -> None:
    available = AVAILABLE_PROVIDERS[setting]
    if value not in available:
        raise IntegrationSettingsError(
            f"{setting}={value!r} is not available yet; available: {', '.join(sorted(available))}"
        )
    if value == FAKE_PROVIDER and environment not in DEV_ONLY_ENVIRONMENTS:
        raise IntegrationSettingsError(
            f"{setting}={FAKE_PROVIDER!r} is allowed only when ENVIRONMENT is development or "
            f"test, not {environment!r}"
        )


def check_maptiler_api_key(geocoding_provider: str, maptiler_api_key: str) -> None:
    """`GEOCODING_PROVIDER=maptiler` needs its vendor key; the key is never part of the message."""
    if geocoding_provider == MAPTILER_PROVIDER and not maptiler_api_key:
        raise IntegrationSettingsError(
            f"MAPTILER_API_KEY must be set when GEOCODING_PROVIDER={MAPTILER_PROVIDER!r}"
        )


def check_fcm_credentials(push_provider: str, fcm_credentials_file: str) -> None:
    """`PUSH_PROVIDER=fcm` needs the service-account key file; its path is never in the message."""
    if push_provider == FCM_PROVIDER and not fcm_credentials_file:
        raise IntegrationSettingsError(
            f"FCM_CREDENTIALS_FILE must be set when PUSH_PROVIDER={FCM_PROVIDER!r}"
        )


# Prefix of the example HMAC keys in config/run/config.example.env; refused outside dev/test.
EXAMPLE_SECRET_PREFIX = "change-me-"
_DEV_OTP_CODE = re.compile(r"[0-9]{6}")


def check_hmac_keys(*, otp_key: str, identifier_key: str, environment: str) -> None:
    if otp_key == identifier_key:
        raise IntegrationSettingsError(
            "AUTH_OTP_HMAC_KEY and AUTH_IDENTIFIER_HMAC_KEY must be two different keys"
        )
    if environment in DEV_ONLY_ENVIRONMENTS:
        return
    for setting, value in (
        ("AUTH_OTP_HMAC_KEY", otp_key),
        ("AUTH_IDENTIFIER_HMAC_KEY", identifier_key),
    ):
        if value.startswith(EXAMPLE_SECRET_PREFIX):
            raise IntegrationSettingsError(
                f"{setting} still holds the example value; set a random key when ENVIRONMENT "
                f"is {environment!r}"
            )


def check_dev_otp_code(dev_otp_code: str | None, environment: str) -> None:
    if dev_otp_code is not None and _DEV_OTP_CODE.fullmatch(dev_otp_code) is None:
        raise IntegrationSettingsError("DEV_OTP_CODE must be exactly 6 digits, or empty")
    if dev_otp_code is not None and environment not in DEV_ONLY_ENVIRONMENTS:
        raise IntegrationSettingsError(
            f"DEV_OTP_CODE is allowed only when ENVIRONMENT is development or test, "
            f"not {environment!r}; leave it empty"
        )


LEGAL_OPERATOR_NAME_PLACEHOLDER = "[FOUNDER FULL NAME]"
LEGAL_OPERATOR_EMAIL_PLACEHOLDER = "contact@kezin.invalid"
# Operator named in the incident notice to the authorized body (doc 10 §16, BRQ-14 R5). The
# placeholders are allowed only in development and test (D-39).
INCIDENT_OPERATOR_NAME_PLACEHOLDER = "[FOUNDER FULL NAME]"
INCIDENT_OPERATOR_CONTACT_PLACEHOLDER = "[CONTACT EMAIL]"


def check_private_link_key(*, key: str, environment: str) -> None:
    if environment not in DEV_ONLY_ENVIRONMENTS and key.startswith(EXAMPLE_SECRET_PREFIX):
        raise IntegrationSettingsError(
            f"PRIVATE_LINK_HMAC_KEY still holds the example value; set a random key when "
            f"ENVIRONMENT is {environment!r}"
        )


def check_attendance_qr_secret(*, key: str, environment: str) -> None:
    if environment not in DEV_ONLY_ENVIRONMENTS and key.startswith(EXAMPLE_SECRET_PREFIX):
        raise IntegrationSettingsError(
            f"ATTENDANCE_QR_SECRET still holds the example value; set a random key when "
            f"ENVIRONMENT is {environment!r}"
        )


def check_legal_operator(*, name: str, contact_email: str, environment: str) -> None:
    """The operator named in every legal document (BRQ-14 R5, D-E6-5): the local placeholders
    are refused outside development and test."""
    if environment in DEV_ONLY_ENVIRONMENTS:
        return
    for setting, value, placeholder in (
        ("LEGAL_OPERATOR_NAME", name, LEGAL_OPERATOR_NAME_PLACEHOLDER),
        ("LEGAL_OPERATOR_CONTACT_EMAIL", contact_email, LEGAL_OPERATOR_EMAIL_PLACEHOLDER),
    ):
        if not value.strip() or value == placeholder:
            raise IntegrationSettingsError(
                f"{setting} still holds the placeholder; set the real value when ENVIRONMENT "
                f"is {environment!r}"
            )


def check_incident_operator(*, name: str, contact: str, environment: str) -> None:
    """The operator named in the incident notice to the authorized body (BRQ-14 R5, D-39): an
    empty value or a local placeholder is refused outside development and test."""
    if environment in DEV_ONLY_ENVIRONMENTS:
        return
    for setting, value, placeholder in (
        ("INCIDENT_OPERATOR_NAME", name, INCIDENT_OPERATOR_NAME_PLACEHOLDER),
        ("INCIDENT_OPERATOR_CONTACT", contact, INCIDENT_OPERATOR_CONTACT_PLACEHOLDER),
    ):
        if not value.strip() or value.strip() == placeholder:
            raise IntegrationSettingsError(
                f"{setting} is empty or still holds the placeholder; set the real value when "
                f"ENVIRONMENT is {environment!r}"
            )


def check_admin_app_base_url(base_url: str | None, environment: str) -> None:
    """The base of the staff setup link (DEC-C5): when set outside development and test it must
    be https, because the link carries a one-time secret."""
    if base_url is None or environment in DEV_ONLY_ENVIRONMENTS:
        return
    if not base_url.startswith("https://"):
        raise IntegrationSettingsError(
            f"ADMIN_APP_BASE_URL must be an https URL when ENVIRONMENT is {environment!r}"
        )


def check_sign_in_provider_ids(
    *,
    apple_bundle_id: str,
    google_client_ids: dict[str, str],
    environment: str,
) -> None:
    """Apple and Google sign-in ids (Q-E2-5): required outside development and test, never
    faked. While one is empty in development or test, that provider answers
    PROVIDER_UNAVAILABLE."""
    if environment in DEV_ONLY_ENVIRONMENTS:
        return
    settings = {"APPLE_BUNDLE_ID": apple_bundle_id, **google_client_ids}
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise IntegrationSettingsError(
            f"{', '.join(missing)} must be set when ENVIRONMENT is {environment!r}"
        )


def check_integration_settings(
    *,
    environment: str,
    sms_provider: str,
    push_provider: str,
    geocoding_provider: str,
    dev_otp_code: str | None,
    maptiler_api_key: str = "",
    email_provider: str = FAKE_PROVIDER,
    fcm_credentials_file: str = "",
) -> None:
    check_dev_otp_code(dev_otp_code, environment)
    check_provider_setting("SMS_PROVIDER", sms_provider, environment)
    check_provider_setting("PUSH_PROVIDER", push_provider, environment)
    check_provider_setting("EMAIL_PROVIDER", email_provider, environment)
    check_provider_setting("GEOCODING_PROVIDER", geocoding_provider, environment)
    check_maptiler_api_key(geocoding_provider, maptiler_api_key)
    check_fcm_credentials(push_provider, fcm_credentials_file)


# Push token keys (notifications 20-4; Decision Q-NOTIFICATIONS-6, D-6): comma-separated
# `<kid>:<base64 of 32 bytes>` entries, the first one encrypting, all of them decrypting (rotation).
# Empty in development and test: a fixed development key, never accepted elsewhere.
_TOKEN_KEY_ID = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
_DEVELOPMENT_TOKEN_KEY = ("dev", hashlib.sha256(b"kezin-development-push-token-key").digest())


def parse_notifications_token_keys(value: str, environment: str) -> tuple[tuple[str, bytes], ...]:
    entries = [entry.strip() for entry in value.split(",") if entry.strip()]
    if not entries:
        if environment in DEV_ONLY_ENVIRONMENTS:
            return (_DEVELOPMENT_TOKEN_KEY,)
        raise IntegrationSettingsError(
            f"NOTIFICATIONS_TOKEN_KEY must be set when ENVIRONMENT is {environment!r}"
        )
    keys: list[tuple[str, bytes]] = []
    for entry in entries:
        kid, separator, encoded = entry.partition(":")
        try:
            key = base64.b64decode(encoded, validate=True)
        except binascii.Error, ValueError:
            key = b""
        if not separator or not _TOKEN_KEY_ID.match(kid) or len(key) != 32:
            raise IntegrationSettingsError(
                "NOTIFICATIONS_TOKEN_KEY entries must be <kid>:<base64 of 32 bytes>, kid of "
                "letters, digits, '_' or '-' (at most 16)"
            )
        if kid in {existing for existing, _ in keys}:
            raise IntegrationSettingsError(f"NOTIFICATIONS_TOKEN_KEY repeats the key id {kid!r}")
        keys.append((kid, key))
    return tuple(keys)


def _resolve_environment() -> str:
    environment = os.environ.get("ENVIRONMENT")
    if environment is None or not environment.strip():
        raise RuntimeError("ENVIRONMENT must be set")
    return environment


_environment = _resolve_environment()
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _PROJECT_ROOT / "config" / "run" / f"config.{_environment}.env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    environment: str = Field(default=_environment)
    log_level: str
    cors_allowed_origins: str
    cors_allow_credentials: bool
    admin_app_base_url: str | None = None

    postgres_scheme: str
    postgres_async_scheme: str
    postgres_host: str
    postgres_port: int
    postgres_user: str
    postgres_password: str
    postgres_db: str
    redis_scheme: str
    redis_host: str
    redis_port: int
    redis_db: int
    database_url_value: str | None = Field(default=None, validation_alias="DATABASE_URL")
    redis_url_value: str | None = Field(default=None, validation_alias="REDIS_URL")

    s3_endpoint_url: str
    s3_public_endpoint_url_value: str | None = Field(
        default=None, validation_alias="S3_PUBLIC_ENDPOINT_URL"
    )
    s3_region: str = Field(min_length=1)
    s3_bucket: str = Field(min_length=1)
    aws_access_key_id: str = Field(min_length=1)
    aws_secret_access_key: str = Field(min_length=1)
    # Presigned PUT lifetime (Decision D-24: 15 minutes).
    s3_presign_expire_seconds: int = Field(default=15 * 60, gt=0, le=_MAX_PRESIGN_EXPIRE_SECONDS)

    # Media storage layout (media-design.md "Storage layout"). The CDN base URL defaults to the
    # public S3 endpoint plus the bucket, which serves the public-read prefix in the local stack.
    # Optional settings (MEDIA_CDN_BASE_URL, MEDIA_*_PREFIX): not in config.example.env, so an
    # existing local env file stays valid.
    media_cdn_base_url_value: str | None = Field(
        default=None, validation_alias="MEDIA_CDN_BASE_URL"
    )
    media_public_prefix: str = Field(default="public", min_length=1, pattern=r"^[a-z0-9_-]+$")
    media_staging_prefix: str = Field(default="staging", min_length=1, pattern=r"^[a-z0-9_-]+$")
    media_restricted_prefix: str = Field(
        default="restricted", min_length=1, pattern=r"^[a-z0-9_-]+$"
    )

    sms_provider: str
    push_provider: str
    # E-mail for staff alerts and guest-complaint replies (notifications N-1); only the fake exists.
    email_provider: str = FAKE_PROVIDER
    geocoding_provider: str
    # MapTiler geocoding (D-7, Q-GEO-1): the vendor key, required when GEOCODING_PROVIDER=maptiler,
    # and the API base URL (a setting so tests point at a mocked transport). Never logged.
    maptiler_api_key: str = ""
    maptiler_base_url: str = DEFAULT_MAPTILER_BASE_URL
    # FCM HTTP v1 (notifications CAP-6): the service-account JSON key file of the Firebase project,
    # required when PUSH_PROVIDER=fcm; the project id defaults to the key file's. Read only by
    # workers; the key and its contents are never logged.
    fcm_credentials_file: str = ""
    fcm_project_id: str = ""
    fcm_http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    database_connect_timeout: float
    max_request_body_bytes: int = Field(default=6 * 1024 * 1024, gt=0)
    worker_concurrency: int = Field(default=4, ge=1)
    outbox_poll_interval_seconds: float = Field(default=1.0, gt=0)
    outbox_batch_size: int = Field(default=100, ge=1)
    # Event chat limits (chats.md §2, §10; Decision D-19): messages per rolling minute and the
    # pause after the limit, sockets per user, heartbeat interval and idle close of the WebSocket.
    chat_messages_per_minute: int = Field(default=10, ge=1)
    chat_rate_pause_seconds: int = Field(default=60, ge=1)
    chat_max_sockets_per_user: int = Field(default=5, ge=1)
    chat_ping_interval_seconds: int = Field(default=30, ge=1)
    chat_idle_close_seconds: int = Field(default=90, ge=1)

    jwt_secret_key: str
    jwt_algorithm: str
    access_token_expire_minutes: int
    refresh_token_expire_days: int
    # Session state and AccountSummary cached for request validation (Q-E2-8: 60 seconds).
    auth_access_state_cache_ttl_seconds: int = Field(default=60, ge=1)
    # HMAC-SHA-256 keys (auth.md §2.5): sign-in code hashes, and the phone, IP and
    # X-Client-Instance hashes in Redis keys. Two separate keys; never logged.
    auth_otp_hmac_key: str = Field(min_length=32)
    auth_identifier_hmac_key: str = Field(min_length=32)
    # HMAC-SHA-256 key of the private-link token (invitations.md §2; never logged, never stored).
    private_link_hmac_key: str = Field(min_length=32)
    # HMAC-SHA-256 key of the event QR check-in token (attendances.md §2, D-ATT-4; never logged,
    # never stored; the token is derived on every read).
    attendance_qr_secret: str = Field(min_length=32)
    # AES-GCM keys of the push tokens at rest (notifications 20-4); never logged.
    notifications_token_key: str = ""
    # SMS auto-fill lines (Q-E2-6); each line is left out of the SMS while its setting is empty.
    sms_autofill_domain: str = ""
    sms_android_app_hash: str = ""
    # Sign in with Apple and Google (Q-E2-5): the `aud` an identity token must carry. Required
    # outside development and test; no fakes. Empty in development: that provider is unavailable.
    apple_bundle_id: str
    google_ios_client_id: str
    google_android_client_id: str
    google_web_client_id: str
    dev_otp_code: str | None
    legal_operator_name: str = LEGAL_OPERATOR_NAME_PLACEHOLDER
    legal_operator_contact_email: str = LEGAL_OPERATOR_EMAIL_PLACEHOLDER
    incident_operator_name: str = INCIDENT_OPERATOR_NAME_PLACEHOLDER
    incident_operator_contact: str = INCIDENT_OPERATOR_CONTACT_PLACEHOLDER
    app_title: str
    app_description: str
    health_status: str

    @field_validator("s3_public_endpoint_url_value", mode="before")
    @classmethod
    def _blank_public_endpoint_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "s3_endpoint_url", "s3_public_endpoint_url_value", "maptiler_base_url", "admin_app_base_url"
    )
    @classmethod
    def _require_http_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("must be an http(s) URL with a host, such as http://s3:8333")
        return value.rstrip("/")

    @field_validator(
        "sms_autofill_domain",
        "sms_android_app_hash",
        "maptiler_api_key",
        "fcm_credentials_file",
        "fcm_project_id",
        "apple_bundle_id",
        "google_ios_client_id",
        "google_android_client_id",
        "google_web_client_id",
        mode="before",
    )
    @classmethod
    def _strip_text_setting(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("admin_app_base_url", mode="before")
    @classmethod
    def _blank_admin_app_base_url_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("dev_otp_code", mode="before")
    @classmethod
    def _blank_dev_otp_code_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _check_integrations(self) -> Self:
        check_integration_settings(
            environment=self.environment,
            sms_provider=self.sms_provider,
            push_provider=self.push_provider,
            geocoding_provider=self.geocoding_provider,
            dev_otp_code=self.dev_otp_code,
            maptiler_api_key=self.maptiler_api_key,
            email_provider=self.email_provider,
            fcm_credentials_file=self.fcm_credentials_file,
        )
        check_hmac_keys(
            otp_key=self.auth_otp_hmac_key,
            identifier_key=self.auth_identifier_hmac_key,
            environment=self.environment,
        )
        check_private_link_key(key=self.private_link_hmac_key, environment=self.environment)
        check_attendance_qr_secret(key=self.attendance_qr_secret, environment=self.environment)
        check_legal_operator(
            name=self.legal_operator_name,
            contact_email=self.legal_operator_contact_email,
            environment=self.environment,
        )
        check_incident_operator(
            name=self.incident_operator_name,
            contact=self.incident_operator_contact,
            environment=self.environment,
        )
        check_admin_app_base_url(self.admin_app_base_url, self.environment)
        parse_notifications_token_keys(self.notifications_token_key, self.environment)
        check_sign_in_provider_ids(
            apple_bundle_id=self.apple_bundle_id,
            google_client_ids=self.google_client_id_settings,
            environment=self.environment,
        )
        return self

    @property
    def google_client_id_settings(self) -> dict[str, str]:
        return {
            "GOOGLE_IOS_CLIENT_ID": self.google_ios_client_id,
            "GOOGLE_ANDROID_CLIENT_ID": self.google_android_client_id,
            "GOOGLE_WEB_CLIENT_ID": self.google_web_client_id,
        }

    @property
    def google_client_ids(self) -> dict[str, str]:
        """The Google `aud` per client platform (ios, android, web)."""
        return {
            "ios": self.google_ios_client_id,
            "android": self.google_android_client_id,
            "web": self.google_web_client_id,
        }

    @property
    def notifications_token_keys(self) -> tuple[tuple[str, bytes], ...]:
        """The push token keys, the encrypting one first."""
        return parse_notifications_token_keys(self.notifications_token_key, self.environment)

    @property
    def s3_public_endpoint_url(self) -> str:
        return self.s3_public_endpoint_url_value or self.s3_endpoint_url

    @property
    def media_cdn_base_url(self) -> str:
        base = self.media_cdn_base_url_value or f"{self.s3_public_endpoint_url}/{self.s3_bucket}"
        return base.rstrip("/")

    @property
    def database_url(self) -> str:
        if self.database_url_value:
            return self.database_url_value
        return (
            f"{self.postgres_scheme}://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        if self.redis_url_value:
            return self.redis_url_value
        return f"{self.redis_scheme}://{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def database_url_async(self) -> str:
        parsed_url = urlparse(self.database_url)
        return urlunparse(parsed_url._replace(scheme=self.postgres_async_scheme))

    @property
    def database_name(self) -> str:
        return urlparse(self.database_url).path.lstrip("/")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
