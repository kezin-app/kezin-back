import logging
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.common.exceptions.handlers import ErrorBoundary
from app.common.localization.locale_resolver import locale_from_request
from app.common.localization.service import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    reset_locale,
    set_locale,
)
from app.common.responses.error_response import ErrorResponse
from app.core.logging import reset_request_id, set_request_id

_HTTP_VALIDATION_REF = "#/components/schemas/HTTPValidationError"
logger = logging.getLogger(__name__)


_MAX_CONTENT_LENGTH_DIGITS = 18

# Paths whose request log line carries no client address: anonymous analytics ingest must not be
# linkable to a source (BRQ-14 R10, AC10; analytics story 22-2).
ANONYMOUS_REQUEST_PATHS = frozenset({"/v1/analytics/events"})


class _RequestBodyTooLargeError(HTTPException):
    """Raised from `receive` to stop the application from reading further."""

    def __init__(self) -> None:
        super().__init__(status_code=413)


class RequestBodyLimitMiddleware:
    """Rejects a request body above the limit with 413, declared or streamed.

    A declared `Content-Length` above the limit (or one that cannot be parsed) is answered before
    the body is read. A streamed body is counted while the application reads it; the read that
    crosses the limit raises so nothing more is read, and this middleware answers itself unless
    the response has already started.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_body_bytes: int,
        payload_too_large_response: Callable[[], Response],
    ) -> None:
        self._app = app
        self._max_body_bytes = max_body_bytes
        self._payload_too_large_response = payload_too_large_response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        declared_length = Headers(scope=scope).get("content-length")
        if declared_length is not None and self._declares_too_large(declared_length):
            self._log_rejection(scope, "declared", declared_length[:32])
            await self._payload_too_large_response()(scope, receive, send)
            return

        received_bytes = 0
        limit_exceeded = False
        response_started = False

        async def receive_within_limit() -> Message:
            nonlocal received_bytes, limit_exceeded
            if limit_exceeded:
                raise _RequestBodyTooLargeError()
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self._max_body_bytes:
                    limit_exceeded = True
                    self._log_rejection(scope, "streamed", received_bytes)
                    raise _RequestBodyTooLargeError()
            return message

        async def send_unless_rejected(message: Message) -> None:
            nonlocal response_started
            if limit_exceeded and not response_started:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self._app(scope, receive_within_limit, send_unless_rejected)
        except Exception:
            if not limit_exceeded or response_started:
                raise
        if limit_exceeded and not response_started:
            await self._payload_too_large_response()(scope, receive, send)

    def _declares_too_large(self, declared_length: str) -> bool:
        value = declared_length.strip()
        if not (value.isascii() and value.isdecimal()):
            return True
        if len(value.lstrip("0")) > _MAX_CONTENT_LENGTH_DIGITS:
            return True
        return int(value) > self._max_body_bytes

    def _log_rejection(self, scope: Scope, source: str, size: object) -> None:
        logger.info(
            "request_body_too_large source=%s method=%s path=%s bytes=%r limit_bytes=%s",
            source,
            scope["method"],
            scope["path"],
            size,
            self._max_body_bytes,
        )


class UnhandledErrorMiddleware:
    """Answers an unhandled exception with the 500 contract response.

    It runs inside the request context and CORS middleware, so the response carries the request
    id and CORS headers and the log line has the request id.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        unhandled_error_response: Callable[[Request, Exception], Awaitable[Response]],
    ) -> None:
        self._app = app
        self._unhandled_error_response = unhandled_error_response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self._app(scope, receive, tracking_send)
        except Exception as exc:
            if response_started:
                raise
            response = await self._unhandled_error_response(Request(scope, receive), exc)
            await response(scope, receive, send)


def register_middlewares(
    app: FastAPI,
    *,
    cors_allowed_origins: list[str],
    cors_allow_credentials: bool,
    max_request_body_bytes: int,
    error_boundary: ErrorBoundary,
) -> None:
    # Added last = outermost: request context > CORS > unhandled errors > body limit.
    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=max_request_body_bytes,
        payload_too_large_response=lambda: error_boundary.error_response("PAYLOAD_TOO_LARGE"),
    )
    app.add_middleware(
        UnhandledErrorMiddleware,
        unhandled_error_response=error_boundary.unhandled_error,
    )
    if cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_allowed_origins,
            allow_credentials=cors_allow_credentials,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["x-request-id"],
        )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid4().hex
        request_id_token = set_request_id(request_id)
        locale_token = set_locale(locale_from_request(request))
        started_at = perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        finally:
            duration_ms = (perf_counter() - started_at) * 1000
            logger.info(
                "request_completed method=%s path=%s status_code=%s duration_ms=%.2f client=%s",
                request.method,
                request.url.path,
                status_code,
                duration_ms,
                _logged_client(request),
            )
            reset_locale(locale_token)
            reset_request_id(request_id_token)


