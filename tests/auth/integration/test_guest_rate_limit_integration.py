"""Guest rate limit on the auth guest operations against the stack (BRQ-01 R3, A2, AC3)."""

import asyncio
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.rate_limit.dependency import GuestRateLimit
from app.core.dependencies import get_sms_provider
from tests.error_contract import assert_error_response

pytestmark = pytest.mark.integration

INSTANCE = "synthetic-instance-0001"
# The auth guest operations of Q-E2-7, and whether the instance counter applies.
GUEST_OPERATIONS = {
    "auth_request_sms_code": True,
    "auth_verify_sms_code": True,
    "auth_sign_in_with_apple": True,
    "auth_sign_in_with_google": True,
    "auth_refresh_token": False,
    "admin_auth_sign_in": False,
    "admin_auth_set_up_password": False,
}


class _DiscardingSms:
    async def send(self, message: SmsMessage) -> SmsReceipt:
        return SmsReceipt(message_id="synthetic")


@pytest.fixture()
def client(integration_client: TestClient, integration_settings: Any) -> Generator[TestClient]:
    # Every TestClient request comes from one peer IP; the fixture's flushdb must have cleared
    # the guest counters a previous test filled.
    assert _guest_counter_keys(integration_settings) == []
    application: Any = integration_client.app
    application.dependency_overrides[get_sms_provider] = _DiscardingSms
    yield integration_client
    application.dependency_overrides.pop(get_sms_provider, None)


def _guest_counter_keys(settings: Any) -> list[bytes]:
    async def keys() -> list[bytes]:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            return await redis.keys("ratelimit:guest:*")
        finally:
            await redis.aclose()

    return asyncio.run(keys())


def _sms_code(client: TestClient, instance: str = INSTANCE, phone: str = "+77010000042") -> int:
    return client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": instance},
        json={"phone": phone},
    ).status_code


def test_the_sixty_first_request_in_a_minute_from_one_instance_is_rate_limited(
    client: TestClient,
) -> None:
    outcomes = []
    for _ in range(60):
        response = client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": INSTANCE},
            json={"phone": "+77010000042"},
        )
        outcomes.append(
            "sent" if response.status_code == 202 else response.json()["details"]["error_code"]
        )

    rejected = client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": INSTANCE, "Accept-Language": "en"},
        json={"phone": "+77010000042"},
    )

    # The first sends a code; the next 59 are within the resend interval, still counted.
    assert outcomes == ["sent"] + ["OTP_RESEND_TOO_EARLY"] * 59
    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert body["message"] == "Too many requests. Try again later"
    assert "retry_at" in body["details"]


@contextmanager
def _peer(client: TestClient, ip: str) -> Iterator[None]:
    """Send the client's requests from `ip` (the ASGI `client` address)."""
    transport: Any = client._transport
    original = transport.client
    transport.client = (ip, 5000)
    try:
        yield
    finally:
        transport.client = original


def test_the_instance_counter_is_independent_of_the_ip(client: TestClient) -> None:
    for index in range(60):
        with _peer(client, f"192.0.2.{index + 1}"):
            assert _sms_code(client) in (202, 429)

    with _peer(client, "198.51.100.7"):
        rejected = client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": INSTANCE},
            json={"phone": "+77010000042"},
        )
        other_instance = _sms_code(client, instance="synthetic-instance-0002", phone="+77010000099")

    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert other_instance == 202


def test_the_ip_counter_is_independent_of_the_instance(client: TestClient) -> None:
    for index in range(60):
        assert _sms_code(client, instance=f"synthetic-instance-{index:04d}") in (202, 429)

    rejected = client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": "synthetic-instance-fresh"},
        json={"phone": "+77010000042"},
    )
    with _peer(client, "198.51.100.8"):
        other_ip = client.post(
            "/v1/auth/sms-code",
            headers={"X-Client-Instance": "synthetic-instance-fresh"},
            json={"phone": "+77010000099"},
        )

    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert other_ip.status_code == 202


def test_refresh_is_limited_by_ip(integration_client: TestClient) -> None:
    statuses = [
        integration_client.post(
            "/v1/auth/refresh",
            headers={"X-Client-Instance": f"synthetic-instance-{index:04d}"},
            json={"refresh_token": "synthetic-unknown-token"},
        ).status_code
        for index in range(60)
    ]

    rejected = integration_client.post(
        "/v1/auth/refresh", json={"refresh_token": "synthetic-unknown-token"}
    )

    assert statuses == [401] * 60
    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")


def test_every_served_auth_guest_operation_declares_the_guest_limit(
    integration_client: TestClient,
) -> None:
    application: FastAPI = integration_client.app  # type: ignore[assignment]
    served = {
        route.operation_id: route
        for route in iter_route_contexts(list(application.routes))
        if isinstance(route.original_route, APIRoute) and route.operation_id in GUEST_OPERATIONS
    }

    assert "auth_request_sms_code" in served
    assert "auth_refresh_token" in served
    assert "admin_auth_sign_in" in served
    assert "admin_auth_set_up_password" in served
    for operation_id, route in served.items():
        limits = [
            dependency.call
            for dependency in route.dependant.dependencies
            if isinstance(dependency.call, GuestRateLimit)
        ]
        assert len(limits) == 1, operation_id
        assert limits[0].by_instance is GUEST_OPERATIONS[operation_id], operation_id
