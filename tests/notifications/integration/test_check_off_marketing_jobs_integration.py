"""The N15 check-off reminder job and the weekly marketing job on PostgreSQL (story 20-11; CAP-9;
BRQ-10 S2, S4, R3, R9, A7, A8, A11, AC6, AC7, AC8, AC13; `notifications.md` §2, §7;
`_lifecycle.md` "Fire-time checks of scheduled jobs").

The readers are the real adapters over rows seeded here: events, participations, attendance
records, users and consent records."""

import asyncio
import functools
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.jobs import JobDefinition
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceRecordModel,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventModel
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.domain.rules.quiet_hours import ALMATY
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationCheckOffScheduleModel,
    NotificationModel,
    NotificationSettingModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationEventCounterModel,
    ParticipationModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserModel,
)
from tests.factories.events import seed_event
from tests.integration_helpers import SEED_CITY_ID, seed_active_user

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
C5_DOCUMENTS = [{"document_type": "consent_c5_marketing", "version": "1.0"}]
EVENING_END = datetime(2026, 12, 6, 20, 0, tzinfo=ALMATY).astimezone(UTC)
LATE_END = datetime(2026, 12, 6, 23, 30, tzinfo=ALMATY).astimezone(UTC)
MONDAY_NOON = datetime(2026, 12, 7, 11, 0, tzinfo=ALMATY).astimezone(UTC)
FIRE = "notifications.fire_check_off_reminders"
MARKETING = "notifications.send_marketing_recommendations"
RELEASE = "notifications.release_quiet_hours"


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class _World:
    def __init__(self, maker: SessionMaker) -> None:
        self.maker = maker

    def deps(self, now: datetime) -> NotificationDeps:
        return replace(build_notification_deps(build_event_registry()), clock=lambda: now)

    async def run(self, name: str, now: datetime, args: Mapping[str, Any] | None = None) -> None:
        [job] = [j for j in build_notification_jobs(self.deps(now)) if j.name == name]
        await self._handle(job, args)

    async def _handle(self, job: JobDefinition, args: Mapping[str, Any] | None) -> None:
        async with self.maker() as session:
            await job.handler(session, args or {})
            await session.commit()

    async def users(self, count: int) -> list[UUID]:
        return [await seed_active_user(self.maker) for _ in range(count)]

    async def event(self, organizer_id: UUID, end_at: datetime, **options: Any) -> UUID:
        async with self.maker() as session:
            event = await seed_event(
                session,
                organizer_id=organizer_id,
                start_at=end_at - timedelta(hours=3),
                end_at=end_at,
                title="Check-off board games",
                **options,
            )
            await session.commit()
            return event.id

    async def arm(self, event_id: UUID, organizer_id: UUID, fire_at: datetime) -> None:
        async with self.maker() as session:
            await (
                self.deps(fire_at)
                .check_off_schedules_for(session)
                .arm(event_id, organizer_id=organizer_id, fire_at=fire_at, now=fire_at)
            )
            await session.commit()

    async def join(self, event_id: UUID, user_id: UUID) -> None:
        """A going participation and the seat counter `count_joined` reads."""
        async with self.maker() as session:
            event = await session.get(EventModel, event_id)
            assert event is not None
            counter = await session.get(ParticipationEventCounterModel, event_id)
            if counter is None:
                session.add(
                    ParticipationEventCounterModel(
                        event_id=event_id,
                        organizer_id=event.organizer_id,
                        capacity=event.capacity,
                        going_count=1,
                        start_at=event.start_at,
                        end_at=event.end_at,
                    )
                )
            else:
                counter.going_count += 1
            session.add(
                ParticipationModel(
                    event_id=event_id,
                    user_id=user_id,
                    status="going",
                    join_path="open",
                    joined_at=datetime.now(UTC) - timedelta(days=1),
                )
            )
            await session.commit()

    async def record(self, event_id: UUID, user_id: UUID, *, author: bool = False) -> None:
        async with self.maker() as session:
            session.add(
                AttendanceRecordModel(
                    event_id=event_id,
                    user_id=user_id,
                    is_author=author,
                    methods=["author"] if author else ["checkoff"],
                    created_by=user_id,
                )
            )
            await session.commit()

    async def schedule(self, event_id: UUID) -> NotificationCheckOffScheduleModel:
        async with self.maker() as session:
            row = await session.get(NotificationCheckOffScheduleModel, event_id)
            assert row is not None
            return row

    async def notifications(
        self, user_id: UUID, notification_type: str | None = None
    ) -> list[NotificationModel]:
        async with self.maker() as session:
            statement = select(NotificationModel).where(NotificationModel.user_id == user_id)
            if notification_type:
                statement = statement.where(NotificationModel.type == notification_type)
            return list(await session.scalars(statement.order_by(NotificationModel.created_at)))

    async def dispatch_requests(self) -> int:
        async with self.maker() as session:
            return int(
                await session.scalar(
                    text(
                        "SELECT count(*) FROM outbox_events WHERE name = 'job:notifications.dispatch'"
                    )
                )
                or 0
            )

    async def switch_off(self, user_id: UUID, notification_type: str) -> None:
        async with self.maker() as session:
            session.add(
                NotificationSettingModel(user_id=user_id, type=notification_type, enabled=False)
            )
            await session.commit()


