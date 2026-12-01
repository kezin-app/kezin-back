from datetime import datetime

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class UserNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("USER_NOT_FOUND")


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


class ConsentRequestInvalidError(ApplicationError):
    """A consent change the schema cannot express as invalid: a method that does not fit the
    consent type and direction, or a document outside the consent's set or listed twice."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, *, field_name: str) -> None:
        super().__init__(
            "VALIDATION_FAILED",
            {"field_errors": [{"field_name": field_name, "message": "invalid_value"}]},
            log_context={"field": field_name},
        )


class ConsentWithdrawalRequiresDeletionError(ApplicationError):
    """C1 cannot be withdrawn on its own: withdrawing it is account deletion (BRQ-02 A7)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("CONSENT_WITHDRAWAL_REQUIRES_DELETION")


class AcknowledgmentRequestInvalidError(ApplicationError):
    """An acknowledgment that lists a document outside its required set or a document twice."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "VALIDATION_FAILED",
            {"field_errors": [{"field_name": "documents", "message": "invalid_value"}]},
        )


class AcknowledgmentDocumentsIncompleteError(ApplicationError):
    """A risk acknowledgment without one of its required documents (BRQ-01 S6.1-S6.2)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ACKNOWLEDGMENT_DOCUMENTS_INCOMPLETE")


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


class AppAccountMissingError(Exception):
    """A signed-in principal whose users row is missing or has no display name (a staff row
    cannot hold an app session), or a visible app profile without its name or city
    (`ck_users_app_profile`): a defect, answered 500 `INTERNAL_ERROR`, not a contract case."""


class UserDeletedError(ApplicationError):
    """The account is deleted or its deletion is pending: "Deleted user", no data (BRQ-02 A2)."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("USER_DELETED")


class ProfileNotAvailableError(ApplicationError):
    """An unknown id, a staff or banned account, or an owner who blocked the viewer (BRQ-02
    A1, AC2). The answer never says which."""

    presentation = ErrorPresentation.FULL_SCREEN

    def __init__(self) -> None:
        super().__init__("PROFILE_NOT_AVAILABLE")


class CommercialSetByModeratorError(ApplicationError):
    """The user tried to clear a Commercial badge a moderator set (Decision Q-USERS-3)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("COMMERCIAL_SET_BY_MODERATOR")


class DeletionAlreadyRequestedError(ApplicationError):
    """The account is already waiting for deletion or is deleted; a deletion is never repeated
    or undone (BRQ-02 R7; Decision Q-USERS-5)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("DELETION_ALREADY_REQUESTED")


class AccountDeletionHoldNotAppliedError(Exception):
    """The deletion hold did not make the account `deletion_requested` although the locked row
    was not in deletion: a defect, answered 500 `INTERNAL_ERROR`, not a contract case."""


class AccountErasureNotAppliedError(Exception):
    """Setting `deleted_at` did not make the account `deleted` although the locked row was not
    deleted: a defect. The erasure is rolled back and the request stays `sign_in_blocked`."""


class DataExportNotFoundError(ApplicationError):
    """No such export, or it belongs to someone else. The answer never says which."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("DATA_EXPORT_NOT_FOUND")


class DataExportNotReadyError(ApplicationError):
    """The export file is still being prepared (BRQ-02 S6.2)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("DATA_EXPORT_NOT_READY")


class DataExportExpiredError(ApplicationError):
    """The 7-day download link of the export has ended (BRQ-02 S6.3, A12)."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("DATA_EXPORT_EXPIRED")


class DataExportFileMissingError(Exception):
    """A `ready` export without its object key or size: a defect, answered 500
    `INTERNAL_ERROR`, not a contract case."""


class PhotoMediaNotFoundError(ApplicationError):
    """The media object does not exist or is not the caller's (MEDIA_NOT_FOUND, owned by media)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_NOT_FOUND")


class PhotoMediaNotReadyError(ApplicationError):
    """The media object is not ready or not visible (MEDIA_NOT_READY, owned by media)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_NOT_READY")


class PhotoMediaPurposeMismatchError(ApplicationError):
    """The media object has another purpose than the photo slot (MEDIA_PURPOSE_MISMATCH)."""

    def __init__(self) -> None:
        super().__init__("MEDIA_PURPOSE_MISMATCH")


class SearchQueryInvalidError(ApplicationError):
    """The search text does not fit the chosen search mode (BRQ-13 S3 step 1)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("SEARCH_QUERY_INVALID")


class AdminCaseLinkInvalidError(ApplicationError):
    """The `case_id` is not a case in which the user is the reporter or the target's owner
    (BRQ-13 R7, DEC-C11)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ADMIN_CASE_LINK_INVALID")


class AdminAgeReviewNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("ADMIN_AGE_REVIEW_NOT_FOUND")


class AdminAgeReviewAlreadyDecidedError(ApplicationError):
    """The review is no longer `open`: a second decision is refused."""

    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_AGE_REVIEW_ALREADY_DECIDED")


class AdminLegalHoldNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("ADMIN_LEGAL_HOLD_NOT_FOUND")


class AdminLegalHoldAlreadyReleasedError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_LEGAL_HOLD_ALREADY_RELEASED")


class AdminStaffNotFoundError(ApplicationError):
    """The id is not a staff account (no users row, or an app user): DEC-C4 names the code."""

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_NOT_FOUND")


class AdminStaffEmailTakenError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_EMAIL_TAKEN")


class AdminStaffEmergencyRoleInvalidError(ApplicationError):
    """`is_emergency` is only for the role `super_admin` (BRQ-13 A17)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_EMERGENCY_ROLE_INVALID")


class AdminStaffSelfChangeForbiddenError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_SELF_CHANGE_FORBIDDEN")


class AdminStaffLastSuperAdminError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_STAFF_LAST_SUPER_ADMIN")


class AdminDsrNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_NOT_FOUND")


class AdminDsrAlreadyOpenError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_ALREADY_OPEN")


class AdminDsrPhoneMissingError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_PHONE_MISSING")


class AdminDsrNotVerifiedError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_NOT_VERIFIED")


class AdminDsrInvalidStateError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_INVALID_STATE")


class AdminDsrVerificationExpiredError(ApplicationError):
    presentation = ErrorPresentation.ALERT

    def __init__(self) -> None:
        super().__init__("ADMIN_DSR_VERIFICATION_EXPIRED")


class OtpCodeInvalidError(ApplicationError):
    """A wrong data-subject verification code. The code is registered by auth (400)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("OTP_CODE_INVALID")


class OtpDeliveryFailedError(ApplicationError):
    """The verification SMS could not be sent. The code is registered by auth (503)."""

    presentation = ErrorPresentation.SNACKBAR

    def __init__(self) -> None:
        super().__init__("OTP_DELIVERY_FAILED")
