"""`ExportMetricsUseCase` (story 22-8) on in-memory doubles: the period is checked before anything
is written, the `csv_export` access entry is recorded on the request session before the read of
every row (the screen query without a page), the commit comes last, and any failure after the
entry rolls it back with the export."""

import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.exceptions.base import ForbiddenError
from app.modules.analytics.application.dto import EventMetricsQuery
from app.modules.analytics.application.use_cases.export_metrics import ExportMetricsUseCase
from app.modules.analytics.domain.entities import (
    EventMetric,
    EventMetricFilter,
    MetricsOrder,
    MetricsPeriod,
    MetricsWindow,
    WeeklyMetric,
)
from app.modules.analytics.domain.enums import EventType, MetricsExportBlock
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from tests.analytics.fakes import NOW, WEEK, make_event_metric

FIRST = date(2026, 11, 1)
LAST = date(2026, 12, 31)
STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
SESSION = cast(AsyncSession, object())


class Journal(list[str]):
    pass


class Weeks:
    def __init__(self, journal: Journal, *weeks: WeeklyMetric) -> None:
        self.journal, self.weeks = journal, list(weeks)
        self.calls: list[tuple[MetricsPeriod, MetricsOrder, MetricsWindow]] = []

    async def list_weeks(
        self, period: MetricsPeriod, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[WeeklyMetric], int]:
        self.journal.append("read")
        self.calls.append((period, order, window))
        return self.weeks, len(self.weeks)


class Events:
    def __init__(self, journal: Journal, *metrics: EventMetric) -> None:
        self.journal, self.metrics = journal, list(metrics)
        self.calls: list[tuple[EventMetricFilter, MetricsOrder, MetricsWindow]] = []

    async def list_metrics(
        self, filters: EventMetricFilter, order: MetricsOrder, window: MetricsWindow
    ) -> tuple[list[EventMetric], int]:
        self.journal.append("read")
        self.calls.append((filters, order, window))
        return self.metrics, len(self.metrics)


class Catalogs:
    def __init__(self, journal: Journal, *, fails: bool = False) -> None:
        self.journal, self.fails = journal, fails

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        if self.fails:
            raise ConnectionError("catalog unavailable")
        return {
            item_id: CatalogItemValue(id=item_id, name="Hiking", slug="hiking", is_active=True)
            for item_id in ids
        }


class Audit:
    def __init__(self, journal: Journal) -> None:
        self.journal = journal
        self.entries: list[tuple[object, AuditAccessInput]] = []

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        raise AssertionError("an export records an access entry, not an action")

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        self.journal.append("audit")
        self.entries.append((session, entry))
        return uuid4()


class Credentials:
    def __init__(self, *, known: bool = True) -> None:
        self.known = known

    async def get_staff_accounts(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        if not self.known:
            return {}
        return {
            user_id: StaffAccountState("admin@example.test", "active", False, None)
            for user_id in user_ids
        }


class UnitOfWork:
    def __init__(self, journal: Journal) -> None:
        self.journal = journal

    async def commit(self) -> None:
        self.journal.append("commit")

    async def rollback(self) -> None:
        self.journal.append("rollback")


def _use_case(
    journal: Journal,
    *,
    weeks: Weeks | None = None,
    events: Events | None = None,
    catalogs: Catalogs | None = None,
    audit: Audit | None = None,
    credentials: Credentials | None = None,
) -> ExportMetricsUseCase:
    context = AdminAuditContext(
        service=audit or Audit(journal),
        session_maker=cast(Any, None),
        credentials=credentials or Credentials(),
    )
    return ExportMetricsUseCase(
        weeks or Weeks(journal),  # type: ignore[arg-type]
        events or Events(journal),  # type: ignore[arg-type]
        catalogs or Catalogs(journal),  # type: ignore[arg-type]
        context,
        SESSION,
        UnitOfWork(journal),
    )


def test_the_weekly_export_logs_the_access_then_reads_every_week_and_commits() -> None:
    journal = Journal()
    audit = Audit(journal)
    weeks = Weeks(
        journal, WeeklyMetric(week_start=WEEK, weekly_attended_participations=5, updated_at=NOW)
    )

    text = asyncio.run(
        _use_case(journal, weeks=weeks, audit=audit).execute(
            STAFF,
            MetricsExportBlock.WEEKLY,
            EventMetricsQuery(first_day=FIRST, last_day=LAST, event_type=EventType.PUBLIC),
        )
    )

    assert text == "week_start,weekly_attended_participations\r\n2026-11-30,5\r\n"
    assert journal == ["audit", "read", "commit"]
    assert weeks.calls == [
        (MetricsPeriod(FIRST, LAST), MetricsOrder("week_start", descending=True), MetricsWindow())
    ]
    session, entry = audit.entries[0]
    assert session is SESSION
    assert (entry.access_kind, entry.object_type, entry.object_id, entry.reason) == (
        "csv_export",
        "analytics_metrics",
        None,
        "weekly",
    )
    assert entry.details == {"block": "weekly", "from": "2026-11-01", "to": "2026-12-31"}
    assert (entry.actor.actor_id, entry.actor.actor_role) == (STAFF.user_id, "admin")


def test_the_events_export_passes_the_screen_filters_and_reads_every_row() -> None:
    journal = Journal()
    audit = Audit(journal)
    category_id = uuid4()
    events = Events(journal, make_event_metric(), make_event_metric())

    text = asyncio.run(
        _use_case(journal, events=events, audit=audit).execute(
            STAFF,
            MetricsExportBlock.EVENTS,
            EventMetricsQuery(
                first_day=FIRST,
                last_day=LAST,
                event_type=EventType.PRIVATE,
                category_id=category_id,
            ),
        )
    )

    assert len(text.splitlines()) == 3
    assert journal == ["audit", "read", "commit"]
    assert events.calls == [
        (
            EventMetricFilter(
                period=MetricsPeriod(FIRST, LAST),
                event_type=EventType.PRIVATE,
                category_id=category_id,
                recording_status=None,
            ),
            MetricsOrder("start_at", descending=True),
            MetricsWindow(),
        )
    ]
    assert audit.entries[0][1].details == {
        "block": "events",
        "from": "2026-11-01",
        "to": "2026-12-31",
        "event_type": "private",
        "category_id": str(category_id),
    }


def test_an_invalid_range_is_refused_before_the_access_entry() -> None:
    journal = Journal()

    with pytest.raises(AnalyticsRangeInvalidError):
        asyncio.run(
            _use_case(journal).execute(
                STAFF,
                MetricsExportBlock.EVENTS,
                EventMetricsQuery(first_day=FIRST, last_day=date(2028, 1, 1)),
            )
        )

    assert journal == []


def test_a_failed_read_rolls_the_access_entry_back() -> None:
    journal = Journal()
    events = Events(journal, make_event_metric())

    with pytest.raises(ConnectionError):
        asyncio.run(
            _use_case(journal, events=events, catalogs=Catalogs(journal, fails=True)).execute(
                STAFF,
                MetricsExportBlock.EVENTS,
                EventMetricsQuery(first_day=FIRST, last_day=LAST),
            )
        )

    assert journal == ["audit", "read", "rollback"]


def test_a_staff_member_without_credentials_is_refused_and_nothing_is_read() -> None:
    journal = Journal()

    with pytest.raises(ForbiddenError):
        asyncio.run(
            _use_case(journal, credentials=Credentials(known=False)).execute(
                STAFF,
                MetricsExportBlock.WEEKLY,
                EventMetricsQuery(first_day=FIRST, last_day=LAST),
            )
        )

    assert journal == ["rollback"]