@pytest.fixture()
def world(integration_session_maker: SessionMaker) -> _World:
    return _World(integration_session_maker)


async def _scheduled_event(
    world: _World, end_at: datetime = EVENING_END, *, joined: int = 2, **options: Any
) -> tuple[UUID, UUID]:
    organizer, *guests = await world.users(1 + joined)
    event_id = await world.event(organizer, end_at, **options)
    for guest in guests:
        await world.join(event_id, guest)
    await world.arm(event_id, organizer, end_at)
    return organizer, event_id


# N15


@_async_test
async def test_ac13_the_organizer_gets_n15_at_the_end_when_only_the_author_record_exists(
    world: _World,
) -> None:
    organizer, event_id = await _scheduled_event(world, joined=5)
    await world.record(event_id, organizer, author=True)
    before = await world.dispatch_requests()

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    [item] = await world.notifications(organizer, "check_off_reminder")
    assert (item.target_type, item.target_event_id, item.event_id) == (
        "attendance_check_off",
        event_id,
        event_id,
    )
    assert item.params == {"event_title": "Check-off board games"}
    assert item.delivery_status == "pending"
    schedule = await world.schedule(event_id)
    assert (schedule.status, schedule.notification_id) == ("sent", item.id)
    assert await world.dispatch_requests() == before + 1


@_async_test
async def test_a_second_run_and_a_re_armed_schedule_never_send_a_second_n15(
    world: _World,
) -> None:
    organizer, event_id = await _scheduled_event(world)
    now = EVENING_END + timedelta(seconds=20)

    await world.run(FIRE, now)
    await world.run(FIRE, now + timedelta(minutes=1))
    await world.arm(event_id, organizer, EVENING_END)
    await world.run(FIRE, now + timedelta(minutes=2))

    assert len(await world.notifications(organizer, "check_off_reminder")) == 1
    assert (await world.schedule(event_id)).status == "sent"


@_async_test
async def test_a_schedule_that_is_not_due_yet_waits(world: _World) -> None:
    organizer, event_id = await _scheduled_event(world)

    await world.run(FIRE, EVENING_END - timedelta(minutes=1))

    assert await world.notifications(organizer, "check_off_reminder") == []
    assert (await world.schedule(event_id)).status == "scheduled"


@_async_test
async def test_a1_a_marked_participant_skips_n15(world: _World) -> None:
    organizer, event_id = await _scheduled_event(world)
    [guest] = await world.users(1)
    await world.record(event_id, organizer, author=True)
    await world.record(event_id, guest)

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    assert await world.notifications(organizer, "check_off_reminder") == []
    assert (await world.schedule(event_id)).status == "skipped"


@_async_test
async def test_a11_an_event_nobody_joined_skips_n15(world: _World) -> None:
    organizer, event_id = await _scheduled_event(world, joined=0)

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    assert await world.notifications(organizer, "check_off_reminder") == []
    assert (await world.schedule(event_id)).status == "skipped"


@_async_test
async def test_a11_the_organizer_who_turned_n15_off_gets_nothing(world: _World) -> None:
    organizer, event_id = await _scheduled_event(world)
    await world.switch_off(organizer, "check_off_reminder")

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    assert await world.notifications(organizer, "check_off_reminder") == []
    assert (await world.schedule(event_id)).status == "skipped"


