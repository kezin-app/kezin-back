import asyncio
import json
import logging
from collections.abc import Generator
from typing import Any

import pytest
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from app.common.exceptions.base import (
    ApplicationError,
    DependencyUnavailableError,
    ForbiddenError,
    InvalidDependencyStateError,
    UnauthorizedError,
)
from app.common.exceptions.handlers import register_exception_handlers
from app.common.pagination.exceptions import InvalidSortKeyError
from app.core.error_registry import build_error_registry
from app.core.middleware import register_middlewares
from app.modules.auth.domain.exceptions import (
    InvalidPhoneNumberError,
    InvalidTokenError,
    OtpCodeInvalidError,
    SessionRevokedError,
    TokenExpiredError,
)
from app.modules.users.domain.exceptions import InvalidAvatarUploadError, UserNotFoundError
from tests.error_contract import assert_error_body, assert_error_response

HANDLERS_LOGGER = "app.common.exceptions.handlers"
ENGLISH = {"Accept-Language": "en"}
SECRET_TEXT = "synthetic-secret-connection-text"
BODY_LIMIT_BYTES = 1024
ORIGIN = "http://localhost:3000"


class Payload(BaseModel):
    name: str


def _raising_routes() -> dict[str, Exception]:
    return {
        "otp-code-invalid": OtpCodeInvalidError(attempts_left=2),
        "user-not-found": UserNotFoundError(),
        "invalid-phone-number": InvalidPhoneNumberError(),
        "invalid-avatar": InvalidAvatarUploadError("unsupported_content_type"),
        "invalid-sort-key": InvalidSortKeyError("password_hash", ["created_at"]),
        "unauthorized": UnauthorizedError(),
        "invalid-token": InvalidTokenError(),
        "token-expired": TokenExpiredError(),
        "session-revoked": SessionRevokedError(),
        "forbidden": ForbiddenError(),
        "dependency-unavailable": DependencyUnavailableError("redis"),
        "invalid-dependency-state": InvalidDependencyStateError("redis"),
        "otp-delivery-failed": ApplicationError("OTP_DELIVERY_FAILED"),
        "unregistered-code": ApplicationError("SOMETHING_NEW", log_context={"origin": "synthetic"}),
        "reserved-status-code": ApplicationError("USER_NOT_FOUND", {"status_code": 200}),
        "reserved-error-code": ApplicationError("USER_NOT_FOUND", {"error_code": "EVENT_FULL"}),
        "rejected-details": ApplicationError("USER_NOT_FOUND", {"internal_reason": SECRET_TEXT}),
        "rejected-value": ApplicationError("OTP_CODE_INVALID", {"attempts_left": -1}),
        "redis-failure": RedisConnectionError(SECRET_TEXT),
        "postgres-failure": OperationalError("SELECT 1", {}, Exception(SECRET_TEXT)),
        "unhandled": RuntimeError(SECRET_TEXT),
        "http-400": HTTPException(status_code=400, detail=SECRET_TEXT),
        "http-401": HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"}),
        "http-403": HTTPException(status_code=403),
        "http-409": HTTPException(status_code=409, detail={"message": SECRET_TEXT}),
        "http-418": HTTPException(status_code=418, detail=SECRET_TEXT),
        "http-429": HTTPException(status_code=429),
        "http-503": HTTPException(status_code=503),
    }


def _application(cors_allowed_origins: list[str] | None = None) -> FastAPI:
    application = FastAPI()
    boundary = register_exception_handlers(application, build_error_registry())
    register_middlewares(
        application,
        cors_allowed_origins=cors_allowed_origins or [],
        cors_allow_credentials=False,
        max_request_body_bytes=BODY_LIMIT_BYTES,
        error_boundary=boundary,
    )

    def add_raising_route(name: str, error: Exception) -> None:
        @application.get(f"/raise/{name}")
        async def raise_error() -> None:
            raise error

    for name, error in _raising_routes().items():
        add_raising_route(name, error)

    @application.post("/payloads")
    async def create_payload(payload: Payload) -> Payload:
        return payload

    @application.get("/pages")
    async def list_pages(limit: int = 20) -> dict[str, int]:
        return {"limit": limit}

    @application.post("/forms")
    async def submit_form(name: str = Form(...)) -> dict[str, str]:
        return {"name": name}

    return application


