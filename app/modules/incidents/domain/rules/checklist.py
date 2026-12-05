"""The checklist of the incident screen (BRQ-13 S5 step 2; `AdminIncidentChecklistItem`).

The checklist is derived from the step log, never stored: an item is done once a step of its kind
exists, and its time is the `done_at` of the earliest such step (a repeated `assess` is a
re-assessment of a done item). `note` is not a checklist item.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from app.modules.incidents.domain.entities import IncidentStep
from app.modules.incidents.domain.enums import IncidentStepKind

CHECKLIST_KINDS: Final = (
    IncidentStepKind.CONTAIN,
    IncidentStepKind.ASSESS,
    IncidentStepKind.NOTIFY_AUTHORITY,
    IncidentStepKind.NOTIFY_USERS,
    IncidentStepKind.REMEDIATE,
    IncidentStepKind.DOCUMENT,
)


@dataclass(frozen=True)
class ChecklistItem:
    kind: IncidentStepKind
    done: bool
    done_at: datetime | None


def build_checklist(steps: Iterable[IncidentStep]) -> tuple[ChecklistItem, ...]:
    """The six items in the order contain → assess → notify the authority → notify users →
    remediate → document."""
    first_done: dict[IncidentStepKind, datetime] = {}
    for step in steps:
        current = first_done.get(step.kind)
        if current is None or step.done_at < current:
            first_done[step.kind] = step.done_at
    return tuple(
        ChecklistItem(kind=kind, done=kind in first_done, done_at=first_done.get(kind))
        for kind in CHECKLIST_KINDS
    )
