import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountReader, AccountStatus, NotificationProfile
from app.common.contracts.blocks import BlockReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import (
    MergeCandidate,
    NewNotification,
    NotificationTarget,
)
from app.modules.notifications.domain.enums import DeliveryStatus, NotificationTargetType
from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.enums import NotificationVariant as V
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)
from app.modules.notifications.domain.rules.params import ParamNotAllowedError
from app.modules.notifications.domain.rules.quiet_hours import ALMATY

NOON = datetime(2026, 12, 5, 12, 0, tzinfo=ALMATY).astimezone(UTC)
NIGHT = datetime(2026, 12, 5, 23, 30, tzinfo=ALMATY).astimezone(UTC)
EVENT_ID = uuid4()
TARGET = NotificationTarget(type=NotificationTargetType.EVENT, event_id=EVENT_ID)


class _Notifications:
    def __init__(self) -> None:
        self.rows: dict[UUID, dict[str, Any]] = {}
        self.merges: list[UUID] = []

    async def insert(self, notification: NewNotification) -> bool:
        if any(
            row["source_outbox_id"] == notification.source_outbox_id
            and row["user_id"] == notification.user_id
            for row in self.rows.values()
        ):
            return False
        self.rows[notification.id] = {
            "user_id": notification.user_id,
            "source_outbox_id": notification.source_outbox_id,
            "notification": notification,
            "params": notification.params,
            "created_at": notification.created_at,
            "read_at": None,
        }
        return True

    async def lock_merge_candidate(
        self, user_id: UUID, merge_key: str, now: datetime
    ) -> MergeCandidate | None:
        for notification_id, row in self.rows.items():
            notification = row["notification"]
            if (
                row["user_id"] == user_id
                and notification.merge_key == merge_key
                and notification.merge_window_ends_at > now
            ):
                return MergeCandidate(id=notification_id, params=row["params"])
        return None

    async def apply_merge(self, notification_id: UUID, **values: Any) -> None:
        self.merges.append(notification_id)
        self.rows[notification_id].update(
            params=values["params"], created_at=values["now"], read_at=None
        )


class _Settings:
    def __init__(self, disabled: Mapping[T, set[UUID]] | None = None) -> None:
        self._disabled = disabled or {}

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: T
    ) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._disabled.get(notification_type, set()))


class _Accounts:
    def __init__(
        self, statuses: Mapping[UUID, AccountStatus], erased: Collection[UUID] = ()
    ) -> None:
        self._statuses = statuses
        self._erased = frozenset(erased)

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: NotificationProfile(
                user_id=user_id,
                status=self._statuses[user_id],
                language="ru",
                city_id=None,
                category_ids=(),
                non_personalized_feed=False,
            )
            for user_id in user_ids
            if user_id in self._statuses
        }

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(set(user_ids) & self._erased)


class _Blocks:
    def __init__(self, pairs: Collection[tuple[UUID, UUID]] = ()) -> None:
        self._pairs = frozenset(pairs)

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset(set(pairs) & self._pairs)


class _Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


def _draft(recipients: Sequence[UUID], **changes: Any) -> NotificationDraft:
    draft = NotificationDraft(
        recipient_ids=recipients,
        type=T.JOIN_REQUEST_DECIDED,
        variant=V.APPROVED,
        params={"event_title": "Board games"},
        is_private_event=False,
        target=TARGET,
        source_outbox_id=uuid4(),
        event_id=EVENT_ID,
        event_title="Board games",
    )
    return replace(draft, **changes)


def _run(
    draft: NotificationDraft,
    *,
    now: datetime = NOON,
    notifications: _Notifications | None = None,
    settings: _Settings | None = None,
    accounts: _Accounts | None = None,
    blocks: _Blocks | None = None,
    outbox: _Outbox | None = None,
) -> list[UUID]:
    return asyncio.run(
        create_notification(
            draft,
            notifications=cast(NotificationRepository, notifications or _Notifications()),
            settings=cast(SettingRepository, settings or _Settings()),
            accounts=cast(
                AccountReader,
                accounts or _Accounts(dict.fromkeys(draft.recipient_ids, "active")),
            ),
            blocks=cast(BlockReader, blocks or _Blocks()),
            outbox=cast(EventOutbox, outbox or _Outbox()),
            clock=lambda: now,
        )
    )


