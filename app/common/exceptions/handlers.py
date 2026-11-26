import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from redis.exceptions import RedisError
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.common.exceptions.base import ApplicationError
from app.common.exceptions.registry import FRAMEWORK_HTTP_STATUS_CODES, ErrorRegistry
from app.common.idempotency.exceptions import IdempotentReplay
from app.common.idempotency.responses import stored_http_response
from app.common.localization.locale_resolver import locale_from_request
from app.common.localization.service import reset_locale, set_locale, translate
from app.common.responses.error_response import (
    ErrorDetails,
    ErrorPresentation,
    ErrorResponse,
    FieldError,
    error_response_content,
)
from app.core.logging import get_request_id

logger = logging.getLogger(__name__)

_VALIDATION_MESSAGE_KEYS = {
    "missing": "field_required",
    "value_error": "invalid_value",
    "string_type": "invalid_string",
    "string_too_short": "string_too_short",
    "string_too_long": "string_too_long",
    "string_pattern_mismatch": "invalid_format",
    "int_parsing": "invalid_integer",
    "int_type": "invalid_integer",
    "bool_parsing": "invalid_boolean",
    "bool_type": "invalid_boolean",
    "uuid_parsing": "invalid_uuid",
    "uuid_type": "invalid_uuid",
    "greater_than_equal": "value_too_small",
    "less_than_equal": "value_too_large",
    "url_parsing": "invalid_url",
}

_INTERNAL_ERROR = "INTERNAL_ERROR"
_UNPARSEABLE_BODY_FIELD_ERRORS = [{"field_name": "request", "message": "invalid_value"}]
_WARNING_HTTP_STATUSES = frozenset({401, 403})
_RESERVED_DETAIL_KEYS = frozenset({"status_code", "error_code"})
_BEARER_CHALLENGE = {"WWW-Authenticate": "Bearer"}


def _message_key(code: str) -> str:
    return code.lower()


def _localized_response(body: ErrorResponse) -> ErrorResponse:
    details = body.details
    if details.field_errors:
        details = details.model_copy(
            update={
                "field_errors": [
                    error.model_copy(update={"message": translate(error.message)})
                    for error in details.field_errors
                ],
            },
        )
    return body.model_copy(update={"message": translate(body.message), "details": details})


def _validation_field_errors(raw_errors: Sequence[Any]) -> list[FieldError]:
    out: list[FieldError] = []
    for err_any in raw_errors:
        if not isinstance(err_any, dict):
            continue
        loc = err_any.get("loc") or ()
        parts = [str(part) for part in loc if part != "body"]
        field_name = ".".join(parts) if parts else "request"
        raw_type = err_any.get("type")
        error_type = raw_type if isinstance(raw_type, str) else "value_error"
        out.append(
            FieldError(
                field_name=field_name,
                message=_VALIDATION_MESSAGE_KEYS.get(error_type, "invalid_value"),
            ),
        )
    return out


def _rejected_detail_keys(error: ValidationError) -> list[str]:
    return sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})


def _rate_limit_retry_at(request: Request, exc: RateLimitExceeded) -> datetime:
    """End of the exceeded window; falls back to now plus the limit's window."""
    window_seconds = exc.limit.limit.get_expiry() if exc.limit is not None else 0
    fallback = datetime.now(UTC) + timedelta(seconds=window_seconds)
    limiter = getattr(request.app.state, "limiter", None) if "app" in request.scope else None
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if limiter is None or not view_rate_limit:
        return fallback
    try:
        limit, limit_args = view_rate_limit
        reset_time = limiter.limiter.get_window_stats(limit, *limit_args)[0]
        return datetime.fromtimestamp(float(reset_time), UTC)
    except Exception:
        logger.warning(
            "rate_limit_window_unavailable method=%s path=%s request_id=%s",
            request.method,
            request.url.path,
            get_request_id(),
            exc_info=True,
        )
        return fallback


