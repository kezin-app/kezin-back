from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

ERROR_CODE_PATTERN = r"^[A-Z][A-Z0-9_]*$"


class ErrorPresentation(Enum):
    SNACKBAR = "snackbar"
    BANNER = "banner"
    INLINE = "inline"
    ALERT = "alert"
    FULL_SCREEN = "full_screen"
    SILENT = "silent"


class ErrorOffer(Enum):
    JOIN_WAITLIST = "join_waitlist"
    SIGN_IN_WITH_PROVIDER = "sign_in_with_provider"
    OPEN_SETTINGS = "open_settings"
    UPDATE_APP = "update_app"


class FieldError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_name: str
    message: str = Field(..., description="Localized display message")


class ErrorDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: ErrorPresentation = Field(..., description="How the client presents the error")
    status_code: int = Field(..., description="HTTP status code")
    error_code: str = Field(
        ...,
        pattern=ERROR_CODE_PATTERN,
        description="Stable error code. Clients branch on this, never on message",
    )
    field_errors: list[FieldError] | None = Field(
        default=None,
        description="Validation errors related to specific request fields",
    )
    retry_at: datetime | None = Field(
        default=None,
        description="When the action may be retried",
    )
    blocked_until: datetime | None = Field(
        default=None,
        description="End of a suspension or block",
    )
    # Inline enum, as in the contract's ErrorDetails (it has no ErrorOffer component).
    offer: Annotated[
        ErrorOffer | None,
        WithJsonSchema(
            {
                "type": ["string", "null"],
                "enum": [*(offer.value for offer in ErrorOffer), None],
            }
        ),
    ] = Field(
        default=None,
        description="Alternative the client should offer",
    )
    attempts_left: int | None = Field(
        default=None,
        ge=0,
        description="Attempts left after a wrong code",
    )
    deletion_due_on: date | None = Field(
        default=None,
        description="Date the account will be deleted",
    )
    status_reason: str | None = Field(
        default=None,
        description="Localized reason of a suspension or ban",
    )
    appeal_case_id: UUID | None = Field(
        default=None,
        description=(
            "Moderation decision the user can appeal from this error: the subject_id of an "
            "appeal with subject_type moderation_decision"
        ),
    )
    rule_reference: str | None = Field(
        default=None,
        description="Rule cited by a content refusal",
    )
    joined_count: int | None = Field(
        default=None,
        ge=0,
        description="Current joined count",
    )


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., description="Localized display message")
    code: int = Field(..., description="HTTP status code")
    details: ErrorDetails = Field(..., description="Structured error context")


def error_response_content(body: ErrorResponse) -> dict[str, Any]:
    """Serialize an error body; absent optional context fields are omitted."""
    return body.model_dump(mode="json", exclude_none=True)
