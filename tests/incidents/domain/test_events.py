from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.common.contracts import incidents_events
from app.core.dependencies import MODULE_EVENTS
from app.modules.incidents.domain.entities import IncidentDraft, NewIncident
from app.modules.incidents.domain.enums import IncidentClassification
from app.modules.incidents.domain.events import (
    INCIDENTS_EVENTS,
    incident_closed_event,
    incident_registered_event,
)

DISCOVERED = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def _incident() -> NewIncident:
    return NewIncident(
        id=uuid4(),
        incident_number="INC-2026-001",
        draft=IncidentDraft(
            title="Leaked export",
            description="Private description with a third party's phone +77001234567",
            discovered_at=DISCOVERED,
            responsible_person="Responsible Person",
            systems=("backend",),
            data_categories=("phone",),
            subjects_count_estimate=3,
            consequences="Phones exposed",
        ),
        registered_at=DISCOVERED + timedelta(hours=1),
        registered_by=uuid4(),
        authority_due_at=DISCOVERED + timedelta(days=1),
    )


def test_the_declared_events_are_the_ones_notifications_subscribes_to() -> None:
    assert [(event.name, event.version) for event in INCIDENTS_EVENTS] == [
        (incidents_events.INCIDENT_REGISTERED, incidents_events.INCIDENT_REGISTERED_VERSION),
        ("incidents.incident.closed", 1),
    ]
    assert MODULE_EVENTS["incidents"] is INCIDENTS_EVENTS


def test_the_registered_event_carries_ids_number_and_times_only() -> None:
    incident = _incident()

    event = incident_registered_event(incident)

    assert event.name == "incidents.incident.registered"
    assert event.version == 1
    assert event.aggregate_id == incident.id
    assert dict(event.payload) == {
        "incident_id": incident.id,
        "incident_number": "INC-2026-001",
        "discovered_at": DISCOVERED,
        "authority_due_at": incident.authority_due_at,
    }


def test_the_closed_event_carries_the_id_the_classification_and_the_time_only() -> None:
    incident_id = uuid4()
    closed_at = DISCOVERED + timedelta(days=3)

    event = incident_closed_event(
        incident_id, IncidentClassification.NOT_PERSONAL_DATA_BREACH, closed_at
    )

    assert event.name == "incidents.incident.closed"
    assert event.version == 1
    assert event.aggregate_id == incident_id
    assert dict(event.payload) == {
        "incident_id": incident_id,
        "classification": "not_personal_data_breach",
        "closed_at": closed_at,
    }
