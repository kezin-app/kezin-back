from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.notifications.domain.entities import (
    CenterItem,
    DeviceToken,
    DueCheckOff,
    DueDelivery,
    MergeCandidate,
    NewNotification,
    NewStaffAlert,
    NotificationRecord,
    SettingSwitch,
    StaffAlertInboxItem,
    StaffAlertRecord,
    StaffBrowserToken,
    StoredPushToken,
    StoredStaffPushToken,
)
from app.modules.notifications.domain.enums import (
    AttemptStatus,
    DeliveryStatus,
    NotDeliveredReason,
    NotificationType,
    PushPermission,
    PushPlatform,
    StaffAlertType,
)
from app.modules.notifications.domain.rules.params import NotificationParams


class SettingRepository(Protocol):
    """`notification_settings` on one SQLAlchemy session; never commits."""

    async def list_switches(self, user_id: UUID) -> list[SettingSwitch]: ...

    async def save_switches(
        self, user_id: UUID, switches: Mapping[NotificationType, bool], *, updated_at: datetime
    ) -> None:
        """Insert or overwrite one row per optional type in `switches`."""
        ...

    async def list_disabled_user_ids(
        self, user_ids: Collection[UUID], notification_type: NotificationType
    ) -> frozenset[UUID]:
        """The users among `user_ids` who switched `notification_type` off (A2)."""
        ...

    async def delete_for_user(self, user_id: UUID) -> int:
        """Delete every switch of the user (erasure, merge; story 20-7); returns the count."""
        ...


class PushTokenRepository(Protocol):
    """`notification_push_tokens` on one SQLAlchemy session; never commits. Never reads or
    returns the token value."""

    async def save_for_session(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        platform: PushPlatform,
        language: str,
        permission: PushPermission,
        token_ciphertext: bytes,
        token_hash: str,
        now: datetime,
    ) -> StoredPushToken:
        """Upsert the session's single token. A row of another session (and so possibly of
        another user) holding the same `token_hash` is deleted first: the token moves to this
        session."""
        ...

    async def delete_for_session(self, session_id: UUID) -> bool:
        """Delete the session's token; False when there was none."""
        ...

    async def list_devices(self, user_id: UUID) -> list[DeviceToken]:
        """Every token of the user with its ciphertext, oldest first (delivery only)."""
        ...

    async def delete_by_id(self, token_id: UUID) -> None:
        """Delete a token the provider rejected; its deliveries go with it (FK cascade)."""
        ...

    async def delete_for_user(self, user_id: UUID) -> int:
        """Delete every token of the user (erasure, merge; story 20-7); returns the count."""
        ...