def _logged_client(request: Request) -> str:
    if request.url.path.rstrip("/") in ANONYMOUS_REQUEST_PATHS or not request.client:
        return "-"
    return request.client.host


def _inject_error_response_schema(schema: dict[str, Any]) -> None:
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    error_schema = ErrorResponse.model_json_schema(ref_template="#/components/schemas/{model}")
    defs = error_schema.pop("$defs", None)
    if isinstance(defs, dict):
        for name, def_schema in defs.items():
            components[name] = def_schema
    components["ErrorResponse"] = error_schema


def _replace_http_validation_refs(obj: Any) -> None:
    if isinstance(obj, dict):
        if obj.get("$ref") == _HTTP_VALIDATION_REF:
            obj["$ref"] = "#/components/schemas/ErrorResponse"
        for value in obj.values():
            _replace_http_validation_refs(value)
    elif isinstance(obj, list):
        for item in obj:
            _replace_http_validation_refs(item)


def _strip_default_validation_models(schema: dict[str, Any]) -> None:
    components = schema.get("components", {}).get("schemas", {})
    if isinstance(components, dict):
        components.pop("HTTPValidationError", None)


def _normalize_422_descriptions(schema: dict[str, Any]) -> None:
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            response_422 = operation.get("responses", {}).get("422")
            if (
                isinstance(response_422, dict)
                and response_422.get("description") == "Validation Error"
            ):
                response_422["description"] = "Validation failed"


_NULL_SCHEMA = {"type": "null"}


def _normalize_nullable(node: Any) -> None:
    """Write Pydantic's nullable `anyOf: [X, {type: null}]` the way the contract does.

    A nullable scalar becomes `type: [T, "null"]` with X's keywords (an enum gains `null`, a
    `const` becomes `enum: [value, null]`), and a
    nullable reference becomes `oneOf: [{$ref}, {type: null}]`, so the contract check compares
    like with like (OpenAPI 3.1).
    """
    if isinstance(node, list):
        for item in node:
            _normalize_nullable(item)
        return
    if not isinstance(node, dict):
        return
    for value in node.values():
        _normalize_nullable(value)
    variants = node.get("anyOf")
    if not isinstance(variants, list) or len(variants) != 2 or _NULL_SCHEMA not in variants:
        return
    others = [variant for variant in variants if variant != _NULL_SCHEMA]
    if len(others) != 1 or not isinstance(others[0], dict):
        return
    other = others[0]
    if "$ref" in other:
        node["oneOf"] = [other, dict(_NULL_SCHEMA)]
        del node["anyOf"]
        return
    scalar_type = other.get("type")
    if not isinstance(scalar_type, str) or any(key in other for key in ("anyOf", "oneOf")):
        return
    del node["anyOf"]
    for key, value in other.items():
        node.setdefault(key, value)
    node["type"] = [scalar_type, "null"]
    if "const" in node:
        # `const` alone would reject null.
        node["enum"] = [node.pop("const"), None]
    elif isinstance(node.get("enum"), list) and None not in node["enum"]:
        node["enum"] = [*node["enum"], None]


def _inject_accept_language_parameter(schema: dict[str, Any]) -> None:
    supported = ", ".join(sorted(SUPPORTED_LOCALES))
    components = schema.setdefault("components", {}).setdefault("parameters", {})
    components["AcceptLanguage"] = {
        "name": "Accept-Language",
        "in": "header",
        "required": False,
        "description": (
            f"Preferred response language. Supported locales: {supported}. "
            f"Missing or unsupported: {DEFAULT_LOCALE}. "
            "Examples: `kk`, `ru`, `en`, `kk-KZ`, `ru-RU`, `en-US`, "
            "`ru;q=0.9,en;q=0.8`."
        ),
        "schema": {"type": "string", "default": DEFAULT_LOCALE, "example": "kk"},
    }
    for path_item in schema.get("paths", {}).values():
        if not isinstance(path_item, dict):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            parameters = operation.setdefault("parameters", [])
            if not isinstance(parameters, list):
                continue
            already_present = any(
                isinstance(param, dict)
                and param.get("name") == "Accept-Language"
                and param.get("in") == "header"
                for param in parameters
            )
            if not already_present:
                parameters.insert(0, {"$ref": "#/components/parameters/AcceptLanguage"})


def configure_openapi(app: FastAPI) -> None:
    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            openapi_version=app.openapi_version,
            description=app.description,
            routes=app.routes,
        )
        _inject_error_response_schema(openapi_schema)
        _inject_accept_language_parameter(openapi_schema)
        _replace_http_validation_refs(openapi_schema)
        _strip_default_validation_models(openapi_schema)
        _normalize_422_descriptions(openapi_schema)
        _normalize_nullable(openapi_schema)
        app.openapi_schema = openapi_schema
        return openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
