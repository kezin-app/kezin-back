import pytest
from pydantic import ValidationError

from app.common.integrations.geocoding import GeocodingProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.core.config import (
    IntegrationSettingsError,
    Settings,
    check_attendance_qr_secret,
    check_dev_otp_code,
    check_hmac_keys,
    check_integration_settings,
    check_provider_setting,
    check_sign_in_provider_ids,
)
from app.core.dependencies import get_geocoding_provider, get_push_provider, get_sms_provider
from app.core.integrations.fakes import (
    FakeGeocodingProvider,
    LoggingPushProvider,
    LoggingSmsProvider,
)
from app.core.integrations.fcm_push_provider import FcmPushProvider
from app.core.integrations.providers import build_geocoding_provider, build_push_provider
from app.modules.geo.infrastructure.integrations.maptiler_geocoding_provider import (
    MapTilerGeocodingProvider,
)

PROVIDER_SETTINGS = ("SMS_PROVIDER", "PUSH_PROVIDER", "GEOCODING_PROVIDER")


def _settings(monkeypatch: pytest.MonkeyPatch, **environment: str) -> Settings:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # type: ignore[call-arg]


def _fakes(**overrides: object) -> dict[str, object]:
    arguments: dict[str, object] = {
        "environment": "development",
        "sms_provider": "fake",
        "push_provider": "fake",
        "geocoding_provider": "fake",
        "dev_otp_code": "000000",
    }
    arguments.update(overrides)
    return arguments


@pytest.mark.parametrize("environment", ["development", "test"])
def test_fakes_and_dev_otp_are_allowed_in_development_and_test(environment: str) -> None:
    check_integration_settings(**_fakes(environment=environment))  # type: ignore[arg-type]


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_a_fake_outside_development_and_test_fails_startup_naming_the_setting(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, ENVIRONMENT=environment, DEV_OTP_CODE="")

    assert (
        f"SMS_PROVIDER='fake' is allowed only when ENVIRONMENT is development or test, "
        f"not {environment!r}"
    ) in str(error.value)


@pytest.mark.parametrize("setting", PROVIDER_SETTINGS)
def test_each_fake_is_refused_in_production(setting: str) -> None:
    with pytest.raises(IntegrationSettingsError) as error:
        check_provider_setting(setting, "fake", "production")

    assert str(error.value).startswith(f"{setting}='fake' is allowed only when ENVIRONMENT")


@pytest.mark.parametrize(
    ("setting", "value"),
    [("SMS_PROVIDER", "mobizon"), ("PUSH_PROVIDER", "apns"), ("GEOCODING_PROVIDER", "nominatim")],
)
def test_an_unknown_provider_fails_startup_as_not_available_yet(
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, **{setting: value})

    available = {"GEOCODING_PROVIDER": "fake, maptiler", "PUSH_PROVIDER": "fake, fcm"}.get(
        setting, "fake"
    )
    assert f"{setting}={value!r} is not available yet; available: {available}" in str(error.value)


def test_maptiler_without_its_key_fails_startup_without_naming_a_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, GEOCODING_PROVIDER="maptiler", MAPTILER_API_KEY="  ")

    assert "MAPTILER_API_KEY must be set when GEOCODING_PROVIDER='maptiler'" in str(error.value)


def test_maptiler_with_a_key_is_selected_in_production_and_the_fake_is_still_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    check_provider_setting("GEOCODING_PROVIDER", "maptiler", "production")
    with pytest.raises(IntegrationSettingsError):
        check_provider_setting("GEOCODING_PROVIDER", "fake", "production")
    settings = _settings(
        monkeypatch,
        GEOCODING_PROVIDER="maptiler",
        MAPTILER_API_KEY=" synthetic-key ",
        MAPTILER_BASE_URL="https://geo.example.test/",
    )

    assert settings.maptiler_api_key == "synthetic-key"
    assert settings.maptiler_base_url == "https://geo.example.test"
    provider = build_geocoding_provider(
        "maptiler",
        maptiler_api_key=settings.maptiler_api_key,
        maptiler_base_url=settings.maptiler_base_url,
    )
    assert isinstance(provider, MapTilerGeocodingProvider)


def test_fcm_without_its_key_file_fails_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, PUSH_PROVIDER="fcm", FCM_CREDENTIALS_FILE="  ")

    assert "FCM_CREDENTIALS_FILE must be set when PUSH_PROVIDER='fcm'" in str(error.value)


def test_fcm_with_a_key_file_is_selected_in_production_and_built_without_loading_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    check_provider_setting("PUSH_PROVIDER", "fcm", "production")
    settings = _settings(
        monkeypatch,
        PUSH_PROVIDER="fcm",
        FCM_CREDENTIALS_FILE=" /run/secrets/fcm.json ",
        FCM_PROJECT_ID="kezin-test",
        FCM_HTTP_TIMEOUT_SECONDS="5",
    )

    assert settings.fcm_credentials_file == "/run/secrets/fcm.json"
    provider = build_push_provider(
        "fcm",
        fcm_credentials_file=settings.fcm_credentials_file,
        fcm_project_id=settings.fcm_project_id,
        fcm_http_timeout_seconds=settings.fcm_http_timeout_seconds,
    )
    assert isinstance(provider, FcmPushProvider)


