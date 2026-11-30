from app.common.contracts import events_events, reports_events
from app.core import dependencies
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


def test_consumed_events_of_events_are_declared_as_placeholders() -> None:
    declared = {d.name: d.version for d in events_events.EVENTS_EVENTS}

    assert declared == {
        "events.event.published": 2,
        "events.event.review_requested": 2,
        "events.event.hidden": 2,
        "events.event.unpublished": 2,
        "events.moderation_action.rejected": 1,
    }


def test_composition_registers_reports_events_and_the_events_placeholders() -> None:
    assert dependencies.MODULE_EVENTS["reports"] == events.REPORTS_EVENTS
    assert dependencies.MODULE_EVENTS["events"] == events_events.EVENTS_EVENTS
    dependencies.build_event_registry()
