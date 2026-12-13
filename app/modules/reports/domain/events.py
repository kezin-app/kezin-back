"""Events reports emits through the platform outbox (`_events.md`); registered in app/core.

Only the declarations live here; each story adds the builders of the events it emits. The
names and versions of the five events users consumes are also held by
`app/common/contracts/reports_events.py`, and a unit test compares them.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.reports.domain.entities import (
    AutomatedDecisionRecord,
    CaseStatusChange,
    ModerationActionRecord,
    NewAutomatedDecision,
    NewCase,
    NewModerationAction,
    StopWordRecord,
)
from app.modules.reports.domain.enums import LiftReason, StopWordChange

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
            "category": None if case.category is None else case.category.value,
            "severity": None if case.severity is None else case.severity.value,
            "status": case.status.value,
            "created_at": case.created_at,
            "due_at": case.due_at,
            "review_due_at": case.review_due_at,
            "appeal_subject_type": (
                None if case.appeal_subject_type is None else case.appeal_subject_type.value
            ),
            "appeal_subject_id": case.appeal_of_case_id
            or case.appeal_of_action_id
            or case.appeal_of_automated_decision_id,
        },
    )


def case_status_changed_event(change: CaseStatusChange) -> DomainEvent:
    """`reports.case.status_changed` v1: the case left `previous_status` (reports.md §6.1).

    Carries what the requests and notifications consumers show; never the reply text. For a
    staff-opened case `notify_subject_user_id` is null.
    """
    return DomainEvent(
        name=CASE_STATUS_CHANGED,
        version=CASE_STATUS_CHANGED_VERSION,
        aggregate_id=change.case_id,
        payload={
            "case_id": change.case_id,
            "case_number": change.case_number,
            "kind": change.kind.value,
            "reporter_user_id": change.reporter_user_id,
            "reporter_email": change.reporter_email,
            "previous_status": change.previous_status.value,
            "status": change.status.value,
            "outcome": None if change.outcome is None else change.outcome.value,
            "appeal_outcome": (
                None if change.appeal_outcome is None else change.appeal_outcome.value
            ),
            "appeal_until": change.appeal_until,
            "notify_subject_user_id": change.notify_subject_user_id,
            "occurred_at": change.occurred_at,
        },
    )


def moderation_action_applied_event(
    action: NewModerationAction | ModerationActionRecord, *, occurred_at: datetime
) -> DomainEvent:
    """`reports.moderation_action.applied` v3: a staff or system action took effect, or a
    scheduled ban started (reports.md §6.1). The reason text is never in the payload."""
    return DomainEvent(
        name=MODERATION_ACTION_APPLIED,
        version=MODERATION_ACTION_APPLIED_VERSION,
        aggregate_id=action.id,
        payload={
            "action_id": action.id,
            "case_id": action.case_id,
            "group_id": action.group_id,
            "actor_kind": action.actor_kind.value,
            "action_type": action.action_type.value,
            "restriction_kind": (
                None if action.restriction_kind is None else action.restriction_kind.value
            ),
            "target_type": action.target_type.value,
            "target_id": action.target_id,
            "subject_user_id": action.subject_user_id,
            "expected_target_state": action.expected_target_state,
            "review_round": action.review_round,
            "rule_code": action.rule_code,
            "severity": None if action.severity is None else action.severity.value,
            "is_interim": action.is_interim,
            "is_suspected_minor": action.is_suspected_minor,
            "starts_at": action.starts_at,
            "ends_at": action.ends_at,
            "appeal_until": action.appeal_until,
            "occurred_at": occurred_at,
        },
    )


def moderation_action_reverted_event(
    restore: NewModerationAction,
    reverted: ModerationActionRecord,
    *,
    lift_reason: LiftReason,
    occurred_at: datetime,
) -> DomainEvent:
    """`reports.moderation_action.reverted` v2: a `restore` row reversed `reverted`.

    `reverted_was_applied` is false for a scheduled ban cancelled before it started: no
    `applied` was emitted for it, so its subject was never told (BRQ-13 A5)."""
    return DomainEvent(
        name=MODERATION_ACTION_REVERTED,
        version=MODERATION_ACTION_REVERTED_VERSION,
        aggregate_id=restore.id,
        payload={
            "action_id": restore.id,
            "reverted_action_id": reverted.id,
            "reverted_action_type": reverted.action_type.value,
            "reverted_was_applied": reverted.applied_emitted_at is not None,
            "restriction_kind": (
                None if reverted.restriction_kind is None else reverted.restriction_kind.value
            ),
            "target_type": reverted.target_type.value,
            "target_id": reverted.target_id,
            "subject_user_id": reverted.subject_user_id,
            "lift_reason": lift_reason.value,
            "occurred_at": occurred_at,
        },
    )


def moderation_action_ended_event(
    action: ModerationActionRecord, *, ended_at: datetime
) -> DomainEvent:
    """`reports.moderation_action.ended` v2: a timed action reached `ends_at` (AD-17)."""
    return DomainEvent(
        name=MODERATION_ACTION_ENDED,
        version=MODERATION_ACTION_ENDED_VERSION,
        aggregate_id=action.id,
        payload={
            "action_id": action.id,
            "action_type": action.action_type.value,
            "restriction_kind": (
                None if action.restriction_kind is None else action.restriction_kind.value
            ),
            "target_type": action.target_type.value,
            "target_id": action.target_id,
            "subject_user_id": action.subject_user_id,
            "lift_reason": LiftReason.EXPIRED.value,
            "ended_at": ended_at,
        },
    )


def moderation_action_finalized_event(action: ModerationActionRecord) -> DomainEvent:
    """`reports.moderation_action.finalized` v1: the appeal window closed or the decision was
    confirmed; media then removes the image (BRQ-11 R10; BRQ-13 A18)."""
    return DomainEvent(
        name=MODERATION_ACTION_FINALIZED,
        version=MODERATION_ACTION_FINALIZED_VERSION,
        aggregate_id=action.id,
        payload={
            "action_id": action.id,
            "action_type": action.action_type.value,
            "target_type": action.target_type.value,
            "target_id": action.target_id,
            "subject_user_id": action.subject_user_id,
        },
    )


def case_purged_event(
    *, case_ids: tuple[UUID, ...], media_ids: tuple[UUID, ...], purged_at: datetime
) -> DomainEvent:
    """`reports.case.purged` v1: retention ended and the cases were deleted; media deletes the
    listed images (reports.md §6.1; BRQ-11 R9)."""
    return DomainEvent(
        name=CASE_PURGED,
        version=CASE_PURGED_VERSION,
        aggregate_id=case_ids[0],
        payload={
            "case_ids": list(case_ids),
            "media_ids": list(media_ids),
            "purged_at": purged_at,
        },
    )


def age_check_expired_event(action: ModerationActionRecord, *, expired_at: datetime) -> DomainEvent:
    """`reports.age_check.expired` v1: the suspected minor did not refute within 7 days."""
    return DomainEvent(
        name=AGE_CHECK_EXPIRED,
        version=AGE_CHECK_EXPIRED_VERSION,
        aggregate_id=action.id,
        payload={
            "action_id": action.id,
            "user_id": action.subject_user_id,
            "expired_at": expired_at,
        },
    )


def age_check_confirmed_event(
    action: ModerationActionRecord, *, confirmed_at: datetime
) -> DomainEvent:
    """`reports.age_check.confirmed` v1: a moderator confirmed the suspected minor (BRQ-13 A7;
    admin-surface CR 12). Users starts the `under_age` deletion, as for `expired`."""
    return DomainEvent(
        name=AGE_CHECK_CONFIRMED,
        version=AGE_CHECK_CONFIRMED_VERSION,
        aggregate_id=action.id,
        payload={
            "action_id": action.id,
            "user_id": action.subject_user_id,
            "confirmed_at": confirmed_at,
        },
    )


def automated_decision_applied_event(decision: NewAutomatedDecision) -> DomainEvent:
    """`reports.automated_decision.applied` v1: a measure was recorded (reports.md §6.1).

    The automated-decision notice is open for an objection while the decision is applied, so
    there is no `appeal_until`. Protected attributes are never inputs (R7).
    """
    return DomainEvent(
        name=AUTOMATED_DECISION_APPLIED,
        version=AUTOMATED_DECISION_APPLIED_VERSION,
        aggregate_id=decision.id,
        payload={
            "automated_decision_id": decision.id,
            "user_id": decision.user_id,
            "decision_type": decision.decision_type.value,
            "subject_type": decision.subject_type,
            "subject_id": decision.subject_id,
            "metric_name": decision.metric_name,
            "metric_value": decision.metric_value,
            "threshold": decision.threshold,
            "unit": decision.unit,
            "applied_at": decision.applied_at,
            "ends_at": decision.ends_at,
            "appeal_until": None,
        },
    )


def automated_decision_lifted_event(
    decision: AutomatedDecisionRecord, *, lift_reason: LiftReason, lifted_at: datetime
) -> DomainEvent:
    """`reports.automated_decision.lifted` v2: whatever the reason, every projection applies it."""
    return DomainEvent(
        name=AUTOMATED_DECISION_LIFTED,
        version=AUTOMATED_DECISION_LIFTED_VERSION,
        aggregate_id=decision.id,
        payload={
            "automated_decision_id": decision.id,
            "user_id": decision.user_id,
            "decision_type": decision.decision_type.value,
            "subject_id": decision.subject_id,
            "lift_reason": lift_reason.value,
            "lifted_at": lifted_at,
        },
    )


def stop_word_changed_event(
    word: StopWordRecord, *, change: StopWordChange, actor_staff_id: UUID, occurred_at: datetime
) -> DomainEvent:
    """`reports.stop_word.changed` v1: a moderator added, updated or archived a term
    (reports.md §6.1). Only reports reloads its screening cache from it; the audit entry is
    written by the use case (admin-surface CR 14)."""
    return DomainEvent(
        name=STOP_WORD_CHANGED,
        version=STOP_WORD_CHANGED_VERSION,
        aggregate_id=word.id,
        payload={
            "stop_word_id": word.id,
            "change": change.value,
            "term": word.term,
            "language": word.language.value,
            "severity": word.severity.value,
            "actor_staff_id": actor_staff_id,
            "occurred_at": occurred_at,
        },
    )
