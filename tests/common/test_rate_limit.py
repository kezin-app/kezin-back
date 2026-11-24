from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.common.exceptions.handlers import register_exception_handlers
from app.core.security import limiter


@pytest.fixture()
def clean_limiter() -> Generator[None]:
    limiter.reset()
    yield
    limiter.reset()


def _create_limited_app() -> FastAPI:
    application = FastAPI()
    application.state.limiter = limiter
    register_exception_handlers(application)

    @application.get("/limited")
    @limiter.limit("2/minute")
    async def limited(request: Request) -> dict[str, str]:
        return {"status": "ok"}

    return application


def test_request_over_the_limit_returns_shared_error_response(clean_limiter: None) -> None:
    client = TestClient(_create_limited_app())

    allowed = [client.get("/limited").status_code for _ in range(2)]
    rejected = client.get("/limited")

    assert allowed == [200, 200]
    assert rejected.status_code == 429
    assert rejected.json() == {
        "message": "Too many attempts",
        "code": 429,
        "details": {
            "type": "snackbar",
            "field_errors": None,
            "status_code": 429,
        },
    }