def test_a_daytime_notification_is_pending_and_requests_its_dispatch() -> None:
    user = uuid4()
    notifications, outbox = _Notifications(), _Outbox()

    [notification_id] = _run(_draft([user]), notifications=notifications, outbox=outbox)

    stored: NewNotification = notifications.rows[notification_id]["notification"]
    assert stored.user_id == user
    assert stored.delivery_status is DeliveryStatus.PENDING
    assert stored.held_until is None
    assert stored.params == {"event_title": "Board games"}
    assert stored.counts_in_badge is True
    assert stored.expires_at == NOON + timedelta(days=30)
    assert stored.merge_key is None
    [job] = outbox.jobs
    assert job.job_name == "notifications.dispatch"
    assert job.args == {"notification_id": str(notification_id)}
    assert job.queueing_lock is not None
    assert job.queueing_lock.startswith(f"notifications.dispatch:{notification_id}:")
    assert job.schedule_at is None


def test_a_held_type_at_night_is_held_until_eight_and_not_dispatched() -> None:
    notifications, outbox = _Notifications(), _Outbox()

    [notification_id] = _run(
        _draft([uuid4()], type=T.JOIN_REQUEST_RECEIVED, variant=None),
        now=NIGHT,
        notifications=notifications,
        outbox=outbox,
    )

    stored: NewNotification = notifications.rows[notification_id]["notification"]
    assert stored.delivery_status is DeliveryStatus.HELD
    assert stored.held_until == datetime(2026, 12, 6, 8, 0, tzinfo=ALMATY)
    assert outbox.jobs == []


def test_an_always_delivered_type_goes_out_at_night() -> None:
    outbox = _Outbox()

    _run(
        _draft([uuid4()], type=T.EVENT_CANCELLED, variant=V.CANCELLED),
        now=NIGHT,
        outbox=outbox,
    )

    assert len(outbox.jobs) == 1


def test_inactive_unknown_erased_switched_off_and_blocking_recipients_get_nothing() -> None:
    author, kept, suspended, unknown, erased, switched_off, blocker = (uuid4() for _ in range(7))
    accounts = _Accounts(
        {
            kept: "active",
            suspended: "suspended",
            erased: "active",
            switched_off: "active",
            blocker: "active",
        },
        erased=[erased],
    )
    notifications, outbox = _Notifications(), _Outbox()

    created = _run(
        _draft(
            [kept, suspended, unknown, erased, switched_off, blocker, kept],
            type=T.EVENT_INVITATION,
            variant=None,
            author_id=author,
        ),
        notifications=notifications,
        settings=_Settings({T.EVENT_INVITATION: {switched_off}}),
        accounts=accounts,
        blocks=_Blocks([(blocker, author)]),
        outbox=outbox,
    )

    assert [notifications.rows[item]["user_id"] for item in created] == [kept]
    assert len(outbox.jobs) == 1


def test_the_block_filter_applies_only_to_chat_messages_and_invitations() -> None:
    author, user = uuid4(), uuid4()

    created = _run(
        _draft([user], author_id=author),
        blocks=_Blocks([(user, author)]),
    )

    assert len(created) == 1


def test_a_locked_type_ignores_a_stored_switch() -> None:
    user = uuid4()

    created = _run(
        _draft([user], type=T.EVENT_CANCELLED, variant=V.CANCELLED),
        settings=_Settings({T.EVENT_CANCELLED: {user}}),
    )

    assert len(created) == 1


def test_a_repeated_source_event_creates_no_second_row_and_no_request() -> None:
    user = uuid4()
    notifications, outbox = _Notifications(), _Outbox()
    draft = _draft([user])

    _run(draft, notifications=notifications, outbox=outbox)
    again = _run(draft, notifications=notifications, outbox=outbox)

    assert again == []
    assert len(notifications.rows) == 1
    assert len(outbox.jobs) == 1


def _change(old: str, new: str) -> dict[str, Any]:
    return {
        "event_title": "Board games",
        "old": {"start_at": old},
        "new": {"start_at": new},
    }