@pytest.fixture()
def client() -> TestClient:
    return TestClient(_application(), raise_server_exceptions=False)


@pytest.fixture()
def handler_logs(caplog: pytest.LogCaptureFixture) -> Generator[pytest.LogCaptureFixture]:
    with caplog.at_level(logging.INFO, logger=HANDLERS_LOGGER):
        yield caplog


def _handler_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == HANDLERS_LOGGER]


def _assert_nothing_internal_leaks(response_text: str) -> None:
    assert SECRET_TEXT not in response_text
    assert "message_key" not in response_text


@pytest.mark.parametrize(
    ("route", "status", "error_code", "log_level"),
    [
        ("otp-code-invalid", 400, "OTP_CODE_INVALID", logging.WARNING),
        ("user-not-found", 404, "USER_NOT_FOUND", logging.WARNING),
        ("invalid-phone-number", 422, "INVALID_PHONE_NUMBER", logging.WARNING),
        ("invalid-avatar", 400, "INVALID_AVATAR_UPLOAD", logging.WARNING),
        ("invalid-sort-key", 422, "INVALID_SORT_KEY", logging.INFO),
        ("unauthorized", 401, "INVALID_TOKEN", logging.WARNING),
        ("invalid-token", 401, "INVALID_TOKEN", logging.WARNING),
        ("token-expired", 401, "TOKEN_EXPIRED", logging.WARNING),
        ("session-revoked", 401, "SESSION_REVOKED", logging.WARNING),
        ("forbidden", 403, "FORBIDDEN", logging.WARNING),
        ("dependency-unavailable", 503, "DEPENDENCY_UNAVAILABLE", logging.ERROR),
        ("invalid-dependency-state", 503, "DEPENDENCY_UNAVAILABLE", logging.ERROR),
        ("otp-delivery-failed", 503, "OTP_DELIVERY_FAILED", logging.ERROR),
    ],
)
def test_registered_application_error_uses_its_registered_status(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    status: int,
    error_code: str,
    log_level: int,
) -> None:
    response = client.get(f"/raise/{route}")

    assert_error_response(response, status=status, error_code=error_code)
    records = _handler_records(handler_logs)
    assert len(records) == 1
    assert records[0].levelno == log_level
    assert f"code={error_code} status_code={status}" in records[0].getMessage()


def test_application_error_carries_typed_context(client: TestClient) -> None:
    body = assert_error_response(
        client.get("/raise/otp-code-invalid", headers=ENGLISH),
        status=400,
        error_code="OTP_CODE_INVALID",
    )

    assert body == {
        "message": "Wrong code. Try again",
        "code": 400,
        "details": {
            "type": "inline",
            "status_code": 400,
            "error_code": "OTP_CODE_INVALID",
            "attempts_left": 2,
            "field_errors": [{"field_name": "code", "message": "Wrong code. Try again"}],
        },
    }


def test_application_error_localizes_its_field_errors(client: TestClient) -> None:
    body = assert_error_response(
        client.get("/raise/invalid-phone-number"),
        status=422,
        error_code="INVALID_PHONE_NUMBER",
    )

    message = "Введите номер в международном формате, например +77011234567"
    assert body == {
        "message": message,
        "code": 422,
        "details": {
            "type": "inline",
            "status_code": 422,
            "error_code": "INVALID_PHONE_NUMBER",
            "field_errors": [{"field_name": "phone", "message": message}],
        },
    }


@pytest.mark.parametrize(
    ("route", "logged_context"),
    [
        ("invalid-sort-key", ["password_hash", "created_at"]),
        ("invalid-avatar", ["unsupported_content_type"]),
        ("dependency-unavailable", ["'dependency': 'redis'"]),
        ("invalid-dependency-state", ["'dependency': 'redis'", "invalid_state"]),
    ],
)
def test_diagnostic_context_stays_in_the_log(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    logged_context: list[str],
) -> None:
    response = client.get(f"/raise/{route}")

    assert response.status_code < 500 or response.status_code == 503
    log_message = _handler_records(handler_logs)[0].getMessage()
    for value in logged_context:
        assert value in log_message
        assert value not in response.text


