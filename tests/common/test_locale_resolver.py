import pytest
from starlette.requests import Request

from app.common.localization.locale_resolver import locale_from_request
from app.common.localization.service import DEFAULT_LOCALE, get_locale, normalize_locale


def _request(accept_language: str | None) -> Request:
    headers = [] if accept_language is None else [(b"accept-language", accept_language.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def test_fallback_locale_is_russian() -> None:
    assert DEFAULT_LOCALE == "ru"
    assert get_locale() == "ru"


@pytest.mark.parametrize(
    ("accept_language", "locale"),
    [
        (None, "ru"),
        ("", "ru"),
        ("fr", "ru"),
        ("de-DE,fr;q=0.9", "ru"),
        ("*", "ru"),
        ("en;q=0", "ru"),
        ("not a header", "ru"),
        ("ru", "ru"),
        ("ru-RU", "ru"),
        ("kk", "kk"),
        ("kk-KZ", "kk"),
        ("en", "en"),
        ("en-US", "en"),
        ("fr;q=0.9,en;q=0.8", "en"),
        ("en;q=0.5,kk;q=0.9", "kk"),
        ("kk,ru", "kk"),
        ("en,ru", "en"),
        ("ru,en", "ru"),
        ("ru,kk", "ru"),
        ("fr,en;q=0.8,kk;q=0.8", "en"),
    ],
)
def test_accept_language_negotiates_supported_locales(
    accept_language: str | None,
    locale: str,
) -> None:
    assert locale_from_request(_request(accept_language)) == locale


@pytest.mark.parametrize("value", [None, "", "  ", "fr", "xx_YY"])
def test_unsupported_locale_normalizes_to_russian(value: str | None) -> None:
    assert normalize_locale(value) == "ru"
