"""Events incidents emits through the platform outbox (`incidents.md` §6.1, `_events.md`);
registered in `app/core/dependencies.py`.

The names notifications subscribes to keep the constants of
`app/common/contracts/incidents_events.py`; a unit test compares the two.
`incidents.incident.closed` has no consumer, so its name is declared here only (story 23-6).
Payloads carry ids, the number, enums and times only, never incident text (it may hold
third-party personal data).
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.incidents_events import (
    INCIDENT_REGISTERED,
    INCIDENT_REGISTERED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.incidents.domain.entities import NewIncident
from app.modules.incidents.domain.enums import IncidentClassification

INCIDENT_CLOSED: Final = "incidents.incident.closed"
INCIDENT_CLOSED_VERSION: Final = 1

INCIDENTS_EVENTS: Final = (
    EventDefinition(INCIDENT_REGISTERED, INCIDENT_REGISTERED_VERSION),
    EventDefinition(INCIDENT_CLOSED, INCIDENT_CLOSED_VERSION),
)


def incident_registered_event(incident: NewIncident) -> DomainEvent:
    """`incidents.incident.registered` v1: an incident was registered and its countdown started.
    Consumed by notifications (staff alert `incident_registered`, BRQ-13 S5)."""
    return DomainEvent(
        name=INCIDENT_REGISTERED,
        version=INCIDENT_REGISTERED_VERSION,
        aggregate_id=incident.id,
        payload={
            "incident_id": incident.id,
            "incident_number": incident.incident_number,
            "discovered_at": incident.draft.discovered_at,
            "authority_due_at": incident.authority_due_at,
        },
    )


def incident_closed_event(
    incident_id: UUID, classification: IncidentClassification, closed_at: datetime
) -> DomainEvent:
    """`incidents.incident.closed` v1: an incident was closed (BRQ-13 S5 step 4, 4.6).
    Informational; no module subscribes yet."""
    return DomainEvent(
        name=INCIDENT_CLOSED,
        version=INCIDENT_CLOSED_VERSION,
        aggregate_id=incident_id,
        payload={
            "incident_id": incident_id,
            "classification": classification.value,
            "closed_at": closed_at,
        },
    )