def test_the_fcm_timeout_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        _settings(monkeypatch, FCM_HTTP_TIMEOUT_SECONDS="0")


def test_the_maptiler_base_url_must_be_an_http_url(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        _settings(monkeypatch, MAPTILER_BASE_URL="ftp://geo.example.test")


def test_a_dev_otp_outside_development_and_test_is_refused() -> None:
    with pytest.raises(IntegrationSettingsError) as error:
        check_dev_otp_code("000000", "production")

    assert "DEV_OTP_CODE is allowed only when ENVIRONMENT is development or test" in str(
        error.value
    )
    check_dev_otp_code(None, "production")


def test_a_dev_otp_in_production_fails_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, ENVIRONMENT="production", DEV_OTP_CODE="000000")

    assert "DEV_OTP_CODE is allowed only when ENVIRONMENT is development or test" in str(
        error.value
    )


def test_a_blank_dev_otp_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _settings(monkeypatch, DEV_OTP_CODE="  ").dev_otp_code is None


def test_the_dev_otp_of_the_test_environment_is_the_fixed_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _settings(monkeypatch).dev_otp_code == "000000"


@pytest.mark.parametrize("setting", ["S3_ENDPOINT_URL", "S3_PUBLIC_ENDPOINT_URL"])
@pytest.mark.parametrize("value", ["s3:8333", "ftp://s3:8333", "http://"])
def test_s3_endpoints_must_be_http_urls(
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    value: str,
) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, **{setting: value})

    assert "must be an http(s) URL with a host" in str(error.value)


def test_s3_settings_default_to_a_fifteen_minute_presign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("S3_PRESIGN_EXPIRE_SECONDS", raising=False)

    settings = _settings(monkeypatch, S3_PUBLIC_ENDPOINT_URL="http://127.0.0.1:18333/")

    assert settings.s3_presign_expire_seconds == 15 * 60
    assert settings.s3_public_endpoint_url == "http://127.0.0.1:18333"


@pytest.mark.parametrize("public_endpoint", [None, "", "   "])
def test_public_s3_endpoint_falls_back_to_the_internal_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    public_endpoint: str | None,
) -> None:
    if public_endpoint is None:
        monkeypatch.delenv("S3_PUBLIC_ENDPOINT_URL", raising=False)
        settings = _settings(monkeypatch)
    else:
        settings = _settings(monkeypatch, S3_PUBLIC_ENDPOINT_URL=public_endpoint)

    assert settings.s3_public_endpoint_url == settings.s3_endpoint_url


def test_dependencies_bind_the_selected_fakes() -> None:
    sms: SmsProvider = get_sms_provider()
    push: PushProvider = get_push_provider()
    geocoding: GeocodingProvider = get_geocoding_provider()

    assert isinstance(sms, LoggingSmsProvider)
    assert isinstance(push, LoggingPushProvider)
    assert isinstance(geocoding, FakeGeocodingProvider)


def test_settings_do_not_import_vendor_implementations() -> None:
    import ast
    from pathlib import Path

    import app.core.config as config_module

    tree = ast.parse(Path(config_module.__file__).read_text())
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert not any(name.startswith("app.core.integrations") for name in imported)


def test_the_two_hmac_keys_must_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    key = "synthetic-shared-hmac-key-of-at-least-32-bytes"
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, AUTH_OTP_HMAC_KEY=key, AUTH_IDENTIFIER_HMAC_KEY=key)

    assert "must be two different keys" in str(error.value)


@pytest.mark.parametrize("setting", ["AUTH_OTP_HMAC_KEY", "AUTH_IDENTIFIER_HMAC_KEY"])
def test_an_example_hmac_key_is_refused_outside_development_and_test(setting: str) -> None:
    keys = {
        "AUTH_OTP_HMAC_KEY": "synthetic-otp-hmac-key-of-at-least-32-bytes",
        "AUTH_IDENTIFIER_HMAC_KEY": "synthetic-identifier-hmac-key-of-32-bytes",
    }
    keys[setting] = "change-me-synthetic-placeholder-of-32-bytes"
    otp_key, identifier_key = keys["AUTH_OTP_HMAC_KEY"], keys["AUTH_IDENTIFIER_HMAC_KEY"]

    with pytest.raises(IntegrationSettingsError) as error:
        check_hmac_keys(otp_key=otp_key, identifier_key=identifier_key, environment="production")

    assert f"{setting} still holds the example value" in str(error.value)
    check_hmac_keys(otp_key=otp_key, identifier_key=identifier_key, environment="test")


