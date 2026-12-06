import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.notifications.application import dto
from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.use_cases import fire_check_off_reminders
from app.modules.notifications.application.use_cases.fire_check_off_reminders import (
    FireCheckOffRemindersUseCase,
)
from app.modules.notifications.domain.entities import DueCheckOff
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
)
from app.modules.notifications.domain.rules.check_off import check_off_source_id

NOW = datetime(2026, 12, 6, 15, 0, 30, tzinfo=UTC)
END = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)
ORGANIZER = uuid4()


def _facts(event_id: UUID, **changes: Any) -> EventFacts:
    values: dict[str, Any] = {
        "event_id": event_id,
        "organizer_id": ORGANIZER,
        "type": "public",
        "state": "published",
        "title": "Board games",
        "category_id": uuid4(),
        "city_id": uuid4(),
        "start_at": END - timedelta(hours=3),
        "end_at": END,
        "capacity": 10,
        "join_policy": "open",
        "restriction": None,
        "place_id": None,
        "place_name": None,
        "location_text": "Abay Ave 10",
        "location_lat": 43.2,
        "location_lng": 76.9,
        "meeting_point_text": None,
        "cover_media_id": None,
        "cancelled_at": None,
        "first_published_at": END - timedelta(days=2),
        "last_material_change_at": None,
        "review_round": 1,
    }
    return EventFacts(**{**values, **changes})


@dataclass
class _Schedules:
    due: list[DueCheckOff]

    def __post_init__(self) -> None:
        self.calls: list[tuple[str, UUID, dict[str, Any]]] = []

    async def lock_due(self, now: datetime, limit: int) -> list[DueCheckOff]:
        return self.due

    async def rearm(self, event_id: UUID, *, fire_at: datetime, now: datetime) -> None:
        self.calls.append(("rearm", event_id, {"fire_at": fire_at}))

    async def mark_sent(self, event_id: UUID, *, notification_id: UUID, now: datetime) -> None:
        self.calls.append(("sent", event_id, {"notification_id": notification_id}))

    async def mark_skipped(self, event_id: UUID, *, now: datetime) -> None:
        self.calls.append(("skipped", event_id, {}))


class _Events:
    def __init__(self, facts: EventFacts | None) -> None:
        self._facts = facts

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return self._facts


class _Memberships:
    def __init__(self, joined: int) -> None:
        self._joined = joined

    async def count_joined(self, event_id: UUID) -> int:
        return self._joined


class _Attendance:
    def __init__(self, *, marked: bool) -> None:
        self._marked = marked

    async def has_participant_record(self, event_id: UUID) -> bool:
        return self._marked


class _Pipeline:
    """Stands in for `create_notification`: records drafts, answers one id or none."""

    def __init__(self, *, drops: bool = False) -> None:
        self.drafts: list[NotificationDraft] = []
        self.created = uuid4()
        self._drops = drops

    async def __call__(self, draft: NotificationDraft, **_: Any) -> list[UUID]:
        self.drafts.append(draft)
        return [] if self._drops else [self.created]


def _run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    facts: EventFacts | None,
    joined: int = 3,
    marked: bool = False,
    drops: bool = False,
    fire_at: datetime = END,
) -> tuple[_Schedules, _Pipeline, UUID, int]:
    event_id = facts.event_id if facts else uuid4()
    schedules = _Schedules([DueCheckOff(event_id, ORGANIZER, fire_at)])
    pipeline = _Pipeline(drops=drops)
    monkeypatch.setattr(fire_check_off_reminders, "create_notification", pipeline)
    sent = asyncio.run(
        FireCheckOffRemindersUseCase(
            cast(Any, schedules),
            cast(EventReader, _Events(facts)),
            cast(EventMembershipReader, _Memberships(joined)),
            cast(AttendanceRecordReader, _Attendance(marked=marked)),
            cast(CreationPorts, _Ports()),
            lambda: NOW,
        ).execute()
    )
    return schedules, pipeline, event_id, sent


class _Ports:
    def kwargs(self) -> dto.CreationKwargs:
        return cast(dto.CreationKwargs, {})


def test_conditions_that_hold_create_n15_for_the_organizer_and_mark_the_schedule_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    schedules, pipeline, event_id, sent = _run(monkeypatch, facts=_facts(uuid4()))

    assert sent == 1
    [draft] = pipeline.drafts
    assert draft.type is NotificationType.CHECK_OFF_REMINDER
    assert list(draft.recipient_ids) == [ORGANIZER]
    assert draft.target.type is NotificationTargetType.ATTENDANCE_CHECK_OFF
    assert draft.target.event_id == draft.event_id
    assert dict(draft.params) == {"event_title": "Board games"}
    assert draft.source_outbox_id == check_off_source_id(draft.event_id or event_id)
    assert schedules.calls == [("sent", draft.event_id, {"notification_id": pipeline.created})]


@pytest.mark.parametrize("state", ["draft", "under_review", "hidden", "cancelled", "completed"])
def test_an_event_that_is_not_published_is_skipped(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    schedules, pipeline, event_id, sent = _run(monkeypatch, facts=_facts(uuid4(), state=state))

    assert sent == 0 and pipeline.drafts == []
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_a_missing_event_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    schedules, pipeline, _, sent = _run(monkeypatch, facts=None)

    assert sent == 0 and pipeline.drafts == []
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_an_end_moved_later_rearms_the_schedule_at_the_new_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    later = END + timedelta(hours=1)
    schedules, pipeline, _, sent = _run(monkeypatch, facts=_facts(uuid4(), end_at=later))

    assert sent == 0 and pipeline.drafts == []
    assert [(call[0], call[2]) for call in schedules.calls] == [("rearm", {"fire_at": later})]


def test_an_end_moved_earlier_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    earlier = END - timedelta(hours=1)
    schedules, pipeline, _, _ = _run(monkeypatch, facts=_facts(uuid4(), end_at=earlier))

    assert pipeline.drafts == []
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_an_event_nobody_joined_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    schedules, pipeline, _, _ = _run(monkeypatch, facts=_facts(uuid4()), joined=0)

    assert pipeline.drafts == []
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_a_marked_participant_skips_the_reminder(monkeypatch: pytest.MonkeyPatch) -> None:
    schedules, pipeline, _, _ = _run(monkeypatch, facts=_facts(uuid4()), marked=True)

    assert pipeline.drafts == []
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_an_organizer_the_pipeline_drops_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """N15 switched off, or an inactive or erased account: no row, the schedule is `skipped`."""
    schedules, pipeline, _, sent = _run(monkeypatch, facts=_facts(uuid4()), drops=True)

    assert sent == 0 and len(pipeline.drafts) == 1
    assert [call[0] for call in schedules.calls] == ["skipped"]


def test_an_empty_run_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    schedules = _Schedules([])
    monkeypatch.setattr(fire_check_off_reminders, "create_notification", _Pipeline())

    sent = asyncio.run(
        FireCheckOffRemindersUseCase(
            cast(Any, schedules),
            cast(EventReader, _Events(None)),
            cast(EventMembershipReader, _Memberships(0)),
            cast(AttendanceRecordReader, _Attendance(marked=False)),
            cast(CreationPorts, _Ports()),
            lambda: NOW,
        ).execute()
    )

    assert sent == 0 and schedules.calls == []
