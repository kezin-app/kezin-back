from datetime import datetime
from uuid import UUID

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class EventNotFoundError(ApplicationError):
    """The event does not exist or the viewer may not see it; the reason is never revealed."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")


class CityInvalidError(ApplicationError):
    """`city_id` is not an active catalog city."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "CITY_INVALID", {"field_errors": [{"field_name": "city_id", "message": "city_invalid"}]}
        )


class SearchQueryTooShortError(ApplicationError):
    """The search text has fewer than 2 characters once trimmed (BRQ-03 S4.2)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "SEARCH_QUERY_TOO_SHORT",
            {"field_errors": [{"field_name": "q", "message": "search_query_too_short"}]},
        )


def _field_error(field_name: str, code: str) -> dict[str, list[dict[str, str]]]:
    return {"field_errors": [{"field_name": field_name, "message": code.lower()}]}


class PhoneVerificationRequiredError(ApplicationError):
    """The organizer has no verified phone (PHONE_VERIFICATION_REQUIRED; BRQ-04 R1)."""

    def __init__(self) -> None:
        super().__init__("PHONE_VERIFICATION_REQUIRED")


class OrganizerAcknowledgmentRequiredError(ApplicationError):
    """The Organizer Terms of the current version are not accepted (BRQ-04 4.3)."""

    def __init__(self) -> None:
        super().__init__("ORGANIZER_ACKNOWLEDGMENT_REQUIRED")


class OrganizingRestrictedError(ApplicationError):
    """A moderation restriction blocks public event creation (BRQ-04 R1, A24)."""

    def __init__(self, *, blocked_until: datetime | None, appeal_case_id: UUID) -> None:
        details: dict[str, object] = {"appeal_case_id": appeal_case_id}
        if blocked_until is not None:
            details["blocked_until"] = blocked_until
        super().__init__("ORGANIZING_RESTRICTED", details)


class EventEndBeforeStartError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("EVENT_END_BEFORE_START", _field_error("end_at", "EVENT_END_BEFORE_START"))


class EventStartInPastError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("EVENT_START_IN_PAST", _field_error("start_at", "EVENT_START_IN_PAST"))


class EventLocationInvalidError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_LOCATION_INVALID", _field_error("location", "EVENT_LOCATION_INVALID")
        )


class EventPlaceNotFoundError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_PLACE_NOT_FOUND", _field_error("location.place_id", "EVENT_PLACE_NOT_FOUND")
        )


class EventCategoryInvalidError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_CATEGORY_INVALID", _field_error("category_id", "EVENT_CATEGORY_INVALID")
        )


class EventCityInvalidError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("EVENT_CITY_INVALID", _field_error("city_id", "EVENT_CITY_INVALID"))


class EventRestrictionInvalidError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_RESTRICTION_INVALID", _field_error("restriction", "EVENT_RESTRICTION_INVALID")
        )


class EventRestrictionJustificationRequiredError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_RESTRICTION_JUSTIFICATION_REQUIRED",
            _field_error("restriction.justification", "EVENT_RESTRICTION_JUSTIFICATION_REQUIRED"),
        )


class EventCostDetailsRequiredError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "EVENT_COST_DETAILS_REQUIRED",
            _field_error("attributes.cost_outside.covers", "EVENT_COST_DETAILS_REQUIRED"),
        )


class EventPhotoAltTextRequiredError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self, *, index: int) -> None:
        super().__init__(
            "EVENT_PHOTO_ALT_TEXT_REQUIRED",
            _field_error(f"photos[{index}].alt_text", "EVENT_PHOTO_ALT_TEXT_REQUIRED"),
        )


class EventPhotoInvalidError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("EVENT_PHOTO_INVALID", _field_error("photos", "EVENT_PHOTO_INVALID"))


class EventContentProhibitedError(ApplicationError):
    """A clear stop-word match (EVENT_CONTENT_PROHIBITED; BRQ-04 S5.2, AC11)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, rule_reference: str) -> None:
        super().__init__("EVENT_CONTENT_PROHIBITED", {"rule_reference": rule_reference})


class EventTransitionNotAllowedError(RuntimeError):
    """A state change `_lifecycle.md` does not allow: a programming error, never an API error."""

    def __init__(self, from_state: str, to_state: str) -> None:
        super().__init__(f"event transition {from_state} -> {to_state} is not allowed")


class EventActionForbiddenError(ApplicationError):
    """The caller is not the organizer of the event (EVENT_ACTION_FORBIDDEN)."""

    def __init__(self) -> None:
        super().__init__("EVENT_ACTION_FORBIDDEN")


class EventNotPublishableError(ApplicationError):
    """Only a draft can be published again (EVENT_NOT_PUBLISHABLE; BRQ-04 S4.2)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_PUBLISHABLE")


class EventAlreadyStartedError(ApplicationError):
    """An ever-published draft cannot resume once its start has passed (EVENT_ALREADY_STARTED;
    Decision Q-EVENTS-16)."""

    def __init__(self) -> None:
        super().__init__("EVENT_ALREADY_STARTED")


class EventNotDeletableError(ApplicationError):
    """Only a returned draft can be deleted (EVENT_NOT_DELETABLE; BRQ-04 4.6)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_DELETABLE")


class EventDeleteNotAllowedError(ApplicationError):
    """An ever-published event is cancelled, never deleted (EVENT_DELETE_NOT_ALLOWED; AD-16)."""

    def __init__(self) -> None:
        super().__init__("EVENT_DELETE_NOT_ALLOWED")


class EventNotEditableError(ApplicationError):
    """The event is cancelled, completed or hidden (EVENT_NOT_EDITABLE; BRQ-04 S2)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_EDITABLE")


class EventCapacityBelowParticipantsError(ApplicationError):
    """The new capacity leaves fewer seats than people joined (EVENT_CAPACITY_BELOW_PARTICIPANTS;
    BRQ-04 A9, AC6)."""

    def __init__(self, *, joined_count: int) -> None:
        super().__init__("EVENT_CAPACITY_BELOW_PARTICIPANTS", {"joined_count": joined_count})


class EventRestrictionAfterJoinError(ApplicationError):
    """A restriction cannot be added or tightened once someone joined (EVENT_RESTRICTION_AFTER_JOIN;
    BRQ-04 A9, Decision Q-EVENTS-11)."""

    def __init__(self) -> None:
        super().__init__(
            "EVENT_RESTRICTION_AFTER_JOIN",
            _field_error("restriction", "EVENT_RESTRICTION_AFTER_JOIN"),
        )


class EventNotCancellableError(ApplicationError):
    """The event is not in a cancellable state or has ended (EVENT_NOT_CANCELLABLE; BRQ-04 S3)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_CANCELLABLE")


class EventCancelReasonRequiredError(ApplicationError):
    """`other` needs a reason text (EVENT_CANCEL_REASON_REQUIRED; BRQ-04 R9)."""

    def __init__(self) -> None:
        super().__init__(
            "EVENT_CANCEL_REASON_REQUIRED",
            _field_error("reason_text", "EVENT_CANCEL_REASON_REQUIRED"),
        )
