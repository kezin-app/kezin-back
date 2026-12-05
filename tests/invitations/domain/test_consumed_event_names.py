from app.common.contracts import events_events
from app.modules.events.domain import events as emitted


def test_the_consumed_event_names_and_versions_match_what_events_declares() -> None:
    declared = {event.name: event.version for event in emitted.EVENTS_EVENTS}

    assert declared[events_events.EVENT_PUBLISHED] == events_events.EVENT_PUBLISHED_VERSION
    assert declared[events_events.EVENT_CHANGED] == events_events.EVENT_CHANGED_VERSION
    assert declared[events_events.EVENT_CANCELLED] == events_events.EVENT_CANCELLED_VERSION


def test_the_consumed_reports_event_versions_match_what_reports_declares() -> None:
    from app.common.contracts import reports_events
    from app.modules.reports.domain import events as reports

    declared = {event.name: event.version for event in reports.REPORTS_EVENTS}

    for name, version in (
        (
            reports_events.AUTOMATED_DECISION_APPLIED,
            reports_events.AUTOMATED_DECISION_APPLIED_VERSION,
        ),
        (
            reports_events.AUTOMATED_DECISION_LIFTED,
            reports_events.AUTOMATED_DECISION_LIFTED_VERSION,
        ),
        (reports_events.CASE_CREATED, reports_events.CASE_CREATED_VERSION),
    ):
        assert declared[name] == version


def test_the_consumed_blocks_event_matches_what_blocks_declares() -> None:
    from app.common.contracts import blocks_events
    from app.modules.blocks.domain import events as blocks

    declared = {event.name: event.version for event in blocks.BLOCKS_EVENTS}

    assert declared[blocks_events.BLOCK_CREATED] == blocks_events.BLOCK_CREATED_VERSION
