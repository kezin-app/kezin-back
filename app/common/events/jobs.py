import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

JOB_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
JOB_REQUEST_PREFIX = "job:"
# Keyword arguments the worker itself passes to a job: the tick of a periodic run and the outbox
# row a requested run came from. Job args may not use them.
RESERVED_JOB_ARG_KEYS: frozenset[str] = frozenset({"timestamp", "outbox_id"})

# A job handler runs in the worker inside one transaction that the worker commits. It re-reads
# the current facts and returns without effect when they no longer apply.
JobHandler = Callable[[AsyncSession, Mapping[str, Any]], Awaitable[None]]


def job_request_name(job_name: str) -> str:
    return f"{JOB_REQUEST_PREFIX}{job_name}"


def requested_job_name(outbox_name: str) -> str | None:
    """The job an outbox row asks for, or None when the row is a domain event."""
    if not outbox_name.startswith(JOB_REQUEST_PREFIX):
        return None
    return outbox_name[len(JOB_REQUEST_PREFIX) :]


@dataclass(frozen=True)
class JobDefinition:
    """A job of the worker, named `<module>.<job>`. `cron` (UTC) makes it periodic."""

    name: str
    handler: JobHandler
    cron: str | None = None


@dataclass(frozen=True)
class JobRequest:
    """A request to run a job, written to the outbox in the caller's transaction.

    `queueing_lock` drops a second request while an equal one is still queued; by convention it
    is `<module>.<job>:<entity_id>:<scheduled time or version>`. `schedule_at` None means now.
    """

    job_name: str
    args: Mapping[str, Any] = field(default_factory=dict)
    schedule_at: datetime | None = None
    queueing_lock: str | None = None
