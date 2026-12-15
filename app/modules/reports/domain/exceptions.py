from datetime import datetime

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class ModerationTargetReaderRegistryError(RuntimeError):
    """The `ModerationTargetReader` bindings do not cover the target types exactly once.

    A wiring error found at startup, never an API error.
    """


class ReportTargetNotFoundError(ApplicationError):
    """No reader finds the target, or the viewer may not see it (REPORT_TARGET_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REPORT_TARGET_NOT_FOUND")


class CannotReportOwnContentError(ApplicationError):
    """The reporter owns the target (CANNOT_REPORT_OWN_CONTENT; BRQ-11 A6)."""

    def __init__(self) -> None:
        super().__init__("CANNOT_REPORT_OWN_CONTENT")


class ReportCategoryNotAllowedError(ApplicationError):
    """The category is not offered for the target type, or is system-only (REPORT_CATEGORY_NOT_ALLOWED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_CATEGORY_NOT_ALLOWED")


class ReportTargetIdRequiredError(ApplicationError):
    """A target other than `platform` came without an id (REPORT_TARGET_ID_REQUIRED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_TARGET_ID_REQUIRED")


class ReportOfflineDateRequiredError(ApplicationError):
    """`happened_offline` without a date, or with a date in the future (REPORT_OFFLINE_DATE_REQUIRED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_OFFLINE_DATE_REQUIRED")


class ReportEvidenceInvalidError(ApplicationError):
    """An evidence image is not the caller's, not ready, not report evidence or already used."""

    def __init__(self) -> None:
        super().__init__("REPORT_EVIDENCE_INVALID")


class ReportImageRightsTargetInvalidError(ApplicationError):
    """`is_depicted_person` without category r13 on an image target (REPORT_IMAGE_RIGHTS_TARGET_INVALID)."""

    def __init__(self) -> None:
        super().__init__("REPORT_IMAGE_RIGHTS_TARGET_INVALID")


class ReportCaseNotFoundError(ApplicationError):
    """The case does not exist or is not the caller's own (REPORT_CASE_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REPORT_CASE_NOT_FOUND")


class ReportDecisionNotFoundError(ApplicationError):
    """The moderation action does not exist or is not addressed to the caller
    (REPORT_DECISION_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REPORT_DECISION_NOT_FOUND")


class AdminReportRuleRequiredError(ApplicationError):
    """A restrictive action came without a rule code or a reason (ADMIN_REPORT_RULE_REQUIRED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_RULE_REQUIRED")


class AdminReportDurationInvalidError(ApplicationError):
    """The duration or restriction kind does not fit the action type (ADMIN_REPORT_DURATION_INVALID)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_DURATION_INVALID")


class AdminReportTargetTypeMismatchError(ApplicationError):
    """The action type does not apply to the target type (ADMIN_REPORT_TARGET_TYPE_MISMATCH)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_TARGET_TYPE_MISMATCH")


class AdminReportCaseRequiredError(ApplicationError):
    """An action needs a case unless an authority order is given (ADMIN_REPORT_CASE_REQUIRED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_CASE_REQUIRED")


class AdminReportActionNotRevertibleError(ApplicationError):
    """The action cannot be restored (ADMIN_REPORT_ACTION_NOT_REVERTIBLE)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_ACTION_NOT_REVERTIBLE")


class AdminReportActionAlreadyRevertedError(ApplicationError):
    """A restore already references the action (ADMIN_REPORT_ACTION_ALREADY_REVERTED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_ACTION_ALREADY_REVERTED")


class ReportAutomatedDecisionNotFoundError(ApplicationError):
    """The automated decision does not exist or is not the caller's
    (REPORT_AUTOMATED_DECISION_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REPORT_AUTOMATED_DECISION_NOT_FOUND")


class ReportAppealSubjectNotFoundError(ApplicationError):
    """The subject does not exist or is not the caller's (REPORT_APPEAL_SUBJECT_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REPORT_APPEAL_SUBJECT_NOT_FOUND")


class ReportAppealWindowClosedError(ApplicationError):
    """The appeal window passed or the measure was already lifted (REPORT_APPEAL_WINDOW_CLOSED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_APPEAL_WINDOW_CLOSED")


class ReportAppealAlreadyFiledError(ApplicationError):
    """The subject already has its one appeal (REPORT_APPEAL_ALREADY_FILED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_APPEAL_ALREADY_FILED")


class ReportAppealNotAllowedError(ApplicationError):
    """The subject cannot be appealed (no reply yet, an appeal itself) (REPORT_APPEAL_NOT_ALLOWED)."""

    def __init__(self) -> None:
        super().__init__("REPORT_APPEAL_NOT_ALLOWED")


class AdminReportTargetNotFoundError(ApplicationError):
    """The action target does not exist or is not the target of its case or decision
    (ADMIN_REPORT_TARGET_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_TARGET_NOT_FOUND")


class AdminReportTargetStateConflictError(ApplicationError):
    """The event changed since the moderator saw it, e.g. a later review round
    (ADMIN_REPORT_TARGET_STATE_CONFLICT)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_TARGET_STATE_CONFLICT")


class AdminReportCaseClosedError(ApplicationError):
    """Triage or assignment of a closed case (ADMIN_REPORT_CASE_CLOSED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_CASE_CLOSED")


class AdminReportTriageRequiredError(ApplicationError):
    """A ban on a case whose severity staff have not set at triage
    (ADMIN_REPORT_TRIAGE_REQUIRED; BRQ-13 A5, D-39)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_TRIAGE_REQUIRED")


class AdminReportAssigneeInvalidError(ApplicationError):
    """The assignee is not an active moderator, admin or super_admin (ADMIN_REPORT_ASSIGNEE_INVALID)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_ASSIGNEE_INVALID")


class AdminReportFieldInvalidError(ApplicationError):
    """A request field breaks a rule the schema cannot express (VALIDATION_FAILED), e.g. a
    `received_at` in the future or a guest complaint without its e-mail."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "VALIDATION_FAILED",
            {"field_errors": [{"field_name": field_name, "message": "invalid_value"}]},
        )


class AdminReportReplyNotAllowedError(ApplicationError):
    """The case is not a report or guest complaint awaiting its reply
    (ADMIN_REPORT_REPLY_NOT_ALLOWED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_REPLY_NOT_ALLOWED")


class AdminReportActionRequiredError(ApplicationError):
    """`action_taken` without an action on the case or its group (ADMIN_REPORT_ACTION_REQUIRED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_ACTION_REQUIRED")


class AdminReportTemplateNotFoundError(ApplicationError):
    """The reply template does not exist, is inactive or does not fit the case and outcome
    (ADMIN_REPORT_TEMPLATE_NOT_FOUND)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_TEMPLATE_NOT_FOUND")


class AdminReportNotAnAppealError(ApplicationError):
    """An appeal decision on a case that is not an appeal (ADMIN_REPORT_NOT_AN_APPEAL)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_NOT_AN_APPEAL")


class AdminReportAppealPauseActiveError(ApplicationError):
    """The caller made the appealed decision and 24 hours since the appeal have not passed
    (ADMIN_REPORT_APPEAL_PAUSE_ACTIVE; BRQ-13 A4, D-39). `details.retry_at` gives the time."""

    def __init__(self, retry_at: datetime) -> None:
        self.retry_at = retry_at
        super().__init__("ADMIN_REPORT_APPEAL_PAUSE_ACTIVE", {"retry_at": retry_at})


class AdminReportAgeCheckNotPendingError(ApplicationError):
    """The action is not a suspected-minor suspension whose age check still runs
    (ADMIN_REPORT_AGE_CHECK_NOT_PENDING)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_AGE_CHECK_NOT_PENDING")


class AdminReportFileNotFoundError(ApplicationError):
    """No invitation-report file has this id (ADMIN_REPORT_FILE_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_FILE_NOT_FOUND")


class AdminReportFileAlreadyDecidedError(ApplicationError):
    """The invitation-report file was already decided (ADMIN_REPORT_FILE_ALREADY_DECIDED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_FILE_ALREADY_DECIDED")


class AdminReportStopWordNotFoundError(ApplicationError):
    """No stop word has this id (ADMIN_REPORT_STOP_WORD_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_STOP_WORD_NOT_FOUND")


class AdminReportStopWordDuplicateError(ApplicationError):
    """An active term with the same normalized text and language exists
    (ADMIN_REPORT_STOP_WORD_DUPLICATE; Decision D-21)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_STOP_WORD_DUPLICATE")


class AdminReportStopWordArchivedError(ApplicationError):
    """The stop word is archived and can no longer change (ADMIN_REPORT_STOP_WORD_ARCHIVED)."""

    def __init__(self) -> None:
        super().__init__("ADMIN_REPORT_STOP_WORD_ARCHIVED")
