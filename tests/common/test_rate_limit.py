from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.common.exceptions.handlers import register_exception_handlers
from app.core.error_registry import build_error_registry
from app.core.security import limiter
from tests.error_contract import assert_error_response


@pytest.fixture()
def clean_limiter() -> Generator[None]:
    limiter.reset()
    yield
    limiter.reset()


def _create_limited_app(*, with_limiter_state: bool = True) -> FastAPI:
    application = FastAPI()
    if with_limiter_state:
        application.state.limiter = limiter
    register_exception_handlers(application, build_error_registry())

    @application.get("/limited")
    @limiter.limit("2/minute")
    async def limited(request: Request) -> dict[str, str]:
        return {"status": "ok"}

    return application


def test_request_over_the_limit_returns_rate_limited_with_the_end_of_the_window(
    clean_limiter: None,
) -> None:
    client = TestClient(_create_limited_app())
    started_at = datetime.now(UTC)

    allowed = [client.get("/limited").status_code for _ in range(2)]
    rejected = client.get("/limited")

    assert allowed == [200, 200]
    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    retry_at = datetime.fromisoformat(body["details"].pop("retry_at"))
    assert body == {
        "message": "Слишком много запросов. Попробуйте позже",
        "code": 429,
        "details": {"type": "snackbar", "status_code": 429, "error_code": "RATE_LIMITED"},
    }
    assert retry_at.tzinfo is not None
    assert started_at < retry_at <= datetime.now(UTC) + timedelta(seconds=61)


def test_retry_at_falls_back_to_now_plus_the_window_without_window_statistics(
    clean_limiter: None,
) -> None:
    client = TestClient(_create_limited_app(with_limiter_state=False))

    for _ in range(2):
        client.get("/limited")
    before = datetime.now(UTC)
    rejected = client.get("/limited")

    body = assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    retry_at = datetime.fromisoformat(body["details"]["retry_at"])
    assert before + timedelta(seconds=59) <= retry_at <= datetime.now(UTC) + timedelta(seconds=60)
