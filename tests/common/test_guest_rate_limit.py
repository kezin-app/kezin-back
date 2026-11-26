"""Guest rate-limit dependency (`app/common/rate_limit`) with a recording counter."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.common.exceptions.base import DependencyUnavailableError
from app.common.exceptions.handlers import register_exception_handlers
from app.common.rate_limit.dependency import (
    GUEST_LIMIT,
    GUEST_WINDOW,
    client_ip,
    guest_instance_key,
    guest_ip_key,
    guest_rate_limit_dependency,
)
from app.common.rate_limit.exceptions import RateLimitedError
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.error_registry import build_error_registry
from tests.error_contract import assert_error_response

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
HASHER = IdentifierHasher("synthetic-unit-test-identifier-key-32-bytes")
INSTANCE = "synthetic-instance-0001"


@dataclass
class RecordingCounter:
    retry_at: datetime | None = None
    fail: bool = False
    calls: list[tuple[tuple[str, ...], int, timedelta, datetime]] = field(default_factory=list)

    async def hit(
        self, keys: Sequence[str], *, limit: int, window: timedelta, now: datetime
    ) -> datetime | None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        self.calls.append((tuple(keys), limit, window, now))
        return self.retry_at


def _app(counter: RecordingCounter, *, by_instance: bool) -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application, build_error_registry())
    dependency = guest_rate_limit_dependency(
        by_instance=by_instance,
        counter_for=lambda _request: counter,
        hasher_for=lambda: HASHER,
        clock=lambda: NOW,
    )

    @application.post("/guest", dependencies=[Depends(dependency)])
    async def guest(payload: dict[str, int]) -> dict[str, str]:
        return {"status": "ok"}

    return application


def test_a_request_is_counted_by_ip_and_instance_hashes() -> None:
    counter = RecordingCounter()
    client = TestClient(_app(counter, by_instance=True), client=("192.0.2.10", 5000))

    response = client.post("/guest", headers={"X-Client-Instance": INSTANCE}, json={})

    assert response.status_code == 200
    assert counter.calls == [
        (
            (
                guest_ip_key(HASHER.digest("192.0.2.10")),
                guest_instance_key(HASHER.digest(INSTANCE)),
            ),
            GUEST_LIMIT,
            GUEST_WINDOW,
            NOW,
        )
    ]
    keys = counter.calls[0][0]
    assert all("192.0.2.10" not in key and INSTANCE not in key for key in keys)
    assert (GUEST_LIMIT, GUEST_WINDOW) == (60, timedelta(minutes=1))


def test_a_request_without_the_instance_header_is_counted_by_ip_only() -> None:
    counter = RecordingCounter()
    client = TestClient(_app(counter, by_instance=True), client=("192.0.2.10", 5000))

    client.post("/guest", json={})

    assert counter.calls[0][0] == (guest_ip_key(HASHER.digest("192.0.2.10")),)


def test_an_ip_only_limit_ignores_the_instance_header() -> None:
    counter = RecordingCounter()
    client = TestClient(_app(counter, by_instance=False), client=("192.0.2.10", 5000))

    client.post("/guest", headers={"X-Client-Instance": INSTANCE}, json={})

    assert counter.calls[0][0] == (guest_ip_key(HASHER.digest("192.0.2.10")),)


def test_a_full_counter_answers_rate_limited_with_retry_at() -> None:
    retry_at = NOW + timedelta(seconds=42)
    client = TestClient(_app(RecordingCounter(retry_at=retry_at), by_instance=True))

    response = client.post("/guest", headers={"X-Client-Instance": INSTANCE}, json={})

    body = assert_error_response(response, status=429, error_code="RATE_LIMITED")
    assert datetime.fromisoformat(body["details"]["retry_at"]) == retry_at


def test_the_limit_runs_before_body_validation() -> None:
    counter = RecordingCounter(retry_at=NOW + timedelta(seconds=1))
    client = TestClient(_app(counter, by_instance=True))

    response = client.post("/guest", content=b"not json")

    assert_error_response(response, status=429, error_code="RATE_LIMITED")


def test_a_counter_failure_answers_dependency_unavailable() -> None:
    client = TestClient(
        _app(RecordingCounter(fail=True), by_instance=True), raise_server_exceptions=False
    )

    response = client.post("/guest", json={})

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")


def test_identifier_hashes_are_keyed_and_stable() -> None:
    other = IdentifierHasher("another-synthetic-identifier-key-32-bytes")

    assert HASHER.digest(INSTANCE) == HASHER.digest(INSTANCE)
    assert HASHER.digest(INSTANCE) != other.digest(INSTANCE)
    assert len(HASHER.digest(INSTANCE)) == 64
    with pytest.raises(ValueError):
        IdentifierHasher("")


def test_rate_limited_error_carries_only_retry_at() -> None:
    error = RateLimitedError(retry_at=NOW, counter="guest")

    assert error.code == "RATE_LIMITED"
    assert error.details == {"retry_at": NOW}


def test_dependency_is_awaitable_without_fastapi() -> None:
    counter = RecordingCounter()
    dependency = guest_rate_limit_dependency(
        by_instance=True,
        counter_for=lambda _request: counter,
        hasher_for=lambda: HASHER,
        clock=lambda: NOW,
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [],
            "client": None,
        }
    )

    asyncio.run(dependency(request))

    assert counter.calls[0][0] == (guest_ip_key(HASHER.digest("unknown")),)


def _request_from(host: str | None) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [],
            "client": (host, 5000) if host is not None else None,
        }
    )


@pytest.mark.parametrize(
    ("host", "identity"),
    [
        ("192.0.2.10", "192.0.2.10"),
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:192.0.2.10", "192.0.2.10"),
        ("testclient", "testclient"),
        (None, "unknown"),
    ],
)
def test_ipv6_peers_are_counted_by_their_64_network(host: str | None, identity: str) -> None:
    assert client_ip(_request_from(host)) == identity


def test_rotating_ipv6_addresses_in_one_64_share_a_counter() -> None:
    counter = RecordingCounter()
    dependency = guest_rate_limit_dependency(
        by_instance=False,
        counter_for=lambda _request: counter,
        hasher_for=lambda: HASHER,
        clock=lambda: NOW,
    )

    asyncio.run(dependency(_request_from("2001:db8:1:2::1")))
    asyncio.run(dependency(_request_from("2001:db8:1:2:ffff::9")))

    assert counter.calls[0][0] == counter.calls[1][0]


def test_a_blank_instance_header_is_counted_by_ip_only() -> None:
    counter = RecordingCounter()
    client = TestClient(_app(counter, by_instance=True), client=("192.0.2.10", 5000))

    client.post("/guest", headers={"X-Client-Instance": "   "}, json={})

    assert counter.calls[0][0] == (guest_ip_key(HASHER.digest("192.0.2.10")),)
