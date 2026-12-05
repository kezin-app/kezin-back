"""The daily reconciliation (story 22-5) on in-memory doubles and a stub
`AttendanceMetricsReader`: a closed week, a changed recording status and a failing reader."""

import asyncio
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_metrics import EventAttendanceMetrics
from app.common.contracts.attendance_records import RecordingStatus
from app.modules.analytics.application.use_cases.recalculate_metrics import (
    RecalculateMetricsUseCase,
    RecalculationOutcome,
)
from app.modules.analytics.domain.entities import EventMetric
from app.modules.analytics.domain.enums import MetricRecordingStatus
from tests.analytics.fakes import (
    RUN_AT,
    START_AT,
    WEEK,
    WRITTEN_AT,
    FakeEventReader,
    InMemoryEventMetricRepository,
    InMemoryWeeklyMetricRepository,
    StubAttendanceMetricsReader,
    listed_metrics,
    make_event_facts,
    make_event_metric,
)


class FakeUnitOfWork:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.append("commit")

    async def rollback(self) -> None:
        self.log.append("rollback")


class FakeStateRepository:
    def __init__(self) -> None:
        self.last_recalculated_at: datetime | None = None

    async def set_last_recalculated_at(self, at: datetime) -> None:
        self.last_recalculated_at = at


class FailingEventMetricRepository(InMemoryEventMetricRepository):
    """Fails the save of one event, as a database error in its week would."""

    def __init__(self, failing_event_id: UUID, *metrics: EventMetric) -> None:
        super().__init__(*metrics)
        self.failing_event_id = failing_event_id

    async def save(self, metric: EventMetric) -> None:
        if metric.event_id == self.failing_event_id:
            raise RuntimeError("database error")
        await super().save(metric)


class Harness:
    def __init__(
        self,
        reader: StubAttendanceMetricsReader,
        *metrics: EventMetric,
        weeks: Mapping[date, int] | None = None,
        events: FakeEventReader | None = None,
        event_metrics: InMemoryEventMetricRepository | None = None,
    ) -> None:
        self.reader = reader
        self.log: list[str] = []
        reader.calls = self.log  # reader calls and sessions in one ordered log
        self.metrics = event_metrics or InMemoryEventMetricRepository(*metrics)
        self.weekly = InMemoryWeeklyMetricRepository(self.metrics.calls, weeks)
        self.state = FakeStateRepository()
        self.events = events or FakeEventReader()

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[AsyncSession]:
        self.log.append("session")
        yield cast(AsyncSession, object())

    def run(self, now: datetime = RUN_AT) -> RecalculationOutcome:
        use_case = RecalculateMetricsUseCase(
            self.reader,
            FakeUnitOfWork(self.log),
            self._session,
            event_metrics_for=lambda _session: self.metrics,
            weekly_metrics_for=lambda _session: self.weekly,
            state_for=lambda _session: self.state,
            events_for=lambda _session: self.events,
            unit_of_work_for=lambda _session: FakeUnitOfWork(self.log),
        )
        return asyncio.run(use_case.execute(now))


def test_a_closed_week_takes_the_corrected_counts() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)  # 3 records of 4, author, week 4
    reader = StubAttendanceMetricsReader(
        [listed_metrics(row, records=2, confirmations=3)], weeks={WEEK: 3}
    )
    harness = Harness(reader, row, weeks={WEEK: 4})

    outcome = harness.run()

    stored = harness.metrics.rows[row.event_id]
    assert (stored.participant_records, stored.confirmations) == (2, 3)
    assert stored.attendance_rate_percent == 67
    assert stored.updated_at == RUN_AT
    assert harness.weekly.weeks[WEEK] == (3, RUN_AT)
    assert outcome.updated == 1
    assert outcome.mismatches == 0
    assert harness.state.last_recalculated_at == RUN_AT
    assert outcome.recalculated is True


def test_a_changed_recording_status_drops_the_event_from_its_week() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    reader = StubAttendanceMetricsReader(
        [listed_metrics(row, status=RecordingStatus.NOT_RECORDED, records=0, confirmations=4)]
    )
    harness = Harness(reader, row, weeks={WEEK: 4})

    harness.run()

    stored = harness.metrics.rows[row.event_id]
    assert stored.recording_status is MetricRecordingStatus.NOT_RECORDED
    assert stored.author_record is False
    assert stored.attendance_rate_percent is None
    assert harness.weekly.weeks[WEEK] == (0, RUN_AT)


def test_a_failing_reader_aborts_the_run_before_any_write() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    harness = Harness(StubAttendanceMetricsReader(fail=True), row, weeks={WEEK: 4})

    with pytest.raises(ConnectionError):
        harness.run()

    assert harness.metrics.rows == {row.event_id: row}
    assert harness.weekly.weeks == {WEEK: (4, None)}
    assert harness.state.last_recalculated_at is None
    assert harness.log == ["list"]


