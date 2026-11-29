"""Staff alert port. Owner: notifications (epic 20). Consumers: reports (case deadline alerts),
analytics (80 000 users early warning), incidents, and users (deletion due soon).

Until the notifications epic, users binds it to an `INTERIM (epic 13)` adapter that logs and
drops the alert.
"""

from collections.abc import Collection, Mapping
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole


class StaffAlertService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    In-app staff alert rows and e-mail delivery job requests (addresses from auth
    `StaffCredentialReader`); `case_deadline_80` also goes by browser web push to the
    recipients' staff push tokens (BRQ-13 A2, Decision D-35).
    """

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None: ...
