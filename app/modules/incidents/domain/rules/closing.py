"""Whether an incident may close and which justification it keeps (`incidents.md` §3; BRQ-13 S5
step 4, A14, R6, 4.6; SPEC CAP-7, DEC-I6).

Pure: it decides from the incident's lifecycle state alone.

- A closed incident is never closed again (`INCIDENT_CLOSED`).
- A `personal_data_breach` closes only with `authority_notified_at`, `users_notified_at` and a
  `remediate` step; it keeps no not-a-breach justification.
- A `not_personal_data_breach` closes from any open status with a justification that is not
  blank.
- An `undetermined` incident cannot close: it is neither a complete breach nor an assessed
  not-a-breach.

Every refusal other than `INCIDENT_CLOSED` is `INCIDENT_STEPS_INCOMPLETE` (the contract has no
separate code for a missing justification).
"""

from dataclasses import dataclass

from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus
from app.modules.incidents.domain.exceptions import (
    IncidentClosedError,
    IncidentStepsIncompleteError,
)


@dataclass(frozen=True)
class ClosingState:
    """The lifecycle facts the rule reads."""

    status: IncidentStatus
    classification: IncidentClassification
    authority_notified: bool
    users_notified: bool
    remediated: bool


def closing_justification(state: ClosingState, justification: str | None) -> str | None:
    """Return the not-a-breach justification to store (None for a breach). Raises
    `IncidentClosedError` or `IncidentStepsIncompleteError`."""
    if state.status is IncidentStatus.CLOSED:
        raise IncidentClosedError()
    if state.classification is IncidentClassification.NOT_PERSONAL_DATA_BREACH:
        if justification is None or not justification.strip():
            raise IncidentStepsIncompleteError()
        return justification
    if state.classification is IncidentClassification.PERSONAL_DATA_BREACH and (
        state.authority_notified and state.users_notified and state.remediated
    ):
        return None
    raise IncidentStepsIncompleteError()