def test_unregistered_code_returns_internal_error_and_logs_the_code(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.get("/raise/unregistered-code")

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert "SOMETHING_NEW" not in response.text
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert "code=SOMETHING_NEW" in records[0].getMessage()
    assert "'origin': 'synthetic'" in records[0].getMessage()
    assert records[0].exc_info is not None
    assert records[0].exc_info[0] is ApplicationError


@pytest.mark.parametrize(
    ("route", "error_code", "rejected_key"),
    [
        ("rejected-details", "USER_NOT_FOUND", "internal_reason"),
        ("rejected-value", "OTP_CODE_INVALID", "attempts_left"),
    ],
)
def test_details_the_closed_model_rejects_return_internal_error(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    error_code: str,
    rejected_key: str,
) -> None:
    response = client.get(f"/raise/{route}")

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    _assert_nothing_internal_leaks(response.text)
    assert rejected_key not in response.text
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert f"code={error_code}" in records[0].getMessage()
    assert rejected_key in records[0].getMessage()
    assert SECRET_TEXT not in records[0].getMessage()
    assert records[0].exc_info is not None
    assert records[0].exc_info[0] is ApplicationError


@pytest.mark.parametrize(
    ("route", "reserved_key"),
    [("reserved-status-code", "status_code"), ("reserved-error-code", "error_code")],
)
def test_details_that_set_a_boundary_owned_field_return_internal_error(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    reserved_key: str,
) -> None:
    response = client.get(f"/raise/{route}")

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert "EVENT_FULL" not in response.text
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert f"code=USER_NOT_FOUND keys=['{reserved_key}']" in records[0].getMessage()


def test_unhandled_exception_returns_internal_error_alert_with_traceback_in_the_log(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.get(
        "/raise/unhandled",
        headers={"x-request-id": "synthetic-request-id", **ENGLISH},
    )

    body = assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert response.headers["x-request-id"] == "synthetic-request-id"
    assert body["details"]["type"] == "alert"
    assert body["message"] == "Something went wrong. Try again later"
    _assert_nothing_internal_leaks(response.text)
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert records[0].exc_info is not None
    assert records[0].exc_info[0] is RuntimeError
    assert "request_id=synthetic-request-id" in records[0].getMessage()


def test_unhandled_exception_response_carries_cors_headers() -> None:
    client = TestClient(_application([ORIGIN]), raise_server_exceptions=False)

    response = client.get("/raise/unhandled", headers={"Origin": ORIGIN})

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["x-request-id"]


def test_unauthorized_response_carries_the_bearer_challenge(client: TestClient) -> None:
    response = client.get("/raise/unauthorized")

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("route", "dependency"),
    [("redis-failure", "redis"), ("postgres-failure", "postgresql")],
)
def test_dependency_failure_returns_dependency_unavailable_and_names_the_dependency(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    dependency: str,
) -> None:
    response = client.get(f"/raise/{route}", headers=ENGLISH)

    body = assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert body["details"]["type"] == "alert"
    assert body["message"] == "A required service is temporarily unavailable"
    _assert_nothing_internal_leaks(response.text)
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert f"dependency={dependency}" in records[0].getMessage()


def test_unknown_path_returns_route_not_found(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.get("/nope")

    body = assert_error_response(response, status=404, error_code="ROUTE_NOT_FOUND")
    assert body["message"] == "Не найдено"
    assert [record.levelno for record in _handler_records(handler_logs)] == [logging.INFO]


def test_wrong_method_returns_method_not_allowed(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.delete("/payloads")

    assert_error_response(response, status=405, error_code="METHOD_NOT_ALLOWED")
    assert response.headers["allow"] == "POST"
    assert [record.levelno for record in _handler_records(handler_logs)] == [logging.INFO]


@pytest.mark.parametrize(
    ("route", "status", "error_code", "log_level"),
    [
        ("http-401", 401, "INVALID_TOKEN", logging.WARNING),
        ("http-403", 403, "FORBIDDEN", logging.WARNING),
        ("http-429", 429, "RATE_LIMITED", logging.INFO),
        ("http-503", 503, "DEPENDENCY_UNAVAILABLE", logging.ERROR),
    ],
)
def test_framework_http_error_maps_by_status(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
    status: int,
    error_code: str,
    log_level: int,
) -> None:
    response = client.get(f"/raise/{route}")

    assert_error_response(response, status=status, error_code=error_code)
    assert [record.levelno for record in _handler_records(handler_logs)] == [log_level]


def test_framework_http_error_keeps_its_headers(client: TestClient) -> None:
    response = client.get("/raise/http-401")

    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("route", ["http-409", "http-418"])
def test_framework_http_error_with_unmapped_status_returns_internal_error(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
    route: str,
) -> None:
    response = client.get(f"/raise/{route}")

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    _assert_nothing_internal_leaks(response.text)
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.ERROR]
    assert f"status_code={route.removeprefix('http-')}" in records[0].getMessage()


def test_framework_bad_request_is_answered_as_validation_failed(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.get("/raise/http-400")

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    _assert_nothing_internal_leaks(response.text)
    log_message = _handler_records(handler_logs)[0].getMessage()
    assert "framework_status_code=400 status_code=422" in log_message


def test_unparseable_form_body_returns_validation_failed(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.post(
        "/forms",
        content=b"this is not a multipart body",
        headers={"Content-Type": "multipart/form-data; boundary=synthetic", **ENGLISH},
    )

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert body["details"]["type"] == "inline"
    assert body["details"]["field_errors"] == [
        {"field_name": "request", "message": "Invalid value"}
    ]
    assert [record.levelno for record in _handler_records(handler_logs)] == [logging.INFO]


def test_invalid_body_returns_validation_failed_with_localized_field_errors(
    client: TestClient,
    handler_logs: pytest.LogCaptureFixture,
) -> None:
    response = client.post("/payloads", json={"name": 7, "ignored": SECRET_TEXT})

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert body == {
        "message": "Ошибка валидации",
        "code": 422,
        "details": {
            "type": "inline",
            "status_code": 422,
            "error_code": "VALIDATION_FAILED",
            "field_errors": [{"field_name": "name", "message": "Недопустимое текстовое значение"}],
        },
    }
    records = _handler_records(handler_logs)
    assert [record.levelno for record in records] == [logging.INFO]
    assert "fields=['name']" in records[0].getMessage()
    assert SECRET_TEXT not in records[0].getMessage()


def test_invalid_query_returns_validation_failed(client: TestClient) -> None:
    response = client.get("/pages", params={"limit": "many"}, headers=ENGLISH)

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert body["details"]["field_errors"] == [
        {"field_name": "query.limit", "message": "Invalid number"}
    ]


def test_malformed_json_returns_validation_failed(client: TestClient) -> None:
    response = client.post(
        "/payloads",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({}, "Пользователь не найден"),
        ({"Accept-Language": "fr"}, "Пользователь не найден"),
        ({"Accept-Language": "fr-FR,de;q=0.8"}, "Пользователь не найден"),
        ({"Accept-Language": "ru-RU"}, "Пользователь не найден"),
        ({"Accept-Language": "kk"}, "Пайдаланушы табылмады"),
        ({"Accept-Language": "en-US"}, "User not found"),
        ({"Accept-Language": "fr;q=0.9,en;q=0.8"}, "User not found"),
    ],
)
def test_error_message_follows_accept_language_with_russian_fallback(
    client: TestClient,
    headers: dict[str, str],
    message: str,
) -> None:
    response = client.get("/raise/user-not-found", headers=headers)

    body = assert_error_response(response, status=404, error_code="USER_NOT_FOUND")
    assert body["message"] == message


def _chunks(total_bytes: int) -> Generator[bytes]:
    for _ in range(total_bytes // 256):
        yield b"x" * 256


def test_declared_body_above_the_limit_returns_payload_too_large(client: TestClient) -> None:
    response = client.post(
        "/payloads",
        content=b"x" * 2048,
        headers={"Content-Type": "application/json", **ENGLISH},
    )

    body = assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")
    assert body["message"] == "The request is too large"
    assert response.headers["x-request-id"]


def test_streamed_body_above_the_limit_returns_payload_too_large_and_stops_reading() -> None:
    application = _application()
    chunks = [b"x" * 256] * 32
    delivered_chunks = 0
    sent_messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal delivered_chunks
        if delivered_chunks == len(chunks):
            return {"type": "http.disconnect"}
        delivered_chunks += 1
        return {
            "type": "http.request",
            "body": chunks[delivered_chunks - 1],
            "more_body": delivered_chunks < len(chunks),
        }

    async def send(message: dict[str, Any]) -> None:
        sent_messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/payloads",
        "raw_path": b"/payloads",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"content-type", b"application/json"),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    asyncio.run(application(scope, receive, send))

    response_start = next(m for m in sent_messages if m["type"] == "http.response.start")
    response_body = b"".join(
        m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"
    )
    assert response_start["status"] == 413
    assert_error_body(json.loads(response_body), status=413, error_code="PAYLOAD_TOO_LARGE")
    assert delivered_chunks == 5


def test_streamed_body_without_content_length_above_the_limit_returns_payload_too_large(
    client: TestClient,
) -> None:
    response = client.post(
        "/payloads",
        content=_chunks(8192),
        headers={"Content-Type": "application/json"},
    )

    assert "content-length" not in response.request.headers
    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")


def test_streamed_multipart_body_above_the_limit_returns_payload_too_large(
    client: TestClient,
) -> None:
    response = client.post(
        "/forms",
        content=_chunks(8192),
        headers={"Content-Type": "multipart/form-data; boundary=synthetic"},
    )

    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")


def test_body_within_the_limit_is_accepted(client: TestClient) -> None:
    response = client.post("/payloads", json={"name": "x" * 512})

    assert response.status_code == 200


def _json_body(total_bytes: int) -> bytes:
    envelope = b'{"name":""}'
    return b'{"name":"' + b"x" * (total_bytes - len(envelope)) + b'"}'


def _in_pieces(body: bytes) -> Generator[bytes]:
    for start in range(0, len(body), 100):
        yield body[start : start + 100]


@pytest.mark.parametrize("streamed", [False, True])
def test_body_exactly_at_the_limit_is_accepted(client: TestClient, streamed: bool) -> None:
    body = _json_body(BODY_LIMIT_BYTES)

    response = client.post(
        "/payloads",
        content=_in_pieces(body) if streamed else body,
        headers={"Content-Type": "application/json"},
    )

    assert len(body) == BODY_LIMIT_BYTES
    assert ("content-length" in response.request.headers) is not streamed
    assert response.status_code == 200


@pytest.mark.parametrize("streamed", [False, True])
def test_body_one_byte_over_the_limit_returns_payload_too_large(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    streamed: bool,
) -> None:
    body = _json_body(BODY_LIMIT_BYTES + 1)

    with caplog.at_level(logging.INFO, logger="app.core.middleware"):
        response = client.post(
            "/payloads",
            content=_in_pieces(body) if streamed else body,
            headers={"Content-Type": "application/json"},
        )

    assert ("content-length" in response.request.headers) is not streamed
    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")
    source = "streamed" if streamed else "declared"
    rejections = [r.getMessage() for r in caplog.records if "request_body_too_large" in r.message]
    assert len(rejections) == 1
    assert f"source={source}" in rejections[0]
    assert f"limit_bytes={BODY_LIMIT_BYTES}" in rejections[0]


def _asgi_post(application: Any, headers: list[tuple[bytes, bytes]], body: bytes) -> int:
    sent_messages: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent_messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/payloads",
        "raw_path": b"/payloads",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json"), *headers],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    asyncio.run(application(scope, receive, send))
    response_body = b"".join(
        m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"
    )
    status = next(m["status"] for m in sent_messages if m["type"] == "http.response.start")
    if status >= 400:
        assert_error_body(json.loads(response_body), status=status, error_code="PAYLOAD_TOO_LARGE")
    return int(status)


@pytest.mark.parametrize(
    "content_length",
    [b"not-a-number", b"-1", b"1e3", b"", b"9" * 5000, b"\xd9\xa1\xd9\xa2"],
)
def test_unparseable_or_absurd_content_length_returns_payload_too_large(
    content_length: bytes,
) -> None:
    status = _asgi_post(_application(), [(b"content-length", content_length)], b'{"name":"x"}')

    assert status == 413


def test_zero_padded_content_length_within_the_limit_is_accepted() -> None:
    body = b'{"name":"x"}'
    declared = str(len(body)).zfill(40).encode()

    assert _asgi_post(_application(), [(b"content-length", declared)], body) == 200


def test_streamed_rejection_is_answered_even_when_the_application_swallows_the_read_error() -> None:
    application = _application()

    @application.post("/swallowing")
    async def swallowing(request: Request) -> dict[str, str]:
        try:
            await request.body()
        except Exception:
            return {"status": "swallowed"}
        return {"status": "read"}

    response = TestClient(application).post("/swallowing", content=_chunks(8192))

    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")
