"""The attendances port readers and the data export over PostgreSQL (BRQ-06 R7, R8, R10, R11,
AC9, AC10, AC11; BRQ-02 R2, R3, R15, AC3, AC4, AC20, S6, R8).

The readers are the ones the composition root binds, built over a real session; rows are seeded
straight into the module's tables."""

import asyncio
import functools
import json
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.core.dependencies import (
    get_attendance_metrics_reader,
    get_attendance_record_reader,
    get_attendance_stats_reader,
    get_export_providers,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceEventStateModel,
    AttendanceRecordModel,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
ALMATY = ZoneInfo("Asia/Almaty")
PAST = datetime.now(UTC).replace(microsecond=0) - timedelta(days=10)
NO_STATS = ProfileAttendanceStats(0, 0, 0, 0, None)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _event(
    maker: SessionMaker,
    *,
    organizer_id: UUID | None = None,
    start_at: datetime = PAST,
    status: str = "recorded",
    confirmations: int | None = None,
    participants: int | list[UUID] = 0,
    author: bool = True,
    cancelled: bool = False,
) -> UUID:
    """An event state with its author record and active participant records."""
    event_id, organizer = uuid4(), organizer_id or uuid4()
    users = (
        [uuid4() for _ in range(participants)] if isinstance(participants, int) else participants
    )
    async with maker() as session:
        session.add(
            AttendanceEventStateModel(
                event_id=event_id,
                organizer_id=organizer,
                start_at=start_at,
                end_at=start_at + timedelta(hours=2),
                recording_status=status,
                confirmations_count=confirmations,
                cancelled_at=start_at if cancelled else None,
            )
        )
        if author:
            session.add(_record(event_id, organizer, ["author"], is_author=True))
        for user_id in users:
            session.add(_record(event_id, user_id, ["qr"]))
        await session.commit()
    return event_id


def _record(
    event_id: UUID,
    user_id: UUID,
    methods: list[str],
    *,
    is_author: bool = False,
    removed: bool = False,
    created_by: UUID | None = None,
) -> AttendanceRecordModel:
    return AttendanceRecordModel(
        event_id=event_id,
        user_id=user_id,
        is_author=is_author,
        methods=methods,
        created_by=created_by or user_id,
        removed_at=PAST + timedelta(hours=1) if removed else None,
    )


async def _add(maker: SessionMaker, *rows: Any) -> None:
    async with maker() as session:
        session.add_all(rows)
        await session.commit()


# --- AttendanceRecordReader ---------------------------------------------------------------------


@_async_test
async def test_a_participant_record_excludes_the_author_and_removed_records(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    author_only = await _event(maker, status="pending")
    with_participant = await _event(maker, status="pending", participants=1)
    removed_only = await _event(maker, status="pending")
    await _add(maker, _record(removed_only, uuid4(), ["checkoff"], removed=True))

    async with maker() as session:
        reader = get_attendance_record_reader(session)
        assert await reader.has_participant_record(author_only) is False
        assert await reader.has_participant_record(with_participant) is True
        assert await reader.has_participant_record(removed_only) is False
        assert await reader.has_participant_record(uuid4()) is False


@_async_test
async def test_recording_statuses_answer_every_event_asked(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    recorded = await _event(maker, status="recorded", participants=1)
    not_recorded = await _event(maker, status="not_recorded")
    pending = await _event(maker, status="pending")
    unknown = uuid4()

    async with maker() as session:
        reader = get_attendance_record_reader(session)
        statuses = await reader.get_recording_statuses([recorded, not_recorded, pending, unknown])
        assert await reader.get_recording_statuses([]) == {}

    assert statuses == {
        recorded: RecordingStatus.RECORDED,
        not_recorded: RecordingStatus.NOT_RECORDED,
        pending: RecordingStatus.PENDING,
        unknown: RecordingStatus.PENDING,
    }


@_async_test
async def test_user_records_count_active_records_the_author_record_included(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user = integration_session_maker, uuid4()
    attended = await _event(maker, participants=[user])
    held = await _event(maker, organizer_id=user)
    removed = await _event(maker)
    await _add(maker, _record(removed, user, ["checkoff"], removed=True))
    someone_elses = await _event(maker, participants=1)

    async with maker() as session:
        reader = get_attendance_record_reader(session)
        records = await reader.get_user_records(user, [attended, held, removed, someone_elses])
        assert await reader.get_user_records(user, []) == {}

    assert records == {attended: True, held: True, removed: False, someone_elses: False}


# --- AttendanceStatsReader ----------------------------------------------------------------------


@_async_test
async def test_events_attended_count_records_and_held_events_only_when_recorded(
    integration_session_maker: SessionMaker,
) -> None:
    """BRQ-02 AC20: three attended events and one recorded held event give «Посещено 4»."""
    maker, user = integration_session_maker, uuid4()
    for _ in range(3):
        await _event(maker, participants=[user])
    await _event(maker, participants=1)  # joined, no record of the user: does not count
    await _event(maker, organizer_id=user, participants=2)  # held, recorded
    await _event(maker, organizer_id=user, status="not_recorded")  # held, not recorded
    await _event(maker, organizer_id=user, status="pending")  # held, not evaluated yet
    await _event(maker, participants=[user], cancelled=True, status="pending")
    removed = await _event(maker, participants=1)
    await _add(maker, _record(removed, user, ["qr"], removed=True))

    async with maker() as session:
        stats = await get_attendance_stats_reader(session).get_profile_stats([user])

    assert stats[user].events_attended == 4


@_async_test
async def test_a_participant_record_counts_before_the_evaluation(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user = integration_session_maker, uuid4()
    await _event(maker, participants=[user], status="pending")

    async with maker() as session:
        stats = await get_attendance_stats_reader(session).get_profile_stats([user])

    assert stats[user].events_attended == 1


@_async_test
async def test_the_organizer_rate_uses_recorded_events_and_participant_records_only(
    integration_session_maker: SessionMaker,
) -> None:
    """BRQ-02 AC4 / BRQ-06 AC9: 10 recorded events, 80 records, 100 confirmations give 80 %; a
    not-recorded event and the Organizer's own records change nothing."""
    maker, organizer = integration_session_maker, uuid4()
    for _ in range(10):
        await _event(maker, organizer_id=organizer, participants=8, confirmations=10)
    await _event(maker, organizer_id=organizer, status="not_recorded", confirmations=12)
    await _event(maker, organizer_id=organizer, status="pending", participants=3)
    await _event(maker, organizer_id=organizer, participants=4, confirmations=5, cancelled=True)
    removed = await _event(maker, organizer_id=organizer, participants=0, confirmations=0)
    await _add(maker, _record(removed, uuid4(), ["qr"], removed=True))

    async with maker() as session:
        stats = await get_attendance_stats_reader(session).get_profile_stats([organizer])

    assert stats[organizer] == ProfileAttendanceStats(
        events_attended=11,
        recorded_events_held=11,
        participant_records_on_held=80,
        confirmations_on_held=100,
        attendance_rate_percent=80,
    )


@_async_test
async def test_stats_answer_every_user_in_one_batch(
    integration_session_maker: SessionMaker,
) -> None:
    """BRQ-02 AC3: two recorded events held show no rate."""
    maker, two_held, nobody = integration_session_maker, uuid4(), uuid4()
    for _ in range(2):
        await _event(maker, organizer_id=two_held, participants=4, confirmations=5)

    async with maker() as session:
        reader = get_attendance_stats_reader(session)
        stats = await reader.get_profile_stats([two_held, nobody])
        assert await reader.get_profile_stats([]) == {}

    assert stats[two_held] == ProfileAttendanceStats(2, 2, 8, 10, None)
    assert stats[nobody] == NO_STATS


# --- AttendanceMetricsReader --------------------------------------------------------------------

WEEK = date(2026, 11, 30)  # a Monday
MONDAY = datetime(2026, 11, 30, tzinfo=ALMATY)


@_async_test
async def test_weekly_participations_count_the_organizer_only_on_recorded_events(
    integration_session_maker: SessionMaker,
) -> None:
    """BRQ-06 AC10: events with 8, 5 and 0 participant records give 15."""
    maker = integration_session_maker
    await _event(maker, start_at=MONDAY + timedelta(hours=10), participants=8)
    await _event(maker, start_at=MONDAY + timedelta(days=3), participants=5)
    await _event(maker, start_at=MONDAY + timedelta(days=5), status="not_recorded")

    async with maker() as session:
        total = await get_attendance_metrics_reader(session).weekly_attended_participations(WEEK)

    assert total == 15


@_async_test
async def test_the_week_is_monday_to_sunday_in_almaty(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    # Monday 00:30 Almaty is still Sunday in UTC: it belongs to this week.
    await _event(maker, start_at=MONDAY + timedelta(minutes=30), participants=1)
    # Sunday 23:59 Almaty is the last minute of the week.
    await _event(maker, start_at=MONDAY + timedelta(days=6, hours=23, minutes=59), participants=2)
    # The previous Sunday 23:59 and the next Monday 00:00 are other weeks.
    await _event(maker, start_at=MONDAY - timedelta(minutes=1), participants=4)
    await _event(maker, start_at=MONDAY + timedelta(days=7), participants=4)
    # A pending event counts its participant records but not yet the Organizer.
    await _event(maker, start_at=MONDAY + timedelta(days=1), status="pending", participants=3)
    # A cancelled event and removed records never count.
    await _event(maker, start_at=MONDAY + timedelta(days=2), participants=6, cancelled=True)
    removed = await _event(maker, start_at=MONDAY + timedelta(days=2), status="not_recorded")
    await _add(maker, _record(removed, uuid4(), ["qr"], removed=True))

    async with maker() as session:
        reader = get_attendance_metrics_reader(session)
        total = await reader.weekly_attended_participations(WEEK)
        wednesday = await reader.weekly_attended_participations(WEEK + timedelta(days=2))
        empty = await reader.weekly_attended_participations(WEEK + timedelta(days=14))

    assert total == (1 + 1) + (2 + 1) + 3
    assert wednesday == total
    assert empty == 0


@_async_test
async def test_event_metrics_give_the_rate_or_not_applicable(
    integration_session_maker: SessionMaker,
) -> None:
    """BRQ-06 AC11: 10 confirmations and 7 records give 70 %; 0 confirmations give n/a."""
    maker = integration_session_maker
    seventy = await _event(maker, start_at=MONDAY, participants=7, confirmations=10)
    no_confirmations = await _event(
        maker, start_at=MONDAY + timedelta(hours=1), participants=2, confirmations=0
    )
    not_recorded = await _event(
        maker, start_at=MONDAY + timedelta(hours=2), status="not_recorded", confirmations=4
    )
    pending = await _event(
        maker, start_at=MONDAY + timedelta(hours=3), status="pending", participants=1
    )
    await _event(maker, start_at=MONDAY + timedelta(hours=4), participants=1, cancelled=True)
    await _event(maker, start_at=MONDAY + timedelta(days=1), participants=1, confirmations=1)

    async with maker() as session:
        metrics = await get_attendance_metrics_reader(session).list_event_metrics(
            MONDAY, MONDAY + timedelta(days=1)
        )

    assert [(m.event_id, m.recording_status, m.participant_records) for m in metrics] == [
        (seventy, RecordingStatus.RECORDED, 7),
        (no_confirmations, RecordingStatus.RECORDED, 2),
        (not_recorded, RecordingStatus.NOT_RECORDED, 0),
        (pending, RecordingStatus.PENDING, 1),
    ]
    assert [(m.confirmations, m.attendance_rate_percent) for m in metrics] == [
        (10, 70),
        (0, None),
        (4, None),
        (None, None),
    ]
    assert metrics[0].start_at == MONDAY


# --- PersonalDataExportProvider -----------------------------------------------------------------


@_async_test
async def test_the_export_holds_the_users_own_records_without_other_people(
    integration_session_maker: SessionMaker,
) -> None:
    maker, user, organizer, someone, moderator = (
        integration_session_maker,
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    event = await _event(maker, organizer_id=organizer, participants=[someone])
    record = _record(event, user, ["qr", "checkoff"], created_by=organizer)
    removed = _record(event, user, ["moderator"], removed=True, created_by=moderator)
    await _add(maker, removed)
    await _add(maker, record)
    await _add(
        maker,
        AttendanceCorrectionLogModel(
            record_id=removed.id,
            event_id=event,
            user_id=user,
            actor_id=moderator,
            actor_kind="moderator",
            action="remove",
            method="moderator",
            reason=f"mistaken add, see {someone}",
            case_id=uuid4(),
        ),
        AttendanceCorrectionLogModel(
            record_id=record.id,
            event_id=event,
            user_id=user,
            actor_id=organizer,
            actor_kind="organizer",
            action="add",
            method="checkoff",
        ),
    )
    (provider,) = [p for p in get_export_providers() if p.module == "attendances"]

    section = await provider.export_user_data(user)

    records = section["attendance_records"]
    changes = section["attendance_record_changes"]
    assert isinstance(records, list) and isinstance(changes, list)
    assert [(r["methods"], r["removed_at"] is None) for r in records] == [
        (["moderator"], False),
        (["check_off", "qr"], True),
    ]
    assert {r["event_id"] for r in records} == {str(event)}
    assert [(c["action"], c["method"], c["actor_kind"]) for c in changes] == [
        ("remove", "moderator", "moderator"),
        ("add", "check_off", "organizer"),
    ]
    text = json.dumps(section)
    for other in (organizer, someone, moderator):
        assert str(other) not in text
    assert "mistaken" not in text
    assert await provider.export_user_data(uuid4()) == {
        "attendance_records": [],
        "attendance_record_changes": [],
    }
