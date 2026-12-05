"""Events incidents emits through the platform outbox (`incidents.md` §6.1, `_events.md`);
registered in `app/core/dependencies.py`.

The names notifications subscribes to keep the constants of
`app/common/contracts/incidents_events.py`; a unit test compares the two. Payloads carry ids,
the number and times only, never incident text (it may hold third-party personal data).
"""

from typing import Final

from app.common.contracts.incidents_events import (
    INCIDENT_REGISTERED,
    INCIDENT_REGISTERED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.incidents.domain.entities import NewIncident

INCIDENTS_EVENTS: Final = (EventDefinition(INCIDENT_REGISTERED, INCIDENT_REGISTERED_VERSION),)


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
