"""Events reports emits through the platform outbox (`_events.md`); registered in app/core.

Only the declarations live here; each story adds the builders of the events it emits. The
names and versions of the five events users consumes are also held by
`app/common/contracts/reports_events.py`, and a unit test compares them.
"""

from typing import Final

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.reports.domain.entities import NewCase

CASE_CREATED: Final = "reports.case.created"
CASE_CREATED_VERSION: Final = 1
CASE_STATUS_CHANGED: Final = "reports.case.status_changed"
CASE_STATUS_CHANGED_VERSION: Final = 1
MODERATION_ACTION_APPLIED: Final = "reports.moderation_action.applied"
MODERATION_ACTION_APPLIED_VERSION: Final = 3
MODERATION_ACTION_REVERTED: Final = "reports.moderation_action.reverted"
MODERATION_ACTION_REVERTED_VERSION: Final = 2
MODERATION_ACTION_ENDED: Final = "reports.moderation_action.ended"
MODERATION_ACTION_ENDED_VERSION: Final = 2
MODERATION_ACTION_FINALIZED: Final = "reports.moderation_action.finalized"
MODERATION_ACTION_FINALIZED_VERSION: Final = 1
AUTOMATED_DECISION_APPLIED: Final = "reports.automated_decision.applied"
AUTOMATED_DECISION_APPLIED_VERSION: Final = 1
AUTOMATED_DECISION_LIFTED: Final = "reports.automated_decision.lifted"
AUTOMATED_DECISION_LIFTED_VERSION: Final = 2
AGE_CHECK_EXPIRED: Final = "reports.age_check.expired"
AGE_CHECK_EXPIRED_VERSION: Final = 1
AGE_CHECK_CONFIRMED: Final = "reports.age_check.confirmed"
AGE_CHECK_CONFIRMED_VERSION: Final = 1
STOP_WORD_CHANGED: Final = "reports.stop_word.changed"
STOP_WORD_CHANGED_VERSION: Final = 1
CASE_PURGED: Final = "reports.case.purged"
CASE_PURGED_VERSION: Final = 1

REPORTS_EVENTS: Final = (
    EventDefinition(CASE_CREATED, CASE_CREATED_VERSION),
    EventDefinition(CASE_STATUS_CHANGED, CASE_STATUS_CHANGED_VERSION),
    EventDefinition(MODERATION_ACTION_APPLIED, MODERATION_ACTION_APPLIED_VERSION),
    EventDefinition(MODERATION_ACTION_REVERTED, MODERATION_ACTION_REVERTED_VERSION),
    EventDefinition(MODERATION_ACTION_ENDED, MODERATION_ACTION_ENDED_VERSION),
    EventDefinition(MODERATION_ACTION_FINALIZED, MODERATION_ACTION_FINALIZED_VERSION),
    EventDefinition(AUTOMATED_DECISION_APPLIED, AUTOMATED_DECISION_APPLIED_VERSION),
    EventDefinition(AUTOMATED_DECISION_LIFTED, AUTOMATED_DECISION_LIFTED_VERSION),
    EventDefinition(AGE_CHECK_EXPIRED, AGE_CHECK_EXPIRED_VERSION),
    EventDefinition(AGE_CHECK_CONFIRMED, AGE_CHECK_CONFIRMED_VERSION),
    EventDefinition(STOP_WORD_CHANGED, STOP_WORD_CHANGED_VERSION),
    EventDefinition(CASE_PURGED, CASE_PURGED_VERSION),
)


def case_created_event(case: NewCase, *, target_title: str) -> DomainEvent:
    """`reports.case.created` v1: a case was opened (reports.md §6.1).

    Carries the reporter id for the notifications and requests consumers; never the report text
    or the evidence ids.
    """
    return DomainEvent(
        name=CASE_CREATED,
        version=CASE_CREATED_VERSION,
        aggregate_id=case.id,
        payload={
            "case_id": case.id,
            "case_number": case.case_number,
            "kind": case.kind.value,
            "source": case.source.value,
            "reporter_user_id": case.reporter_user_id,
            "target_type": case.target_type.value,
            "target_id": case.target_id,
            "target_owner_user_id": case.target_owner_user_id,
            "target_title": target_title,
            "category": case.category.value,
            "severity": None if case.severity is None else case.severity.value,
            "status": case.status.value,
            "created_at": case.created_at,
            "due_at": case.due_at,
            "review_due_at": case.review_due_at,
            "appeal_subject_type": None,
            "appeal_subject_id": None,
        },
    )
