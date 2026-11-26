from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.common.exceptions.handlers import register_exception_handlers
from app.core.error_registry import build_error_registry
from app.core.middleware import register_middlewares
from tests.error_contract import assert_error_response


def _application(cors_allowed_origins: list[str]) -> FastAPI:
    app = FastAPI()
    boundary = register_exception_handlers(app, build_error_registry())
    register_middlewares(
        app,
        cors_allowed_origins=cors_allowed_origins,
        cors_allow_credentials=False,
        max_request_body_bytes=1024,
        error_boundary=boundary,
    )
    return app


def test_cors_preflight_allows_configured_origin() -> None:
    app = _application(["http://localhost:3000"])

    response = TestClient(app).options(
        "/v1/auth/sms-code",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_is_not_enabled_without_configured_origins() -> None:
    app = _application([])

    response = TestClient(app).options(
        "/v1/auth/sms-code",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert "access-control-allow-origin" not in response.headers


def test_rejected_oversized_request_still_carries_cors_headers() -> None:
    app = _application(["http://localhost:3000"])

    response = TestClient(app).post(
        "/v1/users/me/avatar",
        content=b"x" * 2048,
        headers={"Origin": "http://localhost:3000"},
    )

    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
