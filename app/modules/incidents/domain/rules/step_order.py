"""Which checklist step an incident accepts and where it moves the status (`incidents.md` §3;
BRQ-13 S5 steps 2-3, A14, 4.6; SPEC DEC-I2, DEC-I4, DEC-I5, DEC-I6).

Pure: it decides from the incident's lifecycle state alone. The status only moves forward:

- `contain` needs `open` and moves to `contained` (a second `contain` is refused).
- `notify_authority` needs `contained` or later and no earlier authority notification. From
  `contained` it moves to `authority_notified`; later (users notified first, DEC-I5) it keeps the
  status and only sets `authority_notified_at`.
- `notify_users` (recorded by the user notice operation only, story 23-5) needs `contained` or
  `authority_notified` and moves to `users_notified`.
- `remediate` needs `contained` or later, not yet `remediated`, and the authority notified unless
  the incident is assessed `not_personal_data_breach`; it moves to `remediated`.
- `assess` needs a classification other than `undetermined` and stores it; `assess`, `document`
  and `note` never change the status (DEC-I2).
- A closed incident accepts no step (`INCIDENT_CLOSED`).
"""

from dataclasses import dataclass

from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
)
from app.modules.incidents.domain.exceptions import (
    IncidentClassificationRequiredError,
    IncidentClosedError,
    IncidentStepOrderInvalidError,
)

_AFTER_CONTAINMENT = frozenset(
    {
        IncidentStatus.CONTAINED,
        IncidentStatus.AUTHORITY_NOTIFIED,
        IncidentStatus.USERS_NOTIFIED,
        IncidentStatus.REMEDIATED,
    }
)
_USERS_NOTIFIABLE = frozenset({IncidentStatus.CONTAINED, IncidentStatus.AUTHORITY_NOTIFIED})


@dataclass(frozen=True)
class IncidentLifecycle:
    """The lifecycle columns the rule reads."""

    status: IncidentStatus
    classification: IncidentClassification
    authority_notified: bool


@dataclass(frozen=True)
class StepTransition:
    """What a step changes on the incident: the new status (may equal the old one), the
    classification to store (`assess` only) and whether `authority_notified_at` or
    `users_notified_at` is set by this step."""

    status: IncidentStatus
    classification: IncidentClassification | None
    sets_authority_notified: bool
    sets_users_notified: bool


def apply_step(
    lifecycle: IncidentLifecycle,
    kind: IncidentStepKind,
    classification: IncidentClassification | None,
) -> StepTransition:
    """Raises `IncidentClosedError`, `IncidentStepOrderInvalidError` or
    `IncidentClassificationRequiredError`."""
    status = lifecycle.status
    if status is IncidentStatus.CLOSED:
        raise IncidentClosedError()
    if kind is IncidentStepKind.ASSESS:
        if classification is None or classification is IncidentClassification.UNDETERMINED:
            raise IncidentClassificationRequiredError()
        return StepTransition(status, classification, False, False)
    if kind in (IncidentStepKind.DOCUMENT, IncidentStepKind.NOTE):
        return StepTransition(status, None, False, False)
    if kind is IncidentStepKind.CONTAIN:
        if status is not IncidentStatus.OPEN:
            raise IncidentStepOrderInvalidError()
        return StepTransition(IncidentStatus.CONTAINED, None, False, False)
    if kind is IncidentStepKind.NOTIFY_AUTHORITY:
        if status not in _AFTER_CONTAINMENT or lifecycle.authority_notified:
            raise IncidentStepOrderInvalidError()
        moved = IncidentStatus.AUTHORITY_NOTIFIED if status is IncidentStatus.CONTAINED else status
        return StepTransition(moved, None, True, False)
    if kind is IncidentStepKind.NOTIFY_USERS:
        if status not in _USERS_NOTIFIABLE:
            raise IncidentStepOrderInvalidError()
        return StepTransition(IncidentStatus.USERS_NOTIFIED, None, False, True)
    # IncidentStepKind.REMEDIATE
    not_a_breach = lifecycle.classification is IncidentClassification.NOT_PERSONAL_DATA_BREACH
    if (
        status not in _AFTER_CONTAINMENT
        or status is IncidentStatus.REMEDIATED
        or not (lifecycle.authority_notified or not_a_breach)
    ):
        raise IncidentStepOrderInvalidError()
    return StepTransition(IncidentStatus.REMEDIATED, None, False, False)
