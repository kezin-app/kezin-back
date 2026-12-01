from app.common.exceptions.base import ApplicationError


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
