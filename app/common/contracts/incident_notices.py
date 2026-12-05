"""Incident notice port. Owner: notifications (epic 20). Consumer: incidents (the user notice of a
personal-data incident, BRQ-13 S5 step 3, AC11; admin-surface CR 18).

Until the notifications service (story 12) binds it, no implementation exists and incidents
(epic 23) binds an `INTERIM (epic 23)` adapter that logs, delivers nothing and returns the
recipient count it would address.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class IncidentNoticeService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Creates `incident_notice` items, pushes and SMS batches (SMS is allowed for this notice type
    only) and returns the number of recipients; an empty audience returns 0. Emits job requests
    for the delivery batches. Lock order: `incidents` row (caller) then the notification rows.
    """

    async def send(
        self,
        session: AsyncSession,
        incident_id: UUID,
        audience: Literal["listed_users", "all_active_users"],
        user_ids: Sequence[UUID],
        channels: Collection[Literal["in_app", "push", "sms"]],
        texts: Mapping[str, str],
    ) -> int: ...
