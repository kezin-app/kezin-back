import os

# Storage integration tests run only when the Makefile passes the stack's S3 endpoint; on CI
# there is no store and they skip. Without an endpoint, settings point at a closed port so that
# nothing reaches a real store by accident.
UNCONFIGURED_S3_ENDPOINT_URL = "http://127.0.0.1:9"
TEST_S3_ENDPOINT_URL = os.environ.get("TEST_S3_ENDPOINT_URL") or UNCONFIGURED_S3_ENDPOINT_URL

MOCK_ENVIRONMENT = {
    "ENVIRONMENT": "test",
    "LOG_LEVEL": "INFO",
    "CORS_ALLOWED_ORIGINS": "http://testserver",
    "CORS_ALLOW_CREDENTIALS": "false",
    "POSTGRES_SCHEME": "postgresql",
    "POSTGRES_ASYNC_SCHEME": "postgresql+asyncpg",
    "POSTGRES_HOST": "127.0.0.1",
    "POSTGRES_PORT": os.environ.get("TEST_POSTGRES_PORT") or "5432",
    "POSTGRES_USER": "postgres",
    "POSTGRES_PASSWORD": "postgres",
    "POSTGRES_DB": os.environ.get("TEST_POSTGRES_DB") or "kezin_test",
    "REDIS_SCHEME": "redis",
    "REDIS_HOST": "127.0.0.1",
    "REDIS_PORT": os.environ.get("TEST_REDIS_PORT") or "6379",
    "REDIS_DB": os.environ.get("TEST_REDIS_DB") or "1",
    "S3_ENDPOINT_URL": TEST_S3_ENDPOINT_URL,
    "S3_PUBLIC_ENDPOINT_URL": TEST_S3_ENDPOINT_URL,
    "S3_REGION": "us-east-1",
    "S3_BUCKET": os.environ.get("TEST_S3_BUCKET") or "kezin-media-test",
    "AWS_ACCESS_KEY_ID": os.environ.get("TEST_S3_ACCESS_KEY_ID") or "kezin-local",
    "AWS_SECRET_ACCESS_KEY": os.environ.get("TEST_S3_SECRET_ACCESS_KEY") or "kezin-local-secret",
    "S3_PRESIGN_EXPIRE_SECONDS": "900",
    "SMS_PROVIDER": "fake",
    "PUSH_PROVIDER": "fake",
    "GEOCODING_PROVIDER": "fake",
    "DATABASE_CONNECT_TIMEOUT": "5",
    "MAX_REQUEST_BODY_BYTES": "6291456",
    "JWT_SECRET_KEY": "synthetic-mock-jwt-secret-key-32-bytes",
    "JWT_ALGORITHM": "HS256",
    "ACCESS_TOKEN_EXPIRE_MINUTES": "15",
    "REFRESH_TOKEN_EXPIRE_DAYS": "30",
    "AUTH_ACCESS_STATE_CACHE_TTL_SECONDS": "60",
    "AUTH_OTP_HMAC_KEY": "synthetic-mock-otp-hmac-key-of-32-bytes",
    "AUTH_IDENTIFIER_HMAC_KEY": "synthetic-mock-identifier-hmac-key-32-bytes",
    "PRIVATE_LINK_HMAC_KEY": "synthetic-mock-private-link-hmac-key-32-bytes",
    "ATTENDANCE_QR_SECRET": "synthetic-mock-attendance-qr-secret-32-bytes",
    "SMS_AUTOFILL_DOMAIN": "",
    "SMS_ANDROID_APP_HASH": "",
    # Synthetic audiences; tests sign provider tokens with local keys (Q-E2-5).
    "APPLE_BUNDLE_ID": "kz.kezin.synthetic",
    "GOOGLE_IOS_CLIENT_ID": "synthetic-ios.apps.googleusercontent.com",
    "GOOGLE_ANDROID_CLIENT_ID": "synthetic-android.apps.googleusercontent.com",
    "GOOGLE_WEB_CLIENT_ID": "synthetic-web.apps.googleusercontent.com",
    # Settings of the retired template e-mail sign-in, still set by the deploy workflow; the SMS
    # code rules are constants. DEV_OTP_CODE is the dev SMS code.
    "OTP_EXPIRE_SECONDS": "600",
    "OTP_MAX_ATTEMPTS": "5",
    "DEV_OTP_CODE": "000000",
    "OTP_EMAIL_ENABLED": "false",
    "SMTP_HOST": "",
    "SMTP_PORT": "587",
    "SMTP_USERNAME": "",
    "SMTP_PASSWORD": "",
    "SMTP_SENDER_EMAIL": "",
    "SMTP_SENDER_NAME": "Mock Backend",
    "SMTP_USE_TLS": "true",
    "SMTP_USE_SSL": "false",
    "RATE_LIMIT_LOGIN": "1000/minute",
    "RATE_LIMIT_VERIFY": "1000/minute",
    "APP_TITLE": "Mock Mobile App API",
    "APP_DESCRIPTION": "In-process settings for automated tests.",
    "HEALTH_STATUS": "ok",
}


def apply_mock_environment() -> None:
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("REDIS_URL", None)
    os.environ.update(MOCK_ENVIRONMENT)


def main() -> None:
    apply_mock_environment()

    import uvicorn

    port = int(os.getenv("UVICORN_SMOKE_PORT", "8000"))
    uvicorn.run("main:app", host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