class ErrorBoundary:
    """Builds every non-2xx body from the closed error contract and the merged registry."""

    def __init__(self, registry: ErrorRegistry) -> None:
        self._registry = registry

    def error_response(
        self,
        code: str,
        *,
        presentation: ErrorPresentation = ErrorPresentation.SNACKBAR,
        context: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> JSONResponse:
        """Response for a registered code; raises for an unregistered code or forbidden context."""
        status_code = self._registry.status_of(code)
        if status_code is None:
            raise LookupError(code)
        details = ErrorDetails.model_validate(
            {
                "type": presentation.value,
                **(context or {}),
                "status_code": status_code,
                "error_code": code,
            }
        )
        body = _localized_response(
            ErrorResponse(message=_message_key(code), code=status_code, details=details),
        )
        response_headers = dict(_BEARER_CHALLENGE) if status_code == 401 else {}
        response_headers.update(headers or {})
        return JSONResponse(
            status_code=status_code,
            content=error_response_content(body),
            headers=response_headers or None,
        )

    def _internal_error_response(self) -> JSONResponse:
        return self.error_response(_INTERNAL_ERROR, presentation=ErrorPresentation.ALERT)

    async def application_error(self, request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, ApplicationError)
        status_code = self._registry.status_of(exc.code)
        if status_code is None:
            logger.error(
                "unregistered_error_code code=%s method=%s path=%s context=%r request_id=%s",
                exc.code,
                request.method,
                request.url.path,
                exc.log_context,
                get_request_id(),
                exc_info=exc,
            )
            return self._internal_error_response()
        # `status_code` and `error_code` are set by the boundary; details may hold context only.
        rejected_keys = sorted(_RESERVED_DETAIL_KEYS & exc.details.keys())
        response: JSONResponse | None = None
        if not rejected_keys:
            try:
                response = self.error_response(
                    exc.code,
                    presentation=exc.presentation,
                    context=exc.details,
                )
            except ValidationError as error:
                rejected_keys = _rejected_detail_keys(error)
        if response is None:
            logger.error(
                "rejected_error_details code=%s keys=%s method=%s path=%s context=%r request_id=%s",
                exc.code,
                rejected_keys,
                request.method,
                request.url.path,
                exc.log_context,
                get_request_id(),
                exc_info=exc,
            )
            return self._internal_error_response()
        cause = exc.__cause__
        level = exc.server_error_log_level if status_code >= 500 else exc.log_level
        logger.log(
            level,
            "application_error code=%s status_code=%s method=%s path=%s cause=%s context=%r "
            "request_id=%s",
            exc.code,
            status_code,
            request.method,
            request.url.path,
            type(cause).__name__ if cause else "-",
            exc.log_context,
            get_request_id(),
            exc_info=status_code >= 500 and level >= logging.ERROR,
        )
        return response

    async def http_error(self, request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)
        code = FRAMEWORK_HTTP_STATUS_CODES.get(exc.status_code)
        if code is None:
            logger.error(
                "unmapped_http_error status_code=%s method=%s path=%s request_id=%s",
                exc.status_code,
                request.method,
                request.url.path,
                get_request_id(),
            )
            return self._internal_error_response()
        answered_status = self._registry.status_of(code)
        if answered_status is not None and answered_status >= 500:
            log_level = logging.ERROR
        elif exc.status_code in _WARNING_HTTP_STATUSES:
            log_level = logging.WARNING
        else:
            log_level = logging.INFO
        logger.log(
            log_level,
            "http_error code=%s framework_status_code=%s status_code=%s method=%s path=%s "
            "request_id=%s",
            code,
            exc.status_code,
            answered_status,
            request.method,
            request.url.path,
            get_request_id(),
        )
        if exc.status_code == 400:
            return self.error_response(
                code,
                presentation=ErrorPresentation.INLINE,
                context={"field_errors": _UNPARSEABLE_BODY_FIELD_ERRORS},
            )
        return self.error_response(code, headers=exc.headers)

    async def validation_error(self, request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        field_errors = _validation_field_errors(exc.errors())
        logger.info(
            "validation_error method=%s path=%s fields=%s request_id=%s",
            request.method,
            request.url.path,
            [error.field_name for error in field_errors],
            get_request_id(),
        )
        return self.error_response(
            "VALIDATION_FAILED",
            presentation=ErrorPresentation.INLINE,
            context={"field_errors": field_errors},
        )

    async def rate_limit_error(self, request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RateLimitExceeded)
        logger.info(
            "rate_limit_exceeded method=%s path=%s limit=%s request_id=%s",
            request.method,
            request.url.path,
            exc.detail,
            get_request_id(),
        )
        return self.error_response(
            "RATE_LIMITED",
            context={"retry_at": _rate_limit_retry_at(request, exc)},
        )

    async def idempotent_replay(self, request: Request, exc: Exception) -> Response:
        assert isinstance(exc, IdempotentReplay)
        logger.info(
            "idempotent_replay scope=%s status_code=%s method=%s path=%s request_id=%s",
            exc.scope,
            exc.response.status_code,
            request.method,
            request.url.path,
            get_request_id(),
        )
        return stored_http_response(exc.response)

    async def dependency_error(self, request: Request, exc: Exception) -> JSONResponse:
        dependency = "redis" if isinstance(exc, RedisError) else "postgresql"
        logger.error(
            "dependency_unavailable dependency=%s method=%s path=%s request_id=%s",
            dependency,
            request.method,
            request.url.path,
            get_request_id(),
            exc_info=exc,
        )
        return self.error_response("DEPENDENCY_UNAVAILABLE", presentation=ErrorPresentation.ALERT)

    async def unhandled_error(self, request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled_server_error method=%s path=%s request_id=%s",
            request.method,
            request.url.path,
            get_request_id(),
            exc_info=exc,
        )
        # The server error boundary runs outside the request context middleware, so the
        # locale chosen for the request is resolved again here.
        locale_token = set_locale(locale_from_request(request))
        try:
            return self._internal_error_response()
        finally:
            reset_locale(locale_token)


def register_exception_handlers(app: FastAPI, registry: ErrorRegistry) -> ErrorBoundary:
    boundary = ErrorBoundary(registry)
    app.add_exception_handler(ApplicationError, boundary.application_error)
    app.add_exception_handler(RateLimitExceeded, boundary.rate_limit_error)
    app.add_exception_handler(IdempotentReplay, boundary.idempotent_replay)
    app.add_exception_handler(StarletteHTTPException, boundary.http_error)
    app.add_exception_handler(RequestValidationError, boundary.validation_error)
    app.add_exception_handler(RedisError, boundary.dependency_error)
    app.add_exception_handler(SQLAlchemyError, boundary.dependency_error)
    app.add_exception_handler(Exception, boundary.unhandled_error)
    return boundary
