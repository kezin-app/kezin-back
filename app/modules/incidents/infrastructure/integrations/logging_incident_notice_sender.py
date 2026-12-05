"""INTERIM (epic 23): stands in for notifications `IncidentNoticeService` until the notifications
service binds it (epic 20, SPEC gate G-NOTICE).

Nothing is delivered: no in-app item, push or SMS is created. It only counts the recipients the
real service would address and logs that the notice was dropped.
"""

import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Final, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader

logger = logging.getLogger(__name__)

ACTIVE_USERS_PAGE_SIZE: Final = 1000


class LoggingIncidentNoticeSender:
    """INTERIM (epic 23): stands in for notifications `IncidentNoticeService`. Delivers nothing.

    Returns `len(user_ids)` for `listed_users` and the number of active accounts (paged through
    `AccountReader.list_active_user_ids`) for `all_active_users`. Logs the incident id, audience,
    channels and count, never the texts or the user ids.
    """

    def __init__(self, accounts_for: Callable[[AsyncSession], AccountReader]) -> None:
        self._accounts_for = accounts_for

    async def send(
        self,
        session: AsyncSession,
        incident_id: UUID,
        audience: Literal["listed_users", "all_active_users"],
        user_ids: Sequence[UUID],
        channels: Collection[Literal["in_app", "push", "sms"]],
        texts: Mapping[str, str],
    ) -> int:
        if audience == "all_active_users":
            recipients = await self._count_active_users(session)
        else:
            recipients = len(user_ids)
        logger.warning(
            "interim_incident_notice_not_delivered incident_id=%s audience=%s channels=%s "
            "recipients=%s: nothing is delivered until notifications binds the real service",
            incident_id,
            audience,
            ",".join(sorted(channels)),
            recipients,
        )
        return recipients

    async def _count_active_users(self, session: AsyncSession) -> int:
        accounts = self._accounts_for(session)
        total = 0
        while True:
            page = await accounts.list_active_user_ids(total, ACTIVE_USERS_PAGE_SIZE)
            total += len(page)
            if len(page) < ACTIVE_USERS_PAGE_SIZE:
                return total
