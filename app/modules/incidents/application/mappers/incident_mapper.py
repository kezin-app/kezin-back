"""Incident records to the DTOs of the admin responses. Pure: the staff names and the clock are
passed in."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.modules.incidents.application.dto import (
    IncidentDto,
    IncidentStepDto,
    IncidentSummaryDto,
    IncidentUserNoticeDto,
    StaffRefDto,
)
from app.modules.incidents.domain.entities import (
    Incident,
    IncidentStep,
    IncidentSummary,
    IncidentUserNotice,
    NewIncident,
)
from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus
from app.modules.incidents.domain.rules.authority_deadline import is_authority_overdue
from app.modules.incidents.domain.rules.checklist import build_checklist

DISPLAY_NAME_MAX_LENGTH = 40


def staff_ref(user_id: UUID, people: Mapping[UUID, PersonRefValue]) -> StaffRefDto:
    """The staff reference of `user_id`; an unknown or deleted account is marked deleted."""
    person = people.get(user_id)
    if person is None or person.is_deleted:
        return StaffRefDto(user_id=user_id, display_name="", is_deleted=True)
    return StaffRefDto(
        user_id=user_id,
        display_name=person.display_name[:DISPLAY_NAME_MAX_LENGTH],
        is_deleted=False,
    )


def registered_incident(new: NewIncident) -> Incident:
    """The incident as the registration stored it: open, undetermined, no lifecycle value."""
    draft = new.draft
    return Incident(
        id=new.id,
        incident_number=new.incident_number,
        title=draft.title,
        description=draft.description,
        discovered_at=draft.discovered_at,
        registered_at=new.registered_at,
        registered_by=new.registered_by,
        responsible_person=draft.responsible_person,
        systems=draft.systems,
        data_categories=draft.data_categories,
        subjects_count_estimate=draft.subjects_count_estimate,
        consequences=draft.consequences,
        authority_due_at=new.authority_due_at,
        status=IncidentStatus.OPEN,
        classification=IncidentClassification.UNDETERMINED,
        alerted_75_at=None,
        overdue_alerted_at=None,
        authority_notified_at=None,
        users_notified_at=None,
        root_cause=None,
        fix=None,
        not_breach_justification=None,
        closed_at=None,
        closed_by=None,
    )


def staff_ids(
    incident: Incident,
    steps: Sequence[IncidentStep],
    notices: Sequence[IncidentUserNotice],
) -> set[UUID]:
    """Every staff id the incident screen names."""
    ids = {incident.registered_by}
    if incident.closed_by is not None:
        ids.add(incident.closed_by)
    ids.update(step.recorded_by for step in steps)
    ids.update(notice.sent_by for notice in notices)
    return ids


def incident_dto(
    incident: Incident,
    steps: Sequence[IncidentStep],
    notices: Sequence[IncidentUserNotice],
    people: Mapping[UUID, PersonRefValue],
    now: datetime,
) -> IncidentDto:
    return IncidentDto(
        incident_id=incident.id,
        incident_number=incident.incident_number,
        status=incident.status,
        classification=incident.classification,
        title=incident.title,
        description=incident.description,
        discovered_at=incident.discovered_at,
        registered_at=incident.registered_at,
        registered_by=staff_ref(incident.registered_by, people),
        responsible_person=incident.responsible_person,
        systems=incident.systems,
        data_categories=incident.data_categories,
        subjects_count_estimate=incident.subjects_count_estimate,
        consequences=incident.consequences,
        authority_due_at=incident.authority_due_at,
        alerted_75_at=incident.alerted_75_at,
        is_authority_overdue=is_authority_overdue(
            authority_due_at=incident.authority_due_at,
            authority_notified_at=incident.authority_notified_at,
            classification=incident.classification,
            now=now,
        ),
        authority_notified_at=incident.authority_notified_at,
        users_notified_at=incident.users_notified_at,
        root_cause=incident.root_cause,
        fix=incident.fix,
        not_breach_justification=incident.not_breach_justification,
        closed_at=incident.closed_at,
        closed_by=(
            staff_ref(incident.closed_by, people) if incident.closed_by is not None else None
        ),
        checklist=build_checklist(steps),
        steps=tuple(_step(step, people) for step in steps),
        user_notices=tuple(_notice(notice, people) for notice in notices),
    )


def incident_summary_dto(summary: IncidentSummary, now: datetime) -> IncidentSummaryDto:
    return IncidentSummaryDto(
        incident_id=summary.id,
        incident_number=summary.incident_number,
        status=summary.status,
        classification=summary.classification,
        discovered_at=summary.discovered_at,
        authority_due_at=summary.authority_due_at,
        is_authority_overdue=is_authority_overdue(
            authority_due_at=summary.authority_due_at,
            authority_notified_at=summary.authority_notified_at,
            classification=summary.classification,
            now=now,
        ),
        title=summary.title,
        closed_at=summary.closed_at,
    )


def _step(step: IncidentStep, people: Mapping[UUID, PersonRefValue]) -> IncidentStepDto:
    return IncidentStepDto(
        step_id=step.id,
        kind=step.kind,
        done_at=step.done_at,
        note=step.note,
        evidence_ref=step.evidence_ref,
        classification=step.classification,
        recorded_by=staff_ref(step.recorded_by, people),
        recorded_at=step.recorded_at,
    )


def _notice(
    notice: IncidentUserNotice, people: Mapping[UUID, PersonRefValue]
) -> IncidentUserNoticeDto:
    return IncidentUserNoticeDto(
        notice_id=notice.id,
        audience=notice.audience,
        recipients_count=notice.recipients_count,
        channels=notice.channels,
        sent_at=notice.sent_at,
        sent_by=staff_ref(notice.sent_by, people),
    )
