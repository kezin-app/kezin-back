from app.common.contracts import reports_events
from app.core import dependencies
from app.modules.events.domain import events as events_domain
from app.modules.reports.domain import events

EMITTED_BY_REPORTS = {
    "reports.case.created": 1,
    "reports.case.status_changed": 1,
    "reports.moderation_action.applied": 3,
    "reports.moderation_action.reverted": 2,
    "reports.moderation_action.ended": 2,
    "reports.moderation_action.finalized": 1,
    "reports.automated_decision.applied": 1,
    "reports.automated_decision.lifted": 2,
    "reports.age_check.expired": 1,
    "reports.age_check.confirmed": 1,
    "reports.stop_word.changed": 1,
    "reports.case.purged": 1,
}


def test_reports_declares_the_twelve_events_it_emits() -> None:
    declared = {definition.name: definition.version for definition in events.REPORTS_EVENTS}

    assert declared == EMITTED_BY_REPORTS


def test_constants_users_imports_equal_the_module_declarations() -> None:
    pairs = [
        (reports_events.MODERATION_ACTION_APPLIED, events.MODERATION_ACTION_APPLIED),
        (
            reports_events.MODERATION_ACTION_APPLIED_VERSION,
            events.MODERATION_ACTION_APPLIED_VERSION,
        ),
        (reports_events.MODERATION_ACTION_REVERTED, events.MODERATION_ACTION_REVERTED),
        (
            reports_events.MODERATION_ACTION_REVERTED_VERSION,
            events.MODERATION_ACTION_REVERTED_VERSION,
        ),
        (reports_events.MODERATION_ACTION_ENDED, events.MODERATION_ACTION_ENDED),
        (reports_events.MODERATION_ACTION_ENDED_VERSION, events.MODERATION_ACTION_ENDED_VERSION),
        (reports_events.AGE_CHECK_EXPIRED, events.AGE_CHECK_EXPIRED),
        (reports_events.AGE_CHECK_EXPIRED_VERSION, events.AGE_CHECK_EXPIRED_VERSION),
        (reports_events.AGE_CHECK_CONFIRMED, events.AGE_CHECK_CONFIRMED),
        (reports_events.AGE_CHECK_CONFIRMED_VERSION, events.AGE_CHECK_CONFIRMED_VERSION),
    ]

    assert all(contract == module for contract, module in pairs)


def test_consumed_events_of_events_are_declared_by_the_events_module() -> None:
    declared = {d.name: d.version for d in events_domain.EVENTS_EVENTS}

    assert (
        declared.items()
        >= {
            "events.event.published": 2,
            "events.event.review_requested": 2,
            "events.event.hidden": 2,
            "events.event.unpublished": 2,
            "events.moderation_action.rejected": 1,
        }.items()
    )


def test_composition_registers_reports_events_and_the_events_events() -> None:
    assert dependencies.MODULE_EVENTS["reports"] == events.REPORTS_EVENTS
    assert dependencies.MODULE_EVENTS["events"] == events_domain.EVENTS_EVENTS
    dependencies.build_event_registry()


def test_case_created_event_carries_the_acknowledgment_and_never_the_text() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from app.modules.reports.domain.entities import NewCase
    from app.modules.reports.domain.enums import (
        CaseKind,
        CaseSource,
        CaseStatus,
        Category,
        Severity,
        TargetType,
    )

    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    case = NewCase(
        id=uuid4(),
        case_number="KZ-2026-000001",
        kind=CaseKind.REPORT,
        source=CaseSource.APP,
        reporter_user_id=uuid4(),
        reporter_email=None,
        target_type=TargetType.USER,
        target_id=uuid4(),
        target_owner_user_id=uuid4(),
        snapshot_id=uuid4(),
        category=Category.R6,
        severity=Severity.S2,
        description="x" * 20,
        happened_offline=False,
        offline_date=None,
        contact_allowed=False,
        is_depicted_person=False,
        status=CaseStatus.RECEIVED,
        due_at=now,
        triage_due_at=now,
        target_due_at=now,
        review_due_at=None,
        created_at=now,
    )

    event = events.case_created_event(case, target_title="Aigerim")

    assert (event.name, event.version, event.aggregate_id) == ("reports.case.created", 1, case.id)
    assert event.payload["target_title"] == "Aigerim"
    assert event.payload["severity"] == "s2" and event.payload["status"] == "received"
    assert "description" not in event.payload and "evidence_media_ids" not in event.payload


def test_status_changed_event_carries_the_move_and_never_the_reply_text() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from app.modules.reports.domain.entities import CaseStatusChange
    from app.modules.reports.domain.enums import (
        CaseKind,
        CaseOutcome,
        CaseStatus,
    )

    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    reporter = uuid4()
    change = CaseStatusChange(
        case_id=uuid4(),
        case_number="KZ-2026-000001",
        kind=CaseKind.REPORT,
        reporter_user_id=reporter,
        reporter_email=None,
        previous_status=CaseStatus.ANSWERED,
        status=CaseStatus.CLOSED,
        outcome=CaseOutcome.ACTION_TAKEN,
        appeal_outcome=None,
        appeal_until=now,
        notify_subject_user_id=reporter,
        occurred_at=now,
    )

    event = events.case_status_changed_event(change)

    assert (event.name, event.version, event.aggregate_id) == (
        "reports.case.status_changed",
        1,
        change.case_id,
    )
    assert event.payload["previous_status"] == "answered" and event.payload["status"] == "closed"
    assert event.payload["outcome"] == "action_taken" and event.payload["appeal_outcome"] is None
    assert event.payload["notify_subject_user_id"] == reporter
    assert "reply_text" not in event.payload


def test_stop_word_changed_event_carries_the_term_and_the_actor() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from app.modules.reports.domain.entities import StopWordRecord
    from app.modules.reports.domain.enums import (
        StopWordChange,
        StopWordLanguage,
        StopWordSeverity,
    )

    now = datetime(2026, 12, 5, 10, tzinfo=UTC)
    actor = uuid4()
    word = StopWordRecord(
        id=uuid4(),
        term="Знакомства",
        normalized_term="знакомства",
        language=StopWordLanguage.RU,
        severity=StopWordSeverity.AMBIGUOUS,
        added_by_staff_id=actor,
        added_at=now,
        updated_by_staff_id=None,
        updated_at=None,
        archived_at=None,
    )

    event = events.stop_word_changed_event(
        word, change=StopWordChange.ADDED, actor_staff_id=actor, occurred_at=now
    )

    assert (event.name, event.version, event.aggregate_id) == (
        "reports.stop_word.changed",
        1,
        word.id,
    )
    assert event.payload == {
        "stop_word_id": word.id,
        "change": "added",
        "term": "Знакомства",
        "language": "ru",
        "severity": "ambiguous",
        "actor_staff_id": actor,
        "occurred_at": now,
    }
