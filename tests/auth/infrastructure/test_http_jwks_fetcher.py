"""The HTTP JWKS fetcher (story 2-6), without network."""

import asyncio
import http.client
import json
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

import pytest

from app.modules.auth.infrastructure.integrations._jwks import JwksResponse, JwksUnavailable
from app.modules.auth.infrastructure.integrations.http_jwks_fetcher import (
    APPLE_JWKS_URL,
    HttpJwksFetcher,
)
from tests.auth.provider_keys import public_jwk, rsa_key
from tests.auth.provider_verifiers import KID


def _headers(**values: str) -> Message:
    message = Message()
    for name, value in values.items():
        message[name.replace("_", "-")] = value
    return message


def test_the_http_fetcher_requires_https() -> None:
    with pytest.raises(ValueError):
        HttpJwksFetcher("http://appleid.apple.com/auth/keys")


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        url: str = APPLE_JWKS_URL,
    ) -> None:
        self.body = body
        self.status = status
        self.headers = _headers(**{k.replace("-", "_"): v for k, v in (headers or {}).items()})
        self.url = url

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self, size: int) -> bytes:
        return self.body[:size]

    def geturl(self) -> str:
        return self.url


def _fetch_with(monkeypatch: pytest.MonkeyPatch, outcome: Any) -> JwksResponse:
    requested: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> Any:
        requested.append(request.full_url)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    try:
        return asyncio.run(HttpJwksFetcher(APPLE_JWKS_URL).fetch())
    finally:
        assert requested == [APPLE_JWKS_URL]


def test_the_http_fetcher_reads_the_document_and_its_cache_lifetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = {"keys": [public_jwk(KID, rsa_key(KID))]}
    response = FakeResponse(
        json.dumps(document).encode(), headers={"Cache-Control": "public, max-age=19765"}
    )

    assert _fetch_with(monkeypatch, response) == JwksResponse(document, 19765.0)


@pytest.mark.parametrize(
    "outcome",
    [
        FakeResponse(b"{}", status=204),
        FakeResponse(b"{" + b" " * (256 * 1024) + b"}"),
        FakeResponse(b"<html>"),
        FakeResponse(b"[1, 2]"),
        FakeResponse(b'{"keys": []}', url="http://appleid.apple.com/auth/keys"),
        urllib.error.URLError("synthetic"),
        http.client.IncompleteRead(b"partial"),
        TimeoutError("synthetic"),
        RecursionError("synthetic"),
    ],
)
def test_the_http_fetcher_maps_every_failure_to_unavailable(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> None:
    with pytest.raises(JwksUnavailable):
        _fetch_with(monkeypatch, outcome)