@_async_test
@pytest.mark.parametrize("state", ["hidden", "cancelled", "draft", "under_review"])
async def test_a11_an_event_that_is_not_published_skips_n15(world: _World, state: str) -> None:
    organizer, event_id = await _scheduled_event(world, state=state)

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    assert await world.notifications(organizer, "check_off_reminder") == []
    assert (await world.schedule(event_id)).status == "skipped"


@_async_test
async def test_an_end_moved_later_re_arms_the_schedule_and_n15_goes_at_the_new_end(
    world: _World,
) -> None:
    organizer, event_id = await _scheduled_event(world)
    later = EVENING_END + timedelta(hours=1)
    async with world.maker() as session:
        await session.execute(
            text("UPDATE events SET end_at = :end_at WHERE id = :id"),
            {"end_at": later, "id": event_id},
        )
        await session.commit()

    await world.run(FIRE, EVENING_END + timedelta(seconds=20))

    schedule = await world.schedule(event_id)
    assert (schedule.status, schedule.fire_at) == ("scheduled", later)
    assert await world.notifications(organizer, "check_off_reminder") == []

    await world.run(FIRE, later + timedelta(seconds=20))

    assert len(await world.notifications(organizer, "check_off_reminder")) == 1
    assert (await world.schedule(event_id)).status == "sent"


@_async_test
async def test_a7_an_n15_at_night_is_held_and_dropped_at_08_00_when_a_participant_was_marked(
    world: _World,
) -> None:
    organizer, event_id = await _scheduled_event(world, LATE_END)
    [guest] = await world.users(1)

    await world.run(FIRE, LATE_END + timedelta(seconds=20))

    [item] = await world.notifications(organizer, "check_off_reminder")
    assert item.delivery_status == "held"
    assert item.held_until == datetime(2026, 12, 7, 8, 0, tzinfo=ALMATY)
    assert (await world.schedule(event_id)).status == "sent"

    await world.record(event_id, guest)
    await world.run(RELEASE, datetime(2026, 12, 7, 8, 0, 5, tzinfo=ALMATY))

    assert await world.notifications(organizer, "check_off_reminder") == []


@_async_test
async def test_a7_an_n15_at_night_is_released_at_08_00_when_nobody_was_marked(
    world: _World,
) -> None:
    organizer, event_id = await _scheduled_event(world, LATE_END)

    await world.run(FIRE, LATE_END + timedelta(seconds=20))
    await world.run(RELEASE, datetime(2026, 12, 7, 8, 0, 5, tzinfo=ALMATY))

    [item] = await world.notifications(organizer, "check_off_reminder")
    assert (item.delivery_status, item.held_until) == ("pending", None)


# Marketing


class _Audience:
    """Users of the marketing run, with their own category so other tests' rows stay out."""

    def __init__(self, world: _World) -> None:
        self.world = world
        self.category_id = uuid4()

    async def user(
        self,
        *,
        consent: bool = True,
        city_id: UUID | None = SEED_CITY_ID,
        categories: Sequence[UUID] | None = None,
        feed_mode: str = "personalized",
    ) -> UUID:
        user_id = await seed_active_user(self.world.maker)
        async with self.world.maker() as session:
            await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(
                    city_id=city_id,
                    interest_ids=list(categories if categories is not None else [self.category_id]),
                    feed_mode=feed_mode,
                )
            )
            if consent:
                await self.consent(session, user_id, granted=True)
            await session.commit()
        return user_id

    @staticmethod
    async def consent(session: AsyncSession, user_id: UUID, *, granted: bool) -> None:
        session.add(
            UserConsentRecordModel(
                user_id=user_id,
                consent_type="c5",
                granted=granted,
                documents=C5_DOCUMENTS,
                method="settings",
            )
        )

    async def event(self, title: str, start_at: datetime, **options: Any) -> UUID:
        async with self.world.maker() as session:
            event = await seed_event(
                session,
                organizer_id=uuid4(),
                start_at=start_at,
                end_at=start_at + timedelta(hours=3),
                title=title,
                category_id=self.category_id,
                city_id=SEED_CITY_ID,
                **options,
            )
            await session.commit()
            return event.id


@pytest.fixture()
def audience(world: _World) -> _Audience:
    return _Audience(world)


async def _marketing(world: _World, user_id: UUID) -> list[NotificationModel]:
    return await world.notifications(user_id, "marketing_recommendation")