def test_an_example_hmac_key_is_allowed_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(
        monkeypatch,
        ENVIRONMENT="development",
        AUTH_OTP_HMAC_KEY="change-me-synthetic-otp-placeholder-32-bytes",
    )

    assert settings.auth_otp_hmac_key.startswith("change-me-")


@pytest.mark.parametrize("code", ["00000", "0000000", "12a456", "١٢٣٤٥٦"])
def test_a_dev_otp_must_be_six_ascii_digits(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    with pytest.raises(ValidationError) as error:
        _settings(monkeypatch, DEV_OTP_CODE=code)

    assert "DEV_OTP_CODE must be exactly 6 digits" in str(error.value)


def test_sms_auto_fill_settings_are_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, SMS_AUTOFILL_DOMAIN="  ", SMS_ANDROID_APP_HASH=" Hash ")

    assert settings.sms_autofill_domain == ""
    assert settings.sms_android_app_hash == "Hash"


SIGN_IN_PROVIDER_SETTINGS = (
    "APPLE_BUNDLE_ID",
    "GOOGLE_IOS_CLIENT_ID",
    "GOOGLE_ANDROID_CLIENT_ID",
    "GOOGLE_WEB_CLIENT_ID",
)


def _sign_in_ids(**overrides: str) -> dict[str, object]:
    google = {
        "GOOGLE_IOS_CLIENT_ID": "synthetic-ios",
        "GOOGLE_ANDROID_CLIENT_ID": "synthetic-android",
        "GOOGLE_WEB_CLIENT_ID": "synthetic-web",
    }
    apple = overrides.pop("APPLE_BUNDLE_ID", "kz.kezin.synthetic")
    google.update(overrides)
    return {"apple_bundle_id": apple, "google_client_ids": google}


@pytest.mark.parametrize("setting", SIGN_IN_PROVIDER_SETTINGS)
@pytest.mark.parametrize("environment", ["production", "staging"])
def test_each_sign_in_provider_id_is_required_outside_development_and_test(
    setting: str, environment: str
) -> None:
    with pytest.raises(IntegrationSettingsError) as error:
        check_sign_in_provider_ids(
            **_sign_in_ids(**{setting: ""}),  # type: ignore[arg-type]
            environment=environment,
        )

    assert str(error.value) == f"{setting} must be set when ENVIRONMENT is {environment!r}"
    check_sign_in_provider_ids(**_sign_in_ids(), environment=environment)  # type: ignore[arg-type]


@pytest.mark.parametrize("environment", ["development", "test"])
def test_sign_in_provider_ids_may_be_empty_in_development_and_test(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    empty = dict.fromkeys(SIGN_IN_PROVIDER_SETTINGS, " ")

    settings = _settings(monkeypatch, ENVIRONMENT=environment, **empty)

    assert settings.apple_bundle_id == ""
    assert settings.google_client_ids == {"ios": "", "android": "", "web": ""}


@pytest.mark.parametrize("setting", SIGN_IN_PROVIDER_SETTINGS)
def test_a_missing_sign_in_provider_setting_fails_startup(
    monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    monkeypatch.delenv(setting, raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)  # type: ignore[call-arg]

    assert setting.lower() in str(error.value)


def test_google_client_ids_are_keyed_by_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(
        monkeypatch,
        GOOGLE_IOS_CLIENT_ID=" ios-id ",
        GOOGLE_ANDROID_CLIENT_ID="android-id",
        GOOGLE_WEB_CLIENT_ID="web-id",
    )

    assert settings.google_client_ids == {"ios": "ios-id", "android": "android-id", "web": "web-id"}


def test_media_cdn_base_url_defaults_to_the_public_endpoint_and_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(
        monkeypatch,
        S3_PUBLIC_ENDPOINT_URL="http://127.0.0.1:18333",
        S3_BUCKET="kezin-media",
        MEDIA_CDN_BASE_URL="",
    )

    assert settings.media_cdn_base_url == "http://127.0.0.1:18333/kezin-media"


def test_media_cdn_base_url_setting_wins_and_loses_its_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(monkeypatch, MEDIA_CDN_BASE_URL="https://cdn.example/")

    assert settings.media_cdn_base_url == "https://cdn.example"
    assert (settings.media_public_prefix, settings.media_staging_prefix) == ("public", "staging")
    assert settings.media_restricted_prefix == "restricted"


def test_the_example_attendance_qr_secret_is_refused_outside_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    example = "change-me-synthetic-attendance-qr-secret-32-bytes"
    with pytest.raises(IntegrationSettingsError) as error:
        check_attendance_qr_secret(key=example, environment="production")

    assert "ATTENDANCE_QR_SECRET still holds the example value" in str(error.value)
    assert example not in str(error.value)
    check_attendance_qr_secret(key=example, environment="test")
    settings = _settings(monkeypatch, ENVIRONMENT="development", ATTENDANCE_QR_SECRET=example)
    assert settings.attendance_qr_secret == example


def test_a_short_attendance_qr_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        _settings(monkeypatch, ATTENDANCE_QR_SECRET="too-short")
