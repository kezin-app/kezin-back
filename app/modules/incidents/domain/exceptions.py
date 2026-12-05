"""Errors of the incidents module (`incidents.md` §8). Messages are the codes only: incident
text may hold third-party personal data and never goes into an error."""

from app.common.exceptions.base import ApplicationError


class IncidentNotFoundError(ApplicationError):
    """No incident has this id."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_NOT_FOUND")


class IncidentDiscoveredInFutureError(ApplicationError):
    """`discovered_at` is later than the server clock."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_DISCOVERED_IN_FUTURE")


class IncidentClosedError(ApplicationError):
    """The incident is closed: no step, notice or close is accepted (BRQ-13 R6)."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_CLOSED")


class IncidentStepOrderInvalidError(ApplicationError):
    """The step does not fit the checklist order (`incidents.md` §3; SPEC DEC-I4, DEC-I5)."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_STEP_ORDER_INVALID")


class IncidentClassificationRequiredError(ApplicationError):
    """An `assess` step without a classification."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_CLASSIFICATION_REQUIRED")


class IncidentNoticeTextMissingError(ApplicationError):
    """A user notice without its ru, kk and en texts, or a listed audience without users."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_NOTICE_TEXT_MISSING")


class IncidentStepsIncompleteError(ApplicationError):
    """A breach closed before the authority, the users and the remediation, or a
    not-a-breach close without its justification (SPEC DEC-I6)."""

    def __init__(self) -> None:
        super().__init__("INCIDENT_STEPS_INCOMPLETE")
