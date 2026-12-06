"""Producer-consumer checks of the reminder reactions (story 20-9; BRQ-10 R1, R4, A7, AC3;
BRQ-08 R4, R5, A7): the real plans job `plans.send_reminder` (real reminder repository, real
`EventReader` and membership reader) emits `plans.reminder.due`, and the notifications subscriber
turns it into N6 or N7 on the same worker. A change of the producer payload breaks these tests."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.dependencies import (
    build_event_registry,
    build_notification_deps,
    build_plans_deps,
)
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.plans.application.jobs import build_plans_jobs
from app.modules.plans.domain.enums import ReminderKind
from app.modules.plans.domain.events import send_reminder_request
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_reminder_repository import (
    SqlAlchemyPlanReminderRepository,
)
from tests.factories.events import point, seed_event
from tests.integration_helpers import seed_active_user
from tests.outbox_harness import OutboxHarness
from tests.plans.fakes import make_reminder

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _remind(
    settings: Any, maker: SessionMaker, kind: ReminderKind, *, audience: str
) -> tuple[UUID, UUID, list[NotificationModel]]:
    """One going participant of a published event is reminded `kind`; returns the event id, the
    user id and every notification row once the worker is idle."""
    user_id = await seed_active_user(maker)
    event_id = uuid4()
    lead = timedelta(hours=24 if kind is ReminderKind.R24 else 2)
    start = datetime.now(UTC).replace(microsecond=0) + lead
    async with maker() as session:
        await seed_event(
            session,
            id=event_id,
            audience=audience,
            start_at=start,
            location_address="Secret street 1, Almaty",
            meeting_point_address="By the red door",
            meeting_point_point=point(),
        )
        session.add(
            ParticipationModel(
                event_id=event_id,
                user_id=user_id,
                status="going",
                join_path="open",
                joined_at=start - timedelta(days=2),
                created_at=start - timedelta(days=2),
            )
        )
        reminder = make_reminder(
            user_id=user_id, event_id=event_id, kind=kind, fire_at=start - lead
        )
        await SqlAlchemyPlanReminderRepository(session).add(reminder)
        await session.commit()

    events = build_event_registry()
    notification_deps = replace(
        build_notification_deps(events), clock=lambda: datetime.now(UTC).replace(hour=7)
    )
    async with OutboxHarness(
        settings,
        events=events,
        subscribers=build_notification_subscribers(notification_deps),
        jobs=(
            *build_plans_jobs(build_plans_deps(events)),
            *build_notification_jobs(notification_deps),
        ),
    ) as harness:
        request = send_reminder_request(reminder.id, reminder.fire_at)
        await harness.request_job(
            request.job_name,
            args=request.args,
            schedule_at=datetime.now(UTC),
            queueing_lock=request.queueing_lock,
        )
        await harness.run_until_idle()
        async with harness.session_maker() as session:
            rows = list(await session.scalars(select(NotificationModel)))
    return event_id, user_id, rows


@_async_test
async def test_r24_creates_n6_with_the_start_time_and_no_place(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    event_id, user_id, rows = await _remind(
        integration_settings, integration_session_maker, ReminderKind.R24, audience="public"
    )

    [item] = rows
    assert (item.user_id, item.type, item.variant) == (user_id, "reminder_24h", None)
    assert (item.target_type, item.target_event_id, item.event_id) == ("event", event_id, event_id)
    assert item.event_title == "Evening board games"
    assert set(item.params) == {"event_title", "start_at"}
    assert item.counts_in_badge is True
    assert item.delivery_status != "held"


@_async_test
async def test_r2_for_a_public_event_carries_the_meeting_point(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    _event_id, user_id, rows = await _remind(
        integration_settings, integration_session_maker, ReminderKind.R2, audience="public"
    )

    [item] = rows
    assert (item.user_id, item.type) == (user_id, "reminder_2h")
    assert item.params["meeting_point"] == "By the red door"
    assert "start_at" in item.params
    assert "Secret street" not in repr(item.params)


@_async_test
async def test_r2_for_a_private_event_never_carries_an_address_or_a_meeting_point(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    _event_id, user_id, rows = await _remind(
        integration_settings, integration_session_maker, ReminderKind.R2, audience="private"
    )

    [item] = rows
    assert (item.user_id, item.type) == (user_id, "reminder_2h")
    assert set(item.params) == {"event_title", "start_at"}
    assert "Secret street" not in repr(item.params) and "red door" not in repr(item.params)
