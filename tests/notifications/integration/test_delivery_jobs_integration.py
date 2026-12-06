"""The creation pipeline and the delivery jobs on PostgreSQL, with the real worker for the
dispatch path (story 20-5; BRQ-10 S1, A1, A2, A3, A5, A7, R6; `notifications.md` §2, §3, §7)."""

import asyncio
import functools
import hashlib
from collections.abc import Callable, Collection, Coroutine, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.jobs import JobDefinition
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.dto import NotificationDeps, NotificationDraft
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
    PushPermission,
    PushPlatform,
)
from app.modules.notifications.domain.rules.quiet_hours import ALMATY
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationDeliveryModel,
    NotificationModel,
    NotificationPushTokenModel,
)
from tests.integration_helpers import seed_active_user
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
NOON = datetime(2026, 12, 5, 12, 0, tzinfo=ALMATY).astimezone(UTC)
NIGHT = datetime(2026, 12, 5, 23, 30, tzinfo=ALMATY).astimezone(UTC)
DISPATCH_REQUEST = "job:notifications.dispatch"


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class RecordingPush:
    def __init__(self, *, rejected: Collection[str] = (), down: bool = False) -> None:
        self.sent: list[PushNotification] = []
        self._rejected = set(rejected)
        self._down = down

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        if self._down:
            raise DependencyUnavailableError("push")
        self.sent.append(notification)
        [token] = notification.device_tokens
        if token in self._rejected:
            return PushDeliveryReport(accepted_count=0, rejected_tokens=(token,))
        return PushDeliveryReport(accepted_count=1)


def _deps(push: RecordingPush, now: datetime | None = None) -> NotificationDeps:
    deps = replace(build_notification_deps(build_event_registry()), push=push)
    return deps if now is None else replace(deps, clock=lambda: now)


def _job(deps: NotificationDeps, name: str) -> JobDefinition:
    [job] = [item for item in build_notification_jobs(deps) if item.name == name]
    return job


def _draft(user_ids: list[UUID], **changes: Any) -> NotificationDraft:
    event_id = changes.pop("event_id", uuid4())
    draft = NotificationDraft(
        recipient_ids=user_ids,
        type=NotificationType.JOIN_REQUEST_DECIDED,
        variant=NotificationVariant.APPROVED,
        params={"event_title": "Board games"},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
        source_outbox_id=uuid4(),
        event_id=event_id,
        event_title="Board games",
    )
    return replace(draft, **changes)


async def _create(
    session: AsyncSession, deps: NotificationDeps, draft: NotificationDraft, now: datetime
) -> list[UUID]:
    return await create_notification(
        draft,
        notifications=deps.notifications_for(session),
        settings=deps.settings_for(session),
        accounts=deps.accounts_for(session),
        blocks=deps.blocks_for(session),
        outbox=deps.outbox_for(session),
        clock=lambda: now,
    )


async def _register_device(
    maker: SessionMaker,
    deps: NotificationDeps,
    user_id: UUID,
    token: str,
    *,
    language: str = "ru",
    permission: PushPermission = PushPermission.GRANTED,
) -> UUID:
    async with maker() as session:
        stored = await deps.push_tokens_for(session).save_for_session(
            user_id=user_id,
            session_id=uuid4(),
            platform=PushPlatform.ANDROID,
            language=language,
            permission=permission,
            token_ciphertext=deps.push_token_cipher.encrypt(token),
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            now=datetime.now(UTC),
        )
        await session.commit()
        return stored.id


async def _run_job(
    maker: SessionMaker, job: JobDefinition, args: Mapping[str, Any] | None = None
) -> None:
    async with maker() as session:
        await job.handler(session, args or {})
        await session.commit()


async def _scalar(maker: SessionMaker, statement: str, **parameters: Any) -> Any:
    async with maker() as session:
        return await session.scalar(text(statement), parameters)


