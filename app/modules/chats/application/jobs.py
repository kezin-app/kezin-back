"""Jobs chats declares (chats.md §7). The composition root builds them with their repositories
and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import register_after_commit
from app.common.clock import Clock, utc_now
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.chats.application.use_cases.close_chats import CloseChatsUseCase
from app.modules.chats.domain.interfaces.repositories import ChatRepository
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore

logger = logging.getLogger(__name__)

CLOSE_CHATS_JOB_NAME: Final = "chats.close_chats"
# Every minute (chats.md §7).
CLOSE_CHATS_CRON: Final = "* * * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def close_chats_job(
    *,
    chats_for: Callable[[AsyncSession], ChatRepository],
    memberships_for: Callable[[AsyncSession], EventMembershipReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    realtime_for: Callable[[], ChatRealtimeStore],
    clock: Clock = utc_now,
) -> JobDefinition:
    """`open` chats whose `read_only_at` has passed become `read_only` (BRQ-09 R3, A3, AC5); the
    live frames go out once the worker committed (AD-13)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        use_case = CloseChatsUseCase(
            chats_for(session),
            memberships_for(session),
            outbox_for(session),
            realtime_for(),
            clock=_run_clock(clock, args),
        )
        closed = await use_case.execute()
        if not closed:
            return

        async def publish() -> None:
            await use_case.publish(closed)

        register_after_commit(session, publish)
        logger.info("chats_closed count=%s", len(closed))

    return JobDefinition(name=CLOSE_CHATS_JOB_NAME, handler=run, cron=CLOSE_CHATS_CRON)
