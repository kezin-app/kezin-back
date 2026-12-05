"""Notifications implementation of the `IncidentNoticeService` port
(`app/common/contracts/incident_notices.py`; story 20-12)."""

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.incident_notices import IncidentNoticeService
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.use_cases.send_incident_notice import (
    SendIncidentNoticeUseCase,
)
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository


class NotificationsIncidentNoticeService(IncidentNoticeService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    Runs `SendIncidentNoticeUseCase`: `incident_notice` items and one delivery batch request per
    500 recipients; returns the number of recipients (0 for an empty audience). Raises nothing
    for bad input (logged); database errors propagate and roll the caller back."""

    def __init__(
        self,
        *,
        notifications_for: Callable[[AsyncSession], NotificationRepository],
        accounts_for: Callable[[AsyncSession], AccountReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        clock: Clock = utc_now,
    ) -> None:
        self._notifications_for = notifications_for
        self._accounts_for = accounts_for
        self._outbox_for = outbox_for
        self._clock = clock

    async def send(
        self,
        session: AsyncSession,
        incident_id: UUID,
        audience: Literal["listed_users", "all_active_users"],
        user_ids: Sequence[UUID],
        channels: Collection[Literal["in_app", "push", "sms"]],
        texts: Mapping[str, str],
    ) -> int:
        return await SendIncidentNoticeUseCase(
            self._notifications_for(session),
            self._accounts_for(session),
            self._outbox_for(session),
            self._clock,
        ).execute(incident_id, audience, user_ids, channels, texts)
