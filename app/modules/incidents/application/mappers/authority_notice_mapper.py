"""Incident records to the facts of the authority notice. Pure."""

from collections.abc import Sequence

from app.modules.incidents.application.dto import IncidentOperator
from app.modules.incidents.application.texts.authority_notice_text import (
    MEASURE_STEP_KINDS,
    AuthorityNoticeFacts,
    NoticeMeasure,
    NoticeUserNotification,
)
from app.modules.incidents.domain.entities import Incident, IncidentStep, IncidentUserNotice


def authority_notice_facts(
    incident: Incident,
    steps: Sequence[IncidentStep],
    notices: Sequence[IncidentUserNotice],
    operator: IncidentOperator,
) -> AuthorityNoticeFacts:
    """Measures are the `contain`, `assess` and `remediate` steps by `done_at`; the user
    notifications are the notices by `sent_at`."""
    measures = sorted(
        (step for step in steps if step.kind in MEASURE_STEP_KINDS),
        key=lambda step: (step.done_at, step.recorded_at),
    )
    return AuthorityNoticeFacts(
        incident_number=incident.incident_number,
        operator_name=operator.name,
        operator_contact=operator.contact,
        responsible_person=incident.responsible_person,
        discovered_at=incident.discovered_at,
        title=incident.title,
        description=incident.description,
        systems=incident.systems,
        data_categories=incident.data_categories,
        subjects_count_estimate=incident.subjects_count_estimate,
        consequences=incident.consequences,
        measures=tuple(
            NoticeMeasure(
                kind=step.kind,
                done_at=step.done_at,
                note=step.note,
                classification=step.classification,
            )
            for step in measures
        ),
        user_notifications=tuple(
            NoticeUserNotification(
                sent_at=notice.sent_at,
                channels=notice.channels,
                recipients_count=notice.recipients_count,
            )
            for notice in sorted(notices, key=lambda notice: notice.sent_at)
        ),
    )
