from typing import Any

from httpx import Response

from app.common.responses.error_response import ErrorResponse

# Mirrors ErrorResponse / ErrorDetails of the contract's components/common.yaml.
CONTRACT_ERROR_RESPONSE_FIELDS = frozenset({"message", "code", "details"})
CONTRACT_ERROR_DETAILS_REQUIRED_FIELDS = frozenset({"type", "status_code", "error_code"})
CONTRACT_ERROR_DETAILS_CONTEXT_FIELDS = frozenset(
    {
        "field_errors",
        "retry_at",
        "blocked_until",
        "offer",
        "attempts_left",
        "deletion_due_on",
        "status_reason",
        "appeal_case_id",
        "rule_reference",
        "joined_count",
    }
)
CONTRACT_ERROR_DETAILS_FIELDS = (
    CONTRACT_ERROR_DETAILS_REQUIRED_FIELDS | CONTRACT_ERROR_DETAILS_CONTEXT_FIELDS
)
CONTRACT_FIELD_ERROR_FIELDS = frozenset({"field_name", "message"})


def assert_error_body(body: Any, *, status: int, error_code: str) -> dict[str, Any]:
    """Assert that a body is the contract's closed ErrorResponse and return it."""
    assert isinstance(body, dict)
    assert set(body) == CONTRACT_ERROR_RESPONSE_FIELDS
    details = body["details"]
    assert CONTRACT_ERROR_DETAILS_REQUIRED_FIELDS <= set(details) <= CONTRACT_ERROR_DETAILS_FIELDS
    assert None not in details.values(), "absent context fields are omitted, not null"
    for field_error in details.get("field_errors", []):
        assert set(field_error) == CONTRACT_FIELD_ERROR_FIELDS
    ErrorResponse.model_validate(body)
    assert isinstance(body["message"], str) and body["message"]
    assert body["message"] != error_code.lower(), "the message key must be translated"
    assert body["code"] == status
    assert details["status_code"] == status
    assert details["error_code"] == error_code
    return body


def assert_error_response(response: Response, *, status: int, error_code: str) -> dict[str, Any]:
    assert response.status_code == status
    return assert_error_body(response.json(), status=status, error_code=error_code)