@_async_test
async def test_ac7_a_consenting_user_gets_the_soonest_event_of_the_city_and_categories(
    world: _World, audience: _Audience
) -> None:
    soon = await audience.event("Soonest games", MONDAY_NOON + timedelta(days=1))
    await audience.event("Later games", MONDAY_NOON + timedelta(days=3))
    await audience.event("Hidden games", MONDAY_NOON + timedelta(hours=5), state="hidden")
    await audience.event("Private games", MONDAY_NOON + timedelta(hours=6), audience="private")
    user = await audience.user()
    plain = await audience.user(feed_mode="non_personalized")

    await world.run(MARKETING, MONDAY_NOON)

    for user_id in (user, plain):
        [item] = await _marketing(world, user_id)
        assert (item.target_type, item.target_event_id, item.event_id) == ("event", soon, soon)
        assert item.params == {"event_title": "Soonest games"}
        assert item.delivery_status == "pending"


@_async_test
async def test_ac6_a_user_without_the_c5_consent_gets_nothing(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    silent = await audience.user(consent=False)
    withdrawn = await audience.user()
    async with world.maker() as session:
        await audience.consent(session, withdrawn, granted=False)
        await session.commit()

    await world.run(MARKETING, MONDAY_NOON)

    assert await _marketing(world, silent) == []
    assert await _marketing(world, withdrawn) == []


@_async_test
async def test_ac8_a_user_with_two_marketing_rows_in_seven_days_is_skipped(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    capped, one_left = await audience.user(), await audience.user()
    for user_id, count in ((capped, 2), (one_left, 1)):
        async with world.maker() as session:
            for index in range(count):
                session.add(
                    NotificationModel(
                        user_id=user_id,
                        type="marketing_recommendation",
                        params={"event_title": "Earlier"},
                        target_type="event",
                        source_outbox_id=uuid4(),
                        delivery_status="delivered",
                        created_at=MONDAY_NOON - timedelta(days=6, hours=-index),
                        expires_at=MONDAY_NOON + timedelta(days=20),
                    )
                )
            await session.commit()

    await world.run(MARKETING, MONDAY_NOON)

    assert len(await _marketing(world, capped)) == 2
    assert len(await _marketing(world, one_left)) == 2


@_async_test
async def test_ac8_rows_older_than_seven_days_do_not_count(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    user = await audience.user()
    async with world.maker() as session:
        for days in (8, 9):
            session.add(
                NotificationModel(
                    user_id=user,
                    type="marketing_recommendation",
                    params={"event_title": "Earlier"},
                    target_type="event",
                    source_outbox_id=uuid4(),
                    delivery_status="delivered",
                    created_at=MONDAY_NOON - timedelta(days=days),
                    expires_at=MONDAY_NOON + timedelta(days=20),
                )
            )
        await session.commit()

    await world.run(MARKETING, MONDAY_NOON)

    assert len(await _marketing(world, user)) == 3


@_async_test
async def test_a_second_run_of_the_same_week_creates_no_second_row(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    user = await audience.user()

    await world.run(MARKETING, MONDAY_NOON)
    await world.run(MARKETING, MONDAY_NOON + timedelta(minutes=5))

    assert len(await _marketing(world, user)) == 1


@_async_test
async def test_users_with_other_categories_or_no_categories_get_nothing(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    elsewhere_category = await audience.user(categories=[uuid4()])
    no_categories = await audience.user(categories=[])

    await world.run(MARKETING, MONDAY_NOON)

    assert await _marketing(world, elsewhere_category) == []
    assert await _marketing(world, no_categories) == []


@_async_test
async def test_a_user_who_joined_the_only_event_gets_nothing(
    world: _World, audience: _Audience
) -> None:
    event_id = await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    user = await audience.user()
    await world.join(event_id, user)

    await world.run(MARKETING, MONDAY_NOON)

    assert await _marketing(world, user) == []


@_async_test
async def test_a_run_late_in_the_evening_holds_the_push_and_news_is_never_created(
    world: _World, audience: _Audience
) -> None:
    await audience.event("Games", MONDAY_NOON + timedelta(days=1))
    user = await audience.user()

    await world.run(MARKETING, datetime(2026, 12, 7, 23, 30, tzinfo=ALMATY))

    [item] = await _marketing(world, user)
    assert item.delivery_status == "held"
    assert await world.notifications(user, "marketing_news") == []
