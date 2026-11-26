from app.modules.auth.api.dependencies import get_apple_jwks, get_google_jwks
from app.modules.auth.infrastructure.integrations.http_jwks_fetcher import (
    APPLE_JWKS_URL,
    GOOGLE_JWKS_URL,
    HttpJwksFetcher,
)


def test_the_default_key_sources_fetch_the_provider_urls() -> None:
    apple, google = get_apple_jwks().fetcher, get_google_jwks().fetcher

    assert isinstance(apple, HttpJwksFetcher) and apple.url == APPLE_JWKS_URL
    assert isinstance(google, HttpJwksFetcher) and google.url == GOOGLE_JWKS_URL
