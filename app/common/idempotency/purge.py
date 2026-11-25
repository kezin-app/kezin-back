import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.common.idempotency.models import IdempotencyKeyModel
from app.common.idempotency.store import utc_now

logger = logging.getLogger(__name__)

PURGE_IDEMPOTENCY_KEYS_JOB_NAME = "platform.purge_idempotency_keys"
PURGE_IDEMPOTENCY_KEYS_CRON = "0 21 * * *"


async def purge_expired_idempotency_keys(session: AsyncSession, now: datetime) -> int:
    """Delete the keys whose retention ended at `now`. A live key is never touched."""
    deleted = await session.scalars(
        delete(IdempotencyKeyModel)
        .where(IdempotencyKeyModel.expires_at <= now)
        .returning(IdempotencyKeyModel.key)
    )
    return len(deleted.all())


async def _run_purge(session: AsyncSession, _args: Mapping[str, Any]) -> None:
    deleted = await purge_expired_idempotency_keys(session, utc_now())
    logger.info("idempotency_keys_purged deleted=%s", deleted)


# Daily at 21:00 UTC (02:00 in Almaty). Declared here once, registered in `app/worker.py`.
PURGE_IDEMPOTENCY_KEYS_JOB = JobDefinition(
    name=PURGE_IDEMPOTENCY_KEYS_JOB_NAME,
    handler=_run_purge,
    cron=PURGE_IDEMPOTENCY_KEYS_CRON,
)