async def _notification(maker: SessionMaker, notification_id: UUID) -> NotificationModel | None:
    async with maker() as session:
        return await session.get(NotificationModel, notification_id)


async def _dispatch_requests(maker: SessionMaker) -> int:
    return int(
        await _scalar(
            maker, "SELECT count(*) FROM outbox_events WHERE name = :name", name=DISPATCH_REQUEST
        )
    )


@_async_test
async def test_a_rolled_back_caller_leaves_no_row_and_no_dispatch_for_the_worker(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    push = RecordingPush()
    deps = _deps(push)
    user_id = await seed_active_user(maker)
    await _register_device(maker, deps, user_id, "device-token-rollback")

    async with maker() as session:
        created = await _create(session, deps, _draft([user_id]), NOON)
        assert len(created) == 1
        await session.rollback()

    async with OutboxHarness(
        integration_settings, events=build_event_registry(), jobs=build_notification_jobs(deps)
    ) as harness:
        await harness.run_until_idle()
        assert await harness.count("notifications") == 0
        assert await harness.count("notification_deliveries") == 0
    assert await _dispatch_requests(maker) == 0
    assert push.sent == []


@_async_test
async def test_a_committed_notification_is_pushed_by_the_worker_to_each_device(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    push = RecordingPush()
    deps = _deps(push)
    user_id = await seed_active_user(maker)
    await _register_device(maker, deps, user_id, "device-token-ru", language="ru")
    await _register_device(maker, deps, user_id, "device-token-kk", language="kk")
    await _register_device(
        maker, deps, user_id, "device-token-off", permission=PushPermission.DENIED
    )

    async with maker() as session:
        [notification_id] = await _create(session, deps, _draft([user_id]), NOON)
        await session.commit()
    assert await _dispatch_requests(maker) == 1

    async def delivered() -> bool:
        row = await _notification(maker, notification_id)
        return row is not None and row.delivery_status == "delivered"

    async with OutboxHarness(
        integration_settings, events=build_event_registry(), jobs=build_notification_jobs(deps)
    ) as harness:
        await harness.run_until(delivered)

    assert sorted(item.device_tokens[0] for item in push.sent) == [
        "device-token-kk",
        "device-token-ru",
    ]
    for sent in push.sent:
        assert sent.collapse_key == str(notification_id)
        assert sent.title and sent.body
        assert str(user_id) not in " ".join([*sent.payload.values(), sent.title, sent.body])
    row = await _notification(maker, notification_id)
    assert row is not None and row.delivered_at is not None
    async with maker() as session:
        statuses = list((await session.execute(select(NotificationDeliveryModel.status))).scalars())
    assert statuses == ["sent", "sent"]


@_async_test
async def test_held_types_wait_for_the_release_which_requests_their_dispatch(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    deps = _deps(RecordingPush())
    user_id = await seed_active_user(maker)

    async with maker() as session:
        [held_id] = await _create(
            session,
            deps,
            _draft([user_id], type=NotificationType.CHAT_MESSAGE, variant=None, params={}),
            NIGHT,
        )
        await session.commit()
    held = await _notification(maker, held_id)
    assert held is not None and held.delivery_status == "held"
    assert held.held_until == datetime(2026, 12, 6, 8, 0, tzinfo=ALMATY)
    assert held.counts_in_badge is False
    assert await _dispatch_requests(maker) == 0

    await _run_job(maker, _job(_deps(RecordingPush(), NIGHT), "notifications.release_quiet_hours"))
    assert await _dispatch_requests(maker) == 0

    release_time = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)
    await _run_job(
        maker, _job(_deps(RecordingPush(), release_time), "notifications.release_quiet_hours")
    )
    released = await _notification(maker, held_id)
    assert released is not None and released.delivery_status == "pending"
    assert released.held_until is None
    assert await _dispatch_requests(maker) == 1


@_async_test
async def test_a_held_n9_read_before_the_release_is_not_pushed_but_stays_in_the_center(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    deps = _deps(RecordingPush())
    user_id = await seed_active_user(maker)
    chat_id = uuid4()
    draft = _draft(
        [user_id],
        type=NotificationType.CHAT_MESSAGE,
        variant=None,
        params={},
        target=NotificationTarget(type=NotificationTargetType.CHAT, chat_id=chat_id),
        event_id=None,
    )

    async with maker() as session:
        [read_id] = await _create(session, deps, draft, NIGHT)
        [unread_id] = await _create(
            session,
            deps,
            replace(
                draft,
                source_outbox_id=uuid4(),
                target=NotificationTarget(type=NotificationTargetType.CHAT, chat_id=uuid4()),
            ),
            NIGHT,
        )
        await session.commit()
    async with maker() as session:
        marked = await deps.notifications_for(session).mark_chat_read(
            user_id, chat_id, now=NIGHT + timedelta(minutes=5)
        )
        await session.commit()
    assert marked == 1

    release_time = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)
    push = RecordingPush()
    await _run_job(maker, _job(_deps(push, release_time), "notifications.release_quiet_hours"))

    read = await _notification(maker, read_id)
    assert read is not None and read.read_at is not None
    assert read.delivery_status == "not_delivered" and read.held_until is None
    assert read.not_delivered_reason is None
    unread = await _notification(maker, unread_id)
    assert unread is not None and unread.read_at is None
    assert unread.delivery_status == "pending" and unread.held_until is None
    assert await _dispatch_requests(maker) == 1
    requested = await _scalar(
        maker, "SELECT payload FROM outbox_events WHERE name = :name", name=DISPATCH_REQUEST
    )
    assert str(unread_id) in str(requested) and str(read_id) not in str(requested)

    async with maker() as session:
        items = await deps.notifications_for(session).list_center_page(
            user_id, now=release_time, newest_first=True, offset=0, limit=10
        )
    by_id = {item.id: item for item in items}
    assert set(by_id) == {read_id, unread_id}
    assert by_id[read_id].is_read and not by_id[unread_id].is_read
    assert push.sent == []


@_async_test
async def test_an_event_change_merges_within_ten_minutes_and_turns_unread(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    deps = _deps(RecordingPush())
    user_id = await seed_active_user(maker)
    event_id = uuid4()

    def change(old: str, new: str) -> NotificationDraft:
        return _draft(
            [user_id],
            type=NotificationType.EVENT_CHANGED,
            variant=None,
            event_id=event_id,
            params={
                "event_title": "Board games",
                "old": {"start_at": old},
                "new": {"start_at": new},
            },
        )

    async with maker() as session:
        [first] = await _create(
            session, deps, change("2026-12-10T10:00:00+00:00", "2026-12-10T11:00:00+00:00"), NOON
        )
        await session.commit()
    async with maker() as session:
        await session.execute(
            update(NotificationModel)
            .where(NotificationModel.id == first)
            .values(read_at=NOON, delivery_status="delivered")
        )
        await session.commit()

    later = NOON + timedelta(minutes=5)
    async with maker() as session:
        [merged] = await _create(
            session, deps, change("2026-12-10T11:00:00+00:00", "2026-12-10T12:00:00+00:00"), later
        )
        await session.commit()

    assert merged == first
    row = await _notification(maker, first)
    assert row is not None
    assert row.params["old"] == {"start_at": "2026-12-10T10:00:00+00:00"}
    assert row.params["new"] == {"start_at": "2026-12-10T12:00:00+00:00"}
    assert row.read_at is None
    assert row.created_at == later
    assert row.delivery_status == "pending"
    assert row.merge_window_ends_at == NOON + timedelta(minutes=10)
    assert await _dispatch_requests(maker) == 2

    async with maker() as session:
        [after_window] = await _create(
            session,
            deps,
            change("2026-12-10T12:00:00+00:00", "2026-12-10T13:00:00+00:00"),
            NOON + timedelta(minutes=10),
        )
        await session.commit()
    assert after_window != first


@_async_test
async def test_a_repeated_source_and_a_switched_off_type_create_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    deps = _deps(RecordingPush())
    user_id, other_id = await seed_active_user(maker), await seed_active_user(maker)
    draft = _draft([user_id])
    async with maker() as session:
        await deps.settings_for(session).save_switches(
            other_id, {NotificationType.JOIN_REQUEST_DECIDED: False}, updated_at=NOON
        )
        await session.commit()

    async with maker() as session:
        assert (
            len(
                await _create(
                    session, deps, replace(draft, recipient_ids=[user_id, other_id]), NOON
                )
            )
            == 1
        )
        await session.commit()
    async with maker() as session:
        assert await _create(session, deps, draft, NOON) == []
        await session.commit()

    assert await _scalar(maker, "SELECT count(*) FROM notifications") == 1
    assert await _dispatch_requests(maker) == 1


async def _pending(maker: SessionMaker, deps: NotificationDeps, user_id: UUID) -> UUID:
    async with maker() as session:
        [notification_id] = await _create(session, deps, _draft([user_id]), NOON)
        await session.commit()
    return notification_id


@_async_test
async def test_dispatch_without_a_device_and_with_a_rejected_token_is_not_delivered(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    deps = _deps(RecordingPush(rejected=["device-token-gone"]), NOON)
    no_device = await _pending(maker, deps, user_id)

    await _run_job(maker, _job(deps, "notifications.dispatch"), {"notification_id": str(no_device)})
    row = await _notification(maker, no_device)
    assert row is not None
    assert (row.delivery_status, row.not_delivered_reason) == ("not_delivered", "no_token")

    await _register_device(maker, deps, user_id, "device-token-gone")
    rejected = await _pending(maker, deps, user_id)
    await _run_job(maker, _job(deps, "notifications.dispatch"), {"notification_id": str(rejected)})
    row = await _notification(maker, rejected)
    assert row is not None
    assert (row.delivery_status, row.not_delivered_reason) == ("not_delivered", "invalid_token")
    async with maker() as session:
        assert (
            await session.scalar(select(func.count()).select_from(NotificationPushTokenModel)) == 0
        )


@_async_test
async def test_a_failing_device_is_retried_then_abandoned(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    down = RecordingPush(down=True)
    deps = _deps(down, NOON)
    await _register_device(maker, deps, user_id, "device-token-flaky")
    notification_id = await _pending(maker, deps, user_id)

    await _run_job(
        maker, _job(deps, "notifications.dispatch"), {"notification_id": str(notification_id)}
    )
    row = await _notification(maker, notification_id)
    assert row is not None and row.delivery_status == "sending"

    expected = [(2, NOON + timedelta(minutes=4)), (3, NOON + timedelta(minutes=10)), (4, None)]
    for minutes, (attempts, next_at) in zip((1, 4, 10), expected, strict=True):
        await _run_job(
            maker,
            _job(_deps(down, NOON + timedelta(minutes=minutes)), "notifications.retry_deliveries"),
        )
        async with maker() as session:
            delivery = (await session.execute(select(NotificationDeliveryModel))).scalar_one()
        assert (delivery.attempt_count, delivery.next_attempt_at) == (attempts, next_at)

    assert delivery.status == "abandoned"
    assert delivery.last_error_code == "provider_unavailable"
    row = await _notification(maker, notification_id)
    assert row is not None
    assert (row.delivery_status, row.not_delivered_reason) == ("not_delivered", "retries_exhausted")


@_async_test
async def test_purge_deletes_expired_items_and_their_deliveries(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    deps = _deps(RecordingPush(), NOON)
    await _register_device(maker, deps, user_id, "device-token-purge")
    old = await _pending(maker, deps, user_id)
    fresh = await _pending(maker, deps, user_id)
    await _run_job(maker, _job(deps, "notifications.dispatch"), {"notification_id": str(old)})

    purge_time = NOON + timedelta(days=30, seconds=1)
    async with maker() as session:
        await session.execute(
            update(NotificationModel)
            .where(NotificationModel.id == fresh)
            .values(expires_at=purge_time + timedelta(days=1))
        )
        await session.commit()
    await _run_job(maker, _job(_deps(RecordingPush(), purge_time), "notifications.purge_expired"))

    assert await _notification(maker, old) is None
    assert await _notification(maker, fresh) is not None
    assert await _scalar(maker, "SELECT count(*) FROM notification_deliveries") == 0


@_async_test
async def test_a_merged_event_change_retires_the_retries_of_its_earlier_push(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    event_id = uuid4()
    down = _deps(RecordingPush(down=True), NOON)
    await _register_device(maker, down, user_id, "device-token-merge")

    def change(new: str) -> NotificationDraft:
        return _draft(
            [user_id],
            type=NotificationType.EVENT_CHANGED,
            variant=None,
            event_id=event_id,
            params={
                "event_title": "Board games",
                "old": {"start_at": "2026-12-10T10:00:00+00:00"},
                "new": {"start_at": new},
            },
        )

    async with maker() as session:
        [notification_id] = await _create(session, down, change("2026-12-10T11:00:00+00:00"), NOON)
        await session.commit()
    args = {"notification_id": str(notification_id)}
    await _run_job(maker, _job(down, "notifications.dispatch"), args)

    later = NOON + timedelta(minutes=2)
    async with maker() as session:
        await _create(session, down, change("2026-12-10T12:00:00+00:00"), later)
        await session.commit()
    stale_retry = RecordingPush()
    await _run_job(maker, _job(_deps(stale_retry, later), "notifications.retry_deliveries"))
    assert stale_retry.sent == []

    accepted = RecordingPush()
    await _run_job(maker, _job(_deps(accepted, later), "notifications.dispatch"), args)
    assert len(accepted.sent) == 1
    async with maker() as session:
        rows = (
            await session.execute(
                select(
                    NotificationDeliveryModel.status, NotificationDeliveryModel.next_attempt_at
                ).order_by(NotificationDeliveryModel.created_at)
            )
        ).all()
    assert [tuple(row) for row in rows] == [("abandoned", None), ("sent", None)]
    row = await _notification(maker, notification_id)
    assert row is not None and row.delivery_status == "delivered"


@_async_test
async def test_a_re_push_that_keeps_failing_ignores_the_earlier_version_s_success(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    user_id = await seed_active_user(maker)
    event_id = uuid4()
    ok = _deps(RecordingPush(), NOON)
    await _register_device(maker, ok, user_id, "device-token-version")

    def change(new: str) -> NotificationDraft:
        return _draft(
            [user_id],
            type=NotificationType.EVENT_CHANGED,
            variant=None,
            event_id=event_id,
            params={
                "event_title": "Board games",
                "old": {"start_at": "2026-12-10T10:00:00+00:00"},
                "new": {"start_at": new},
            },
        )

    async with maker() as session:
        [notification_id] = await _create(session, ok, change("2026-12-10T11:00:00+00:00"), NOON)
        await session.commit()
    args = {"notification_id": str(notification_id)}
    await _run_job(maker, _job(ok, "notifications.dispatch"), args)

    later = NOON + timedelta(minutes=2)
    down = RecordingPush(down=True)
    async with maker() as session:
        await _create(session, ok, change("2026-12-10T12:00:00+00:00"), later)
        await session.commit()
    await _run_job(maker, _job(_deps(down, later), "notifications.dispatch"), args)
    for minutes in (1, 4, 10):
        await _run_job(
            maker,
            _job(_deps(down, later + timedelta(minutes=minutes)), "notifications.retry_deliveries"),
        )

    row = await _notification(maker, notification_id)
    assert row is not None
    assert (row.delivery_status, row.not_delivered_reason) == ("not_delivered", "retries_exhausted")
