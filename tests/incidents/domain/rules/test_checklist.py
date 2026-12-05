from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.incidents.domain.entities import IncidentStep
from app.modules.incidents.domain.enums import IncidentClassification, IncidentStepKind
from app.modules.incidents.domain.rules.checklist import build_checklist

START = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def _step(kind: IncidentStepKind, minutes: int) -> IncidentStep:
    done_at = START + timedelta(minutes=minutes)
    return IncidentStep(
        id=uuid4(),
        incident_id=uuid4(),
        kind=kind,
        done_at=done_at,
        note=None,
        evidence_ref=None,
        classification=(
            IncidentClassification.PERSONAL_DATA_BREACH if kind is IncidentStepKind.ASSESS else None
        ),
        recorded_by=uuid4(),
        recorded_at=done_at,
    )


def test_a_new_incident_has_six_open_items_in_checklist_order() -> None:
    checklist = build_checklist([])

    assert [item.kind.value for item in checklist] == [
        "contain",
        "assess",
        "notify_authority",
        "notify_users",
        "remediate",
        "document",
    ]
    assert all(not item.done and item.done_at is None for item in checklist)


def test_an_item_is_done_at_its_earliest_step_and_notes_are_not_items() -> None:
    checklist = build_checklist(
        [
            _step(IncidentStepKind.ASSESS, 30),
            _step(IncidentStepKind.CONTAIN, 10),
            _step(IncidentStepKind.ASSESS, 20),
            _step(IncidentStepKind.NOTE, 5),
        ]
    )
    by_kind = {item.kind: item for item in checklist}

    assert by_kind[IncidentStepKind.CONTAIN].done_at == START + timedelta(minutes=10)
    assert by_kind[IncidentStepKind.ASSESS].done_at == START + timedelta(minutes=20)
    assert not by_kind[IncidentStepKind.REMEDIATE].done
    assert IncidentStepKind.NOTE not in by_kind