def test_a_second_event_change_within_ten_minutes_merges_into_the_first() -> None:
    user = uuid4()
    notifications, outbox = _Notifications(), _Outbox()
    first = _draft(
        [user],
        type=T.EVENT_CHANGED,
        variant=None,
        params=_change("2026-12-10T10:00:00+00:00", "2026-12-10T11:00:00+00:00"),
    )
    second = replace(
        first,
        source_outbox_id=uuid4(),
        params=_change("2026-12-10T11:00:00+00:00", "2026-12-10T12:00:00+00:00"),
    )

    [created] = _run(first, notifications=notifications, outbox=outbox)
    later = NOON + timedelta(minutes=9)
    [merged] = _run(second, now=later, notifications=notifications, outbox=outbox)

    assert merged == created
    assert notifications.merges == [created]
    row = notifications.rows[created]
    assert row["params"]["old"] == {"start_at": "2026-12-10T10:00:00+00:00"}
    assert row["params"]["new"] == {"start_at": "2026-12-10T12:00:00+00:00"}
    assert row["created_at"] == later
    stored: NewNotification = row["notification"]
    assert stored.merge_key == f"n4:{EVENT_ID}"
    assert stored.merge_window_ends_at == NOON + timedelta(minutes=10)
    assert [job.args for job in outbox.jobs] == [{"notification_id": str(created)}] * 2
    assert outbox.jobs[0].queueing_lock != outbox.jobs[1].queueing_lock


def test_an_event_change_after_the_window_creates_a_new_row() -> None:
    user = uuid4()
    notifications = _Notifications()
    first = _draft(
        [user],
        type=T.EVENT_CHANGED,
        variant=None,
        params=_change("2026-12-10T10:00:00+00:00", "2026-12-10T11:00:00+00:00"),
    )
    second = replace(first, source_outbox_id=uuid4())

    _run(first, notifications=notifications)
    _run(second, now=NOON + timedelta(minutes=10), notifications=notifications)

    assert len(notifications.rows) == 2
    assert notifications.merges == []


def test_a_private_event_drops_location_texts() -> None:
    notifications = _Notifications()

    [created] = _run(
        _draft(
            [uuid4()],
            type=T.REMINDER_2H,
            variant=None,
            params={"event_title": "Walk", "place_name": "Hidden yard"},
            is_private_event=True,
        ),
        notifications=notifications,
    )

    assert notifications.rows[created]["params"] == {"event_title": "Walk"}


def test_a_chat_message_does_not_count_in_the_badge() -> None:
    notifications = _Notifications()

    [created] = _run(
        _draft([uuid4()], type=T.CHAT_MESSAGE, variant=None, params={"preview": "hi"}),
        notifications=notifications,
    )

    assert notifications.rows[created]["notification"].counts_in_badge is False


@pytest.mark.parametrize(
    "changes",
    [
        {"params": {"phone": "+7 700 000 00 00"}},
        {"variant": V.PUBLISHED},
        {"variant": None},
    ],
)
def test_a_param_or_variant_outside_the_whitelist_is_a_programming_error(
    changes: dict[str, Any],
) -> None:
    notifications, outbox = _Notifications(), _Outbox()

    with pytest.raises(ParamNotAllowedError):
        _run(_draft([uuid4()], **changes), notifications=notifications, outbox=outbox)

    assert notifications.rows == {}
    assert outbox.jobs == []


def test_no_recipient_left_reads_nothing_more() -> None:
    assert _run(_draft([]), accounts=_Accounts({})) == []


def test_deletion_confirmed_reaches_an_account_pending_deletion_and_nothing_else_does() -> None:
    user = uuid4()
    accounts = _Accounts({user: "deletion_requested"})
    security = {"type": T.ACCOUNT_SECURITY, "params": {}, "event_id": None, "event_title": None}

    created = _run(_draft([user], variant=V.DELETION_CONFIRMED, **security), accounts=accounts)
    skipped = _run(_draft([user], variant=V.SIGNED_OUT_ELSEWHERE, **security), accounts=accounts)

    assert len(created) == 1
    assert skipped == []


def test_an_erased_account_gets_no_deletion_confirmed() -> None:
    user = uuid4()

    created = _run(
        _draft(
            [user],
            type=T.ACCOUNT_SECURITY,
            variant=V.DELETION_CONFIRMED,
            params={},
            event_id=None,
            event_title=None,
        ),
        accounts=_Accounts({user: "deleted"}, erased=[user]),
    )

    assert created == []


def test_the_excluded_session_travels_with_the_dispatch_request() -> None:
    session_id, outbox = uuid4(), _Outbox()

    [notification_id] = _run(
        _draft(
            [uuid4()],
            type=T.ACCOUNT_SECURITY,
            variant=V.NEW_SIGN_IN,
            params={"platform": "ios"},
            event_id=None,
            event_title=None,
            excluded_session_id=session_id,
        ),
        outbox=outbox,
    )

    [job] = outbox.jobs
    assert job.args == {
        "notification_id": str(notification_id),
        "excluded_session_id": str(session_id),
    }