class NotificationRepository(Protocol):
    """`notifications` on one SQLAlchemy session; never commits. The creation pipeline is the
    only writer of new rows (story 20-5)."""

    async def insert(self, notification: NewNotification) -> bool:
        """Insert the row; False when (`source_outbox_id`, `user_id`) already exists."""
        ...

    async def insert_many(self, notifications: Sequence[NewNotification]) -> None:
        """Insert the rows in one statement; an existing (`source_outbox_id`, `user_id`) is
        skipped (story 20-12, incident notice batches)."""
        ...

    async def list_ids_by_source(
        self, source_outbox_id: UUID, user_ids: Sequence[UUID]
    ) -> list[UUID]:
        """The ids of the rows of one source for these users (story 20-12)."""
        ...

    async def lock_merge_candidate(
        self, user_id: UUID, merge_key: str, now: datetime
    ) -> MergeCandidate | None:
        """The user's row with `merge_key` whose window ends after `now`, locked for update."""
        ...

    async def apply_merge(
        self,
        notification_id: UUID,
        *,
        params: NotificationParams,
        event_title: str | None,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        """Store the merged params, bump `created_at` to `now`, clear `read_at` and put the row
        back to `pending` for a re-push (§3 delivered -> sending on merge)."""
        ...

    async def lock(self, notification_id: UUID) -> NotificationRecord | None: ...

    async def set_outcome(
        self,
        notification_id: UUID,
        status: DeliveryStatus,
        reason: NotDeliveredReason | None,
        *,
        now: datetime,
    ) -> None:
        """Set the delivery state; `delivered_at` keeps the first success."""
        ...

    async def lock_due_held(self, now: datetime, limit: int) -> list[NotificationRecord]:
        """Held rows with `held_until <= now`, oldest first, skipping rows locked elsewhere."""
        ...

    async def release(self, notification_id: UUID, *, now: datetime) -> None:
        """`held` -> `pending`, `held_until` cleared, `updated_at` = `now`."""
        ...

    async def delete(self, notification_id: UUID) -> None: ...

    async def delete_expired(self, now: datetime) -> int:
        """Delete rows with `expires_at < now` (deliveries cascade); returns the count."""
        ...

    # The center (story 20-3). A live item is the user's row with `expires_at > now` that is
    # not `dropped`; the purge job may not have deleted an expired row yet.

    async def list_center_page(
        self, user_id: UUID, *, now: datetime, newest_first: bool, offset: int, limit: int
    ) -> list[CenterItem]:
        """Live items ordered by `created_at` (then `id`) in the given direction."""
        ...

    async def count_center_items(self, user_id: UUID, *, now: datetime) -> int: ...

    async def count_unread_in_badge(self, user_id: UUID, *, now: datetime) -> int:
        """Unread live items that count in the badge (no N9; R6, AC17)."""
        ...

    async def mark_read(self, user_id: UUID, notification_id: UUID, *, now: datetime) -> bool:
        """Set `read_at` of a live item of the user that is still unread; an item already read
        keeps its first `read_at`. False when the id is not a live item of the user."""
        ...

    async def mark_all_read(self, user_id: UUID, *, now: datetime) -> None:
        """Set `read_at` of every unread live item of the user, N9 included (D-20)."""
        ...

    async def mark_chat_read(self, user_id: UUID, chat_id: UUID, *, now: datetime) -> int:
        """Set `read_at` of the user's unread live N9 items of one chat (story 20-9, D-20);
        returns how many were marked."""
        ...

    # Account reactions (story 20-7).

    async def delete_for_user(self, user_id: UUID) -> int:
        """Delete every row of the user, deliveries included (FK cascade); returns the count."""
        ...

    async def delete_for_user_by_status(
        self,
        user_id: UUID,
        types: Collection[NotificationType],
        statuses: Collection[DeliveryStatus],
    ) -> int:
        """Delete the user's rows of `types` in one of `statuses`; returns the count."""
        ...

    async def delete_check_off_schedules(self, organizer_id: UUID) -> int:
        """Delete the N15 schedules (`notification_check_off_schedules`) of the organizer's
        events; returns the count."""
        ...

    # Weekly marketing run (story 20-11).

    async def count_marketing_since(
        self, user_ids: Collection[UUID], since: datetime
    ) -> Mapping[UUID, int]:
        """How many marketing rows each user got at or after `since` (the rolling 7-day cap,
        AC8); a user with none is absent."""
        ...


class DeliveryRepository(Protocol):
    """`notification_deliveries` on one SQLAlchemy session; never commits."""

    async def add(
        self,
        *,
        notification_id: UUID,
        push_token_id: UUID,
        status: AttemptStatus,
        next_attempt_at: datetime | None,
        last_error_code: str | None,
        now: datetime,
    ) -> None:
        """Record the first try of one device (`attempt_count` 1)."""
        ...

    async def abandon_failed(self, notification_id: UUID) -> None:
        """Retire the retries of an earlier push of this notification (a merged N4 re-push)."""
        ...

    async def abandon_failed_for_user(
        self, user_id: UUID, types: Collection[NotificationType]
    ) -> int:
        """Retire the due retries of the user's notifications of `types` (story 20-7: a C5
        withdrawal stops marketing retries of an item another device already got); returns
        the count."""
        ...

    async def lock_due(self, now: datetime, limit: int) -> list[DueDelivery]:
        """`failed` deliveries with `next_attempt_at <= now`; the delivery and its notification
        are locked, skipping rows locked elsewhere (a running dispatch)."""
        ...

    async def record_attempt(
        self,
        delivery_id: UUID,
        *,
        status: AttemptStatus,
        attempt_count: int,
        next_attempt_at: datetime | None,
        last_error_code: str | None,
        now: datetime,
    ) -> None: ...

    async def list_statuses(
        self, notification_ids: Sequence[UUID]
    ) -> dict[UUID, list[AttemptStatus]]:
        """The delivery statuses of each notification's current version: deliveries created
        since its `created_at`, which a merged N4 bumps (an id without any maps to [])."""
        ...


class StaffAlertRepository(Protocol):
    """`notification_staff_alerts` on one SQLAlchemy session; never commits (story 20-12)."""

    async def insert(self, alert: NewStaffAlert) -> bool:
        """False when the idempotency index already holds the same alert: nothing written."""
        ...

    async def lock(self, alert_id: UUID) -> StaffAlertRecord | None:
        """The alert under `FOR UPDATE`, or None when it is gone."""
        ...

    async def mark_email_sent(self, alert_id: UUID, *, now: datetime) -> None: ...

    async def get(self, alert_id: UUID) -> StaffAlertRecord | None:
        """The alert without a lock, or None when it is gone (story 20-14 web push)."""
        ...


class StaffPushTokenRepository(Protocol):
    """`notification_staff_push_tokens` on one SQLAlchemy session; never commits. Never reads or
    returns the token value (story 20-14; Decision D-35)."""

    async def save_for_session(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        language: str,
        token_ciphertext: bytes,
        token_hash: str,
        now: datetime,
    ) -> StoredStaffPushToken:
        """Upsert the staff session's single token. A row of another session (and so possibly of
        another staff member) holding the same `token_hash` is deleted first: the browser's token
        moves to this session."""
        ...

    async def delete_for_session(self, session_id: UUID) -> UUID | None:
        """Delete the session's token; its id, or None when there was none."""
        ...

    async def delete_for_user(self, user_id: UUID) -> int:
        """Delete every token of the user; returns the count."""
        ...

    async def list_for_users(self, user_ids: Collection[UUID]) -> list[StaffBrowserToken]:
        """Every token of these users with its ciphertext, oldest first (web push only)."""
        ...

    async def delete_by_id(self, token_id: UUID) -> None:
        """Delete a token FCM rejected (`UNREGISTERED` / `INVALID_ARGUMENT`)."""
        ...

    async def delete_not_updated_since(self, cutoff: datetime) -> int:
        """Delete tokens whose `updated_at` is before `cutoff`; returns the count."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class StaffAlertInboxRepository(Protocol):
    """The staff alerts one staff member sees and that member's read state
    (`notification_staff_alerts`, `notification_staff_alert_reads`; story 20-13). An alert is
    visible to a staff member when it names them (`recipient_user_id`) or names no one and
    targets their role; only alerts of `alert_types` are visible. Never commits."""

    async def list_visible(
        self,
        user_id: UUID,
        role: str,
        *,
        alert_types: Collection[StaffAlertType],
        unread_only: bool,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[StaffAlertInboxItem], int]:
        """One page ordered by `created_at` (then id, the same direction) and the total of
        alerts that match."""
        ...

    async def count_unread(
        self, user_id: UUID, role: str, *, alert_types: Collection[StaffAlertType]
    ) -> int: ...

    async def get_visible(
        self,
        user_id: UUID,
        role: str,
        alert_id: UUID,
        *,
        alert_types: Collection[StaffAlertType],
    ) -> StaffAlertInboxItem | None:
        """The alert with the member's `read_at`, or None when it is not visible to them."""
        ...

    async def mark_read(
        self, alert_id: UUID, user_id: UUID, *, now: datetime
    ) -> tuple[datetime, bool]:
        """Insert the member's read row unless there is one: the stored `read_at` and whether
        this call wrote it (False when a concurrent request was first)."""
        ...


class CheckOffScheduleRepository(Protocol):
    """`notification_check_off_schedules` (N15) on one SQLAlchemy session; never commits."""

    async def arm(
        self, event_id: UUID, *, organizer_id: UUID, fire_at: datetime, now: datetime
    ) -> None:
        """Insert the schedule of the event or move an open one: a `scheduled` or `skipped` row
        becomes `scheduled` at `fire_at`. A `sent` or `cancelled` row is left as it is (N15 goes
        once per event, R9; a cancelled event never comes back)."""
        ...

    async def cancel(self, event_id: UUID, *, now: datetime) -> None:
        """A `scheduled` or `skipped` row becomes `cancelled`; no row is a no-op."""
        ...

    async def lock_due(self, now: datetime, limit: int) -> list[DueCheckOff]:
        """`scheduled` rows with `fire_at <= now`, oldest first, locked for update and skipping
        rows locked elsewhere (story 20-11)."""
        ...

    async def rearm(self, event_id: UUID, *, fire_at: datetime, now: datetime) -> None:
        """Move a `scheduled` row to a later `fire_at` (the event end moved later)."""
        ...

    async def mark_sent(self, event_id: UUID, *, notification_id: UUID, now: datetime) -> None:
        """A `scheduled` row becomes `sent` and keeps the id of its N15."""
        ...

    async def mark_skipped(self, event_id: UUID, *, now: datetime) -> None:
        """A `scheduled` row becomes `skipped` (A11); a later publish or change re-arms it."""
        ...