def test_a_failing_weekly_read_aborts_the_run_before_any_write() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    reader = StubAttendanceMetricsReader([listed_metrics(row, records=1)], fail_weekly=True)
    harness = Harness(reader, row, weeks={WEEK: 4})

    with pytest.raises(ConnectionError):
        harness.run()

    assert harness.metrics.rows == {row.event_id: row}
    assert harness.state.last_recalculated_at is None
    assert "session" not in harness.log


def test_every_reader_call_happens_before_the_first_session() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    harness = Harness(StubAttendanceMetricsReader([listed_metrics(row)]), row)

    outcome = harness.run()

    listing_end = harness.log.index("rollback")  # the listing transaction ends first
    reader_calls = harness.log[:listing_end]
    assert reader_calls[0] == "list"
    assert len(reader_calls) == 1 + len(set(reader_calls[1:]))
    assert all(call.startswith("weekly:") for call in reader_calls[1:])
    assert f"weekly:{WEEK}" in reader_calls
    assert not any(call.startswith(("list", "weekly:")) for call in harness.log[listing_end:])
    assert harness.log[listing_end + 1] == "session"
    assert harness.reader.listed[0][1] == RUN_AT
    assert outcome.updated == 0
    assert "save:" + str(row.event_id) not in harness.metrics.calls


def test_a_row_the_reader_does_not_list_is_kept() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    harness = Harness(StubAttendanceMetricsReader(weeks={WEEK: 4}), row, weeks={WEEK: 4})

    harness.run()

    assert harness.metrics.rows == {row.event_id: row}


def test_a_moved_start_recomputes_both_weeks() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    earlier_week = WEEK - timedelta(weeks=1)
    reader = StubAttendanceMetricsReader(
        [listed_metrics(row, start_at=START_AT - timedelta(weeks=1))], weeks={earlier_week: 4}
    )
    harness = Harness(reader, row, weeks={WEEK: 4})

    outcome = harness.run()

    assert harness.metrics.rows[row.event_id].week_start == earlier_week
    assert harness.weekly.weeks[WEEK] == (0, RUN_AT)
    assert harness.weekly.weeks[earlier_week] == (4, RUN_AT)
    assert outcome.mismatches == 0


def test_a_missing_evaluated_row_is_created_from_event_facts() -> None:
    facts = make_event_facts(capacity=12)
    listed = EventAttendanceMetrics(
        event_id=facts.event_id,
        start_at=START_AT,
        recording_status=RecordingStatus.RECORDED,
        participant_records=4,
        confirmations=5,
        attendance_rate_percent=80,
    )
    harness = Harness(
        StubAttendanceMetricsReader([listed], weeks={WEEK: 5}), events=FakeEventReader(facts)
    )

    outcome = harness.run()

    row = harness.metrics.rows[facts.event_id]
    assert (row.capacity, row.category_id) == (12, facts.category_id)
    assert (row.participant_records, row.author_record, row.attendance_rate_percent) == (
        4,
        True,
        80,
    )
    assert (row.participants_at_start, row.fill_rate_percent) == (None, None)
    assert harness.weekly.weeks[WEEK] == (5, RUN_AT)
    assert outcome.created == 1


@pytest.mark.parametrize("case", ["unknown", "cancelled", "pending"])
def test_a_missing_row_without_usable_facts_is_not_created(case: str) -> None:
    facts = make_event_facts(state="cancelled" if case == "cancelled" else "published")
    listed = EventAttendanceMetrics(
        event_id=facts.event_id,
        start_at=START_AT,
        recording_status=RecordingStatus.PENDING if case == "pending" else RecordingStatus.RECORDED,
        participant_records=2,
        confirmations=2,
        attendance_rate_percent=100,
    )
    events = FakeEventReader() if case == "unknown" else FakeEventReader(facts)
    harness = Harness(StubAttendanceMetricsReader([listed]), events=events)

    outcome = harness.run()

    assert harness.metrics.rows == {}
    assert WEEK not in harness.weekly.weeks
    assert outcome.skipped_without_facts == 1


def test_a_row_written_after_the_run_read_attendances_is_left_alone() -> None:
    newer = make_event_metric(updated_at=RUN_AT + timedelta(seconds=5))
    reader = StubAttendanceMetricsReader([listed_metrics(newer, records=1)], weeks={WEEK: 4})
    harness = Harness(reader, newer, weeks={WEEK: 4})

    outcome = harness.run()

    assert harness.metrics.rows[newer.event_id] == newer
    assert outcome.skipped_newer == 1


