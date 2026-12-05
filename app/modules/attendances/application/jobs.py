"""Jobs attendances declares (attendances.md §7). The composition root builds them and
`app/worker.py` registers them.

Story 17-2 requests both timed jobs from the event lifecycle subscribers, so their names must be
registered or the dispatcher dead-letters the requests. Their work (fire-time check through
`EventReader`, the author record, the evaluation) arrives with story 17-6, which replaces these
handlers; until then a run reads nothing, changes nothing and logs a WARNING; the story 17-6 sweep
repairs the events whose runs fired here (D-ATT-5).
"""

import logging
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition

logger = logging.getLogger(__name__)

CREATE_AUTHOR_RECORD_JOB_NAME: Final = "attendances.create_author_record"
EVALUATE_RECORDING_JOB_NAME: Final = "attendances.evaluate_recording"


async def _not_built_yet(job_name: str, args: Mapping[str, Any]) -> None:
    logger.warning("attendances_job_skipped job=%s event_id=%s", job_name, args.get("event_id"))


def create_author_record_job() -> JobDefinition:
    """On request, scheduled at the event's start; args `event_id` and `start_at`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await _not_built_yet(CREATE_AUTHOR_RECORD_JOB_NAME, args)

    return JobDefinition(name=CREATE_AUTHOR_RECORD_JOB_NAME, handler=run)


def evaluate_recording_job() -> JobDefinition:
    """On request, scheduled at the event's end + 24 h; args `event_id` and `end_at`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await _not_built_yet(EVALUATE_RECORDING_JOB_NAME, args)

    return JobDefinition(name=EVALUATE_RECORDING_JOB_NAME, handler=run)
