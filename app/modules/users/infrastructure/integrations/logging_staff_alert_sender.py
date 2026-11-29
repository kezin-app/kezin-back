"""INTERIM (epic 13): stands in for notifications `StaffAlertService` until the notifications
epic.

Logs the alert at WARNING and drops it: no recipient is notified.
"""

import logging
from collections.abc import Collection, Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import StaffRole

logger = logging.getLogger(__name__)


class LoggingStaffAlertSender:
    """INTERIM (epic 13): stands in for notifications `StaffAlertService` until the
    notifications epic. Logs the alert type, roles and object, never the params."""

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None:
        logger.warning(
            "interim_staff_alert_dropped alert_type=%s roles=%s object_type=%s object_id=%s",
            alert_type,
            ",".join(sorted(roles)),
            object_type,
            object_id,
        )