def test_a_week_that_differs_from_attendances_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    reader = StubAttendanceMetricsReader([listed_metrics(row)], weeks={WEEK: 6})
    harness = Harness(reader, row, weeks={WEEK: 4})

    with caplog.at_level(logging.INFO):
        outcome = harness.run()

    assert outcome.mismatches == 1
    mismatch = [
        record for record in caplog.records if "analytics_weekly_mismatch" in record.message
    ]
    assert len(mismatch) == 1
    assert mismatch[0].levelno == logging.ERROR
    assert mismatch[0].getMessage() == (
        f"analytics_weekly_mismatch week={WEEK} analytics=4 attendances=6"
    )
    assert str(row.event_id) not in caplog.text
    assert harness.state.last_recalculated_at == RUN_AT


def test_a_failing_week_is_rolled_back_and_the_state_is_kept() -> None:
    first_id, failing_id = sorted([uuid4(), uuid4()])
    updated = make_event_metric(event_id=first_id, updated_at=WRITTEN_AT)
    failing = make_event_metric(event_id=failing_id, updated_at=WRITTEN_AT)
    other_week = WEEK - timedelta(weeks=1)
    other = make_event_metric(start_at=START_AT - timedelta(weeks=1), updated_at=WRITTEN_AT)
    reader = StubAttendanceMetricsReader(
        [
            listed_metrics(updated, records=1),
            listed_metrics(failing, records=1),
            listed_metrics(other, records=1),
        ],
        weeks={WEEK: 4, other_week: 2},
    )
    repository = FailingEventMetricRepository(failing_id, updated, failing, other)
    harness = Harness(reader, weeks={WEEK: 8, other_week: 4}, event_metrics=repository)

    outcome = harness.run()

    assert outcome.weeks_failed == 1
    # The failing week saved its first event, then its session rolled back without a commit.
    assert f"save:{first_id}" in repository.calls
    week_session = harness.log.index("rollback", harness.log.index("rollback") + 1)
    last_session = max(
        i for i, entry in enumerate(harness.log[:week_session]) if entry == "session"
    )
    assert "commit" not in harness.log[last_session:week_session]
    assert harness.weekly.weeks[WEEK] == (8, None)
    assert repository.rows[other.event_id].participant_records == 1
    assert harness.weekly.weeks[other_week] == (2, RUN_AT)
    assert harness.state.last_recalculated_at is None
    assert outcome.recalculated is False
    # The failed week is not compared with attendances.
    assert outcome.mismatches == 0
    assert outcome.weeks_not_compared == 1


def test_a_week_with_a_pending_event_is_not_compared(caplog: pytest.LogCaptureFixture) -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    pending = make_event_metric(
        recording_status=MetricRecordingStatus.PENDING,
        participant_records=0,
        author_record=False,
        confirmations=None,
        attendance_rate_percent=None,
        updated_at=WRITTEN_AT,
    )
    reader = StubAttendanceMetricsReader(
        [
            listed_metrics(row),
            listed_metrics(pending, status=RecordingStatus.PENDING, records=2),
        ],
        weeks={WEEK: 6},  # attendances already counts the pending event's two records
    )
    harness = Harness(reader, row, pending, weeks={WEEK: 4})

    outcome = harness.run()

    assert outcome.mismatches == 0
    assert outcome.weeks_not_compared == 1
    assert "analytics_weekly_mismatch" not in caplog.text
    assert harness.state.last_recalculated_at == RUN_AT


def test_events_of_a_week_are_locked_in_ascending_order_before_the_week() -> None:
    first, second = sorted([uuid4(), uuid4()])
    rows = [
        make_event_metric(event_id=event_id, updated_at=WRITTEN_AT) for event_id in (second, first)
    ]
    reader = StubAttendanceMetricsReader([listed_metrics(row, records=1) for row in rows])
    harness = Harness(reader, *rows)

    harness.run()

    calls = harness.metrics.calls
    previous_week = f"lock_week:{WEEK - timedelta(weeks=1)}"
    assert (
        calls.index(previous_week)
        < calls.index(f"lock_event:{first}")
        < calls.index(f"lock_event:{second}")
        < calls.index(f"lock_week:{WEEK}")
    )


def test_an_unchanged_week_keeps_its_row() -> None:
    row = make_event_metric(updated_at=WRITTEN_AT)
    harness = Harness(StubAttendanceMetricsReader([listed_metrics(row)], weeks={WEEK: 4}), row)
    harness.weekly.weeks[WEEK] = (4, WRITTEN_AT)

    harness.run()

    assert harness.weekly.weeks[WEEK] == (4, WRITTEN_AT)
    assert harness.metrics.rows[row.event_id] == row
