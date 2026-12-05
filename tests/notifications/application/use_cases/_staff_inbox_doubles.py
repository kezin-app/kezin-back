"""In-memory doubles for the staff alert list and mark-read use cases (story 20-13)."""

from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.modules.notifications.domain.entities import StaffAlertInboxItem
from app.modules.notifications.domain.enums import StaffAlertType

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
DB_SESSION = cast(AsyncSession, object())


def staff(role: StaffRole = StaffRole.MODERATOR) -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), role, 1)


def inbox_item(
    alert_type: StaffAlertType = StaffAlertType.AGE_REVIEW_QUEUED,
    *,
    minutes: int = 0,
    params: dict[str, str] | None = None,
    read_at: datetime | None = None,
) -> StaffAlertInboxItem:
    return StaffAlertInboxItem(
        id=uuid4(),
        alert_type=alert_type,
        object_type="case",
        object_id=uuid4(),
        params=params or {},
        created_at=NOW + timedelta(minutes=minutes),
        read_at=read_at,
    )


class Inbox:
    """Every stored item is visible to the caller; the SQL visibility rule is covered by the
    integration test."""

    def __init__(self, items: list[StaffAlertInboxItem], *, lose_race: bool = False) -> None:
        self.items = {item.id: item for item in items}
        self.calls: list[tuple[str, Any]] = []
        self._lose_race = lose_race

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
        self.calls.append(("list", (role, frozenset(alert_types), unread_only, newest_first)))
        rows = [
            item
            for item in self.items.values()
            if item.alert_type in alert_types and not (unread_only and item.read_at)
        ]
        rows.sort(key=lambda item: item.created_at, reverse=newest_first)
        return rows[offset : offset + limit], len(rows)

    async def count_unread(
        self, user_id: UUID, role: str, *, alert_types: Collection[StaffAlertType]
    ) -> int:
        self.calls.append(("count_unread", (role, frozenset(alert_types))))
        return sum(
            1
            for item in self.items.values()
            if item.alert_type in alert_types and item.read_at is None
        )

    async def get_visible(
        self,
        user_id: UUID,
        role: str,
        alert_id: UUID,
        *,
        alert_types: Collection[StaffAlertType],
    ) -> StaffAlertInboxItem | None:
        item = self.items.get(alert_id)
        return item if item is not None and item.alert_type in alert_types else None

    async def mark_read(
        self, alert_id: UUID, user_id: UUID, *, now: datetime
    ) -> tuple[datetime, bool]:
        self.calls.append(("mark_read", (alert_id, now)))
        if self._lose_race:
            return now - timedelta(seconds=1), False
        self.items[alert_id] = replace(self.items[alert_id], read_at=now)
        return now, True


class UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class AuditSpy:
    def __init__(self) -> None:
        self.actions: list[AuditActionInput] = []
        self.sessions: list[AsyncSession] = []

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        self.sessions.append(session)
        self.actions.append(entry)
        return uuid4()

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        raise AssertionError("staff alerts record no access entry")


class _Credentials:
    async def get_staff_accounts(self, user_ids: Collection[UUID]) -> dict[UUID, Any]:
        return {user_id: type("Account", (), {"is_emergency": False})() for user_id in user_ids}


def audit_context(spy: AuditSpy) -> AdminAuditContext:
    return AdminAuditContext(
        service=cast(Any, spy),
        session_maker=cast(Any, None),
        credentials=cast(Any, _Credentials()),
    )
