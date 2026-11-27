from datetime import datetime

from app.common.exceptions.base import ApplicationError, ForbiddenError
from app.common.responses.error_response import ErrorPresentation


class UserNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_NOT_FOUND")


class ForbiddenUserActionError(ForbiddenError):
    pass


class UserProfileAlreadyExistsError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_PROFILE_ALREADY_EXISTS")


class UserProfileNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_PROFILE_NOT_FOUND")


class UserPreferencesAlreadyExistsError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_PREFERENCES_ALREADY_EXISTS")


class UserPreferencesNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_PREFERENCES_NOT_FOUND")


class InvalidAvatarUploadError(ApplicationError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__("INVALID_AVATAR_UPLOAD", log_context={"reason": reason})


def _field_error(field_name: str, code: str) -> dict[str, list[dict[str, str]]]:
    return {"field_errors": [{"field_name": field_name, "message": code.lower()}]}


class RegistrationRequestInvalidError(ApplicationError):
    """A registration request the schema cannot express as invalid: a document type outside
    the consent's set, a duplicate type, or the C5 document with C5 unticked."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "VALIDATION_FAILED",
            {"field_errors": [{"field_name": "consents.documents", "message": "invalid_value"}]},
        )


class ConsentRequiredError(ApplicationError):
    """A document of a given consent is missing (BRQ-01 A13)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("CONSENT_REQUIRED")


class DocumentVersionNotCurrentError(ApplicationError):
    """The client showed a document version that is not in effect (BRQ-14 S2.3)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("DOCUMENT_VERSION_NOT_CURRENT")


class InvalidDisplayNameError(ApplicationError):
    """The name is not 2-40 characters after the trim (BRQ-01 R11)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "INVALID_DISPLAY_NAME", _field_error("display_name", "INVALID_DISPLAY_NAME")
        )


class DisplayNameNotAllowedError(ApplicationError):
    """The name matched the Community Rules stop words (BRQ-01 R11)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, rule_reference: str) -> None:
        super().__init__(
            "DISPLAY_NAME_NOT_ALLOWED",
            {
                **_field_error("display_name", "DISPLAY_NAME_NOT_ALLOWED"),
                "rule_reference": rule_reference,
            },
        )


class CatalogItemInvalidError(ApplicationError):
    """An unknown or inactive city or interest (owner catalogs)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, field_name: str) -> None:
        super().__init__(
            "CATALOG_ITEM_INVALID",
            _field_error(field_name, "CATALOG_ITEM_INVALID"),
            log_context={"field": field_name},
        )


class RegistrationTokenInvalidError(ApplicationError):
    """The registration token is unknown, used or expired; the client signs in again."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("REGISTRATION_TOKEN_INVALID")


class RegistrationBlockedError(ApplicationError):
    """The identity is flagged after a refused registration (BRQ-01 A14)."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self, *, retry_at: datetime) -> None:
        super().__init__("REGISTRATION_BLOCKED", {"retry_at": retry_at})


class UnderMinimumAgeError(ApplicationError):
    """The person is under 18 on the registration date in Asia/Almaty (BRQ-01 R10)."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("UNDER_MINIMUM_AGE")


class IdentityAlreadyRegisteredError(ApplicationError):
    """The token's identity was bound to an account meanwhile."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("IDENTITY_ALREADY_REGISTERED")
