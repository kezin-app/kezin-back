"""In-memory doubles for the staff alert and incident notice use cases (story 20-12)."""

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from app.common.contracts.accounts import NotificationProfile, StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.events.jobs import JobRequest
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.email import EmailMessage, EmailReceipt
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.modules.notifications.domain.entities import (
    NewNotification,
    NewStaffAlert,
    StaffAlertRecord,
)

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


class StaffAlerts:
    def __init__(self) -> None:
        self.rows: dict[UUID, NewStaffAlert] = {}
        self.email_sent: dict[UUID, datetime] = {}

    async def insert(self, alert: NewStaffAlert) -> bool:
        if alert.object_id is not None and any(
            (row.alert_type, row.object_id, row.recipient_user_id, row.params.get("threshold"))
            == (
                alert.alert_type,
                alert.object_id,
                alert.recipient_user_id,
                alert.params.get("threshold"),
            )
            for row in self.rows.values()
        ):
            return False
        self.rows[alert.id] = alert
        return True

    async def lock(self, alert_id: UUID) -> StaffAlertRecord | None:
        row = self.rows.get(alert_id)
        if row is None:
            return None
        return StaffAlertRecord(
            id=row.id,
            alert_type=row.alert_type,
            roles=row.roles,
            recipient_user_id=row.recipient_user_id,
            params=row.params,
            email_sent_at=self.email_sent.get(alert_id),
            object_type=row.object_type,
            object_id=row.object_id,
        )

    async def get(self, alert_id: UUID) -> StaffAlertRecord | None:
        return await self.lock(alert_id)

    async def mark_email_sent(self, alert_id: UUID, *, now: datetime) -> None:
        self.email_sent[alert_id] = now


class Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def emit(self, event: object) -> None:  # pragma: no cover - not used
        raise AssertionError("notifications emits no events")

    async def request_job(self, request: JobRequest) -> None:
        self.jobs.append(request)

    def names(self) -> list[str]:
        return [job.job_name for job in self.jobs]


class Accounts:
    def __init__(
        self,
        *,
        staff: Mapping[str, Sequence[UUID]] | None = None,
        known: Collection[UUID] = (),
        erased: Collection[UUID] = (),
        active: Sequence[UUID] = (),
        languages: Mapping[UUID, Literal["ru", "kk", "en"]] | None = None,
    ) -> None:
        self._staff = staff or {}
        self._known = set(known) | set(active)
        self._erased = set(erased)
        self._active = list(active)
        self._languages = dict(languages or {})
        self.pages: list[tuple[int, int]] = []

    async def list_staff_user_ids(self, roles: Collection[StaffRole]) -> Sequence[UUID]:
        ids: list[UUID] = []
        for role in roles:
            ids.extend(user_id for user_id in self._staff.get(role, ()) if user_id not in ids)
        return ids

    async def get_languages(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, Literal["ru", "kk", "en"]]:
        return {
            user_id: self._languages[user_id] for user_id in user_ids if user_id in self._languages
        }

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: NotificationProfile(
                user_id=user_id,
                status="active",
                language="ru",
                city_id=None,
                category_ids=(),
                non_personalized_feed=False,
            )
            for user_id in user_ids
            if user_id in self._known
        }

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        self.pages.append((offset, limit))
        return self._active[offset : offset + limit]

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return frozenset(user_id for user_id in user_ids if user_id in self._erased)


def staff_state(
    email: str,
    *,
    state: Literal["invited", "active", "locked", "disabled"] = "active",
    emergency: bool = False,
) -> StaffAccountState:
    return StaffAccountState(
        email=email, account_state=state, is_emergency=emergency, last_sign_in_at=None
    )


class StaffCredentials:
    def __init__(self, accounts: Mapping[UUID, StaffAccountState]) -> None:
        self._accounts = dict(accounts)

    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        return {
            user_id: self._accounts[user_id] for user_id in user_ids if user_id in self._accounts
        }


class Email:
    def __init__(self, *, failing: Collection[str] = ()) -> None:
        self.sent: list[EmailMessage] = []
        self._failing = set(failing)

    async def send(self, message: EmailMessage) -> EmailReceipt:
        if message.to_address in self._failing:
            raise DependencyUnavailableError("email")
        self.sent.append(message)
        return EmailReceipt(message_id=f"email-{len(self.sent)}")


class Sms:
    def __init__(self, *, failing: Collection[str] = ()) -> None:
        self.sent: list[SmsMessage] = []
        self._failing = set(failing)

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if message.phone_number in self._failing:
            raise DependencyUnavailableError("sms")
        self.sent.append(message)
        return SmsReceipt(message_id=f"sms-{len(self.sent)}")


class Identities:
    def __init__(self, phones: Mapping[UUID, str]) -> None:
        self._phones = dict(phones)

    async def get_phone(self, user_id: UUID) -> str | None:
        return self._phones.get(user_id)


class Notifications:
    def __init__(self) -> None:
        self.rows: list[NewNotification] = []

    async def insert_many(self, notifications: Sequence[NewNotification]) -> None:
        self.rows.extend(notifications)

    async def list_ids_by_source(
        self, source_outbox_id: UUID, user_ids: Sequence[UUID]
    ) -> list[UUID]:
        return [
            row.id
            for row in self.rows
            if row.source_outbox_id == source_outbox_id and row.user_id in user_ids
        ]
